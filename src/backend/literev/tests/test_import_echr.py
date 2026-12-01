# The tests quote French court texts verbatim (typographic apostrophes).
# ruff: noqa: RUF001
"""Tests for ``manage.py import_echr`` and the ``echr`` source registration.

HUDOC is replaced by a fake ``requests`` session serving rows and HTML
trimmed from real responses (recorded 2026-11-30), and Elasticsearch by an
in-memory fake that implements what ``streaming_bulk`` and ``scan`` call.
"""

from __future__ import annotations

import json

from io import StringIO
from typing import Any
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError
from elastic_transport import (
    ApiResponseMeta,
    HttpHeaders,
    NodeConfig,
    ObjectApiResponse,
)
from elasticsearch import Elasticsearch

from literev.libs.collectors import ElasticSearchCollector
from literev.libs.pipeline import create_document_db
from literev.libs.search import (
    SEARCH_SOURCE_VALUES,
    SECTION_SOURCES,
    get_search_source_options,
    validate_selected_indices,
)
from literev.libs.sources import source_info
from literev.management.commands import import_echr
from literev.models import Document
from lr_echr import HudocClient, HudocRecord, map_record
from lr_echr.query import HUDOC_PDF_URL, HUDOC_RESULTS_URL, HUDOC_TEXT_URL

IL2_FRE = {
    "itemid": "001-231077",
    "docname": "AFFAIRE I.L. c. SUISSE (N° 2)",
    "appno": "36609/16",
    "doctype": "HFJUD",
    "doctypebranch": "CHAMBER",
    "documentcollectionid2": "CASELAW;JUDGMENTS;CHAMBER;FRA;FRE",
    "kpdate": "2024-02-20T00:00:00",
    "judgementdate": "20/02/2024 00:00:00",
    "decisiondate": "",
    "languageisocode": "FRE",
    "respondent": "CHE",
    "importance": "4",
    "conclusion": (
        "Violation de l'article 5 - Droit à la liberté et à la sûreté "
        "(Article 5-1 - Privation de liberté;Arrestation ou détention "
        "régulières;Article 5-1-e - Aliéné);Violation de l'article 5 - Droit "
        "à la liberté et à la sûreté (Article 5-4 - Contrôle à bref délai)"
    ),
    "article": "3;5;5-1;5-1-e;5-4",
    "ecli": "ECLI:CE:ECHR:2024:0220JUD003660916",
    "separateopinion": "FALSE",
    "isplaceholder": "False",
}
# HUDOC announces the French version of this English-only judgment.
ROUX_FRE = {
    **IL2_FRE,
    "itemid": "001-253732",
    "docname": "AFFAIRE ROUX c. SUISSE",
    "appno": "45008/22",
    "doctypebranch": "COMMITTEE",
    "documentcollectionid2": "CASELAW;JUDGMENTS;COMMITTEE;FRA;FRE",
    "kpdate": "2026-11-12T00:00:00",
    "article": "3",
    "isplaceholder": "True",
}
# A document HUDOC lists with text that is not served (HTTP 204).
MISSING_FRE = {
    **ROUX_FRE,
    "itemid": "001-253733",
    "isplaceholder": "False",
}
CLAVIEN_FRE = {
    **IL2_FRE,
    "itemid": "001-177720",
    "docname": "CLAVIEN c. SUISSE",
    "appno": "16730/15",
    "doctype": "HFDEC",
    "doctypebranch": "ADMISSIBILITY",
    "documentcollectionid2": "CASELAW;DECISIONS;ADMISSIBILITY;FRA;FRE",
    "kpdate": "2017-09-12T00:00:00",
    "conclusion": "Irrecevable",
    "article": "6;6-1;35",
}
BROKEN_ENG = {
    **IL2_FRE,
    "itemid": "001-99999",
    "docname": "CASE OF X v. SWITZERLAND",
    "languageisocode": "ENG",
}
ROWS = [ROUX_FRE, MISSING_FRE, IL2_FRE, CLAVIEN_FRE, BROKEN_ENG]
# A typewritten Commission decision HUDOC only has as a scan.
SCAN_FRE = {
    **CLAVIEN_FRE,
    "itemid": "001-87911",
    "docname": "K. W. c. SUISSE",
    "appno": "26382/95",
    "doctypebranch": "DECCOMMISSION",
    "documentcollectionid2": "CASELAW;DECISIONS;DECCOMMISSION;FRA;FRE",
    "kpdate": "1997-12-03T00:00:00",
    "article": "5;5-1;5-5;13;41;46;46-2",
}


def make_pdf(lines: list[str]) -> bytes:
    """Build a one-page PDF whose text layer holds ``lines``."""
    shown = " ".join(f"({line}) Tj T*" for line in lines)
    stream = f"BT /F1 11 Tf 14 TL 72 760 Td {shown} ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return pdf


PDFS = {
    "001-87911": make_pdf(
        [
            "EN FAIT",
            "Le requerant fut interne dans divers etablissements psychiatriques",
            "en Suisse pendant vingt-trois ans, jusqu'en 1984.",
            "24",
        ]
    ),
}
HTML = {
    "001-231077": (
        "<style>.s1 { font-size:12pt }</style><div>"
        "<p><span>AFFAIRE I.L. c. SUISSE (No 2)</span></p>"
        "<p><span>En l’affaire I.L. c. Suisse (no&#xa0;2),</span></p>"
        "<p>INTRODUCTION</p><p>1.&#xa0; L’affaire concerne la régularité de "
        "la détention du requérant. Elle porte aussi sur sa durée.</p>"
        "</div><script>window.__CF$cv$params={};</script>"
    ),
    "001-177720": (
        "<div><p>DÉCISION</p><p>GRIEF</p><p>13. Invoquant l’article 6 § 1 "
        "de la Convention, le requérant se plaint d’avoir été privé de son "
        "droit d’accès à un tribunal.</p></div>"
    ),
    # Scans: page images only.
    "001-87911": (
        '<div class="pdfOutput_ pdfOutput_02"><img class="pdfOutput_04" '
        'src="data:image/png;base64,iVBORw0KGgo=" /></div>'
    ),
}


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        *,
        payload: Any = None,
        text: str = "",
        content: bytes = b"",
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.content = content
        self.headers: dict[str, str] = {}
        self.encoding = "utf-8"

    def json(self) -> Any:
        return self._payload


class FakeHudoc:
    """A ``requests.Session`` stand-in answering like HUDOC."""

    def __init__(self, rows: list[dict[str, Any]], *, down: bool = False):
        self.rows = rows
        self.down = down
        self.headers: dict[str, str] = {}
        self.search_params: list[dict[str, str]] = []
        self.texts_fetched: list[str] = []
        self.pdfs_fetched: list[str] = []

    def get(
        self, url: str, params: dict[str, str], timeout: Any = None
    ) -> FakeResponse:
        if self.down:
            return FakeResponse(503)
        if url == HUDOC_RESULTS_URL:
            self.search_params.append(dict(params))
            start, length = int(params["start"]), int(params["length"])
            page = self.rows[start : start + length]
            return FakeResponse(
                payload={
                    "resultcount": len(self.rows),
                    "results": [{"columns": dict(row)} for row in page],
                }
            )
        itemid = params["id"]
        if url == HUDOC_PDF_URL:
            self.pdfs_fetched.append(itemid)
            if itemid in PDFS:
                return FakeResponse(content=PDFS[itemid])
            return FakeResponse(204)
        assert url == HUDOC_TEXT_URL
        self.texts_fetched.append(itemid)
        if itemid in HTML:
            return FakeResponse(text=HTML[itemid])
        if itemid == "001-99999":
            return FakeResponse(403)
        return FakeResponse(204)


def api_response(body: dict[str, Any]) -> ObjectApiResponse[Any]:
    """Wrap ``body`` like a real Elasticsearch answer."""
    meta = ApiResponseMeta(
        status=200,
        http_version="1.1",
        headers=HttpHeaders(),
        duration=0.0,
        node=NodeConfig("http", "elasticsearch.invalid", 9200),
    )
    return ObjectApiResponse(body=body, meta=meta)


class FakeIndices:
    def __init__(self, es: FakeElasticsearch) -> None:
        self.es = es
        self.refreshed: list[str] = []

    def exists(self, index: str) -> bool:
        return index in self.es.indexes

    def refresh(self, index: str) -> None:
        assert index in self.es.indexes
        self.refreshed.append(index)


class FakeElasticsearch(Elasticsearch):
    """Elasticsearch client whose API calls hit an in-memory store.

    Subclassing the real client keeps the internals ``streaming_bulk`` and
    ``scan`` rely on; only the API methods they call are replaced. Building
    the client opens no connection.
    """

    def __init__(
        self, failing_ids: set[str] | None = None, *, down: bool = False
    ) -> None:
        super().__init__("http://elasticsearch.invalid:9200")
        self.down = down
        self.indexes: dict[str, dict[str, dict[str, Any]]] = {}
        self.indices = FakeIndices(self)  # type: ignore[assignment]
        self.failing_ids = failing_ids or set()
        self.bulk_calls = 0

    def options(self, **_kwargs: Any) -> FakeElasticsearch:  # type: ignore[override]
        return self

    def info(self, **_kwargs: Any) -> ObjectApiResponse[Any]:  # type: ignore[override]
        if self.down:
            raise ConnectionError("connection refused")
        return api_response({"version": {"number": "8.14.3"}})

    def bulk(  # type: ignore[override]
        self, *, operations: list[Any], **_kwargs: Any
    ) -> ObjectApiResponse[Any]:
        self.bulk_calls += 1
        items = []
        lines = [
            json.loads(line) if isinstance(line, (str, bytes)) else line
            for line in operations
        ]
        for action, source in zip(lines[::2], lines[1::2]):
            meta = action["index"]
            if meta["_id"] in self.failing_ids:
                items.append(
                    {
                        "index": {
                            "_index": meta["_index"],
                            "_id": meta["_id"],
                            "status": 400,
                            "error": {"type": "mapper_parsing_exception"},
                        }
                    }
                )
                continue
            self.indexes.setdefault(meta["_index"], {})[meta["_id"]] = source
            items.append(
                {
                    "index": {
                        "_index": meta["_index"],
                        "_id": meta["_id"],
                        "status": 201,
                    }
                }
            )
        errors = any(item["index"]["status"] >= 300 for item in items)
        return api_response({"errors": errors, "items": items})

    def search(  # type: ignore[override]
        self, *, index: str, **_kwargs: Any
    ) -> ObjectApiResponse[Any]:
        hits = [{"_id": doc_id} for doc_id in self.indexes.get(index, {})]
        return api_response(
            {
                "_scroll_id": "scroll-1",
                "_shards": {"total": 1, "successful": 1, "skipped": 0},
                "hits": {"hits": hits},
            }
        )

    def scroll(  # type: ignore[override]
        self, **_kwargs: Any
    ) -> ObjectApiResponse[Any]:
        return api_response(
            {
                "_scroll_id": "scroll-1",
                "_shards": {"total": 1, "successful": 1, "skipped": 0},
                "hits": {"hits": []},
            }
        )

    def clear_scroll(  # type: ignore[override]
        self, **_kwargs: Any
    ) -> ObjectApiResponse[Any]:
        return api_response({})


def run(hudoc: FakeHudoc, es: FakeElasticsearch | None, *args: str) -> str:
    out = StringIO()

    def fake_hudoc(_command: Any, _min_interval: float) -> HudocClient:
        return HudocClient(
            hudoc,  # type: ignore[arg-type]
            min_interval=0.0,
            sleep=lambda _seconds: None,
        )

    def fake_client(_command: Any) -> FakeElasticsearch:
        assert es is not None, "Elasticsearch must not be used"
        return es

    with (
        mock.patch.object(import_echr.Command, "_hudoc", fake_hudoc),
        mock.patch.object(import_echr.Command, "_client", fake_client),
    ):
        call_command("import_echr", *args, stdout=out)
    return out.getvalue()


def test_import_indexes_documents_and_reports_skips() -> None:
    hudoc = FakeHudoc(ROWS)
    es = FakeElasticsearch()
    output = run(hudoc, es)

    stored = es.indexes["echr"]
    assert set(stored) == {"001-231077", "001-177720"}
    il2 = stored["001-231077"]
    assert il2["record_key"] == "001-231077"
    assert il2["collector_name"] == "echr"
    assert il2["citation"] == (
        "I.L. c. Suisse (n° 2), n° 36609/16, 20 février 2024"
    )
    assert il2["court"] == "Cour européenne des droits de l'homme"
    assert il2["canton"] == ""
    assert il2["language"] == "fr"
    assert il2["decision_date"] == "2024-02-20"
    assert il2["title"] == (
        "L’affaire concerne la régularité de la détention du requérant."
    )
    assert il2["standards"] == (
        "art. 3 CEDH; art. 5 § 1 let. e CEDH; art. 5 § 4 CEDH"
    )
    assert il2["url"] == "https://hudoc.echr.coe.int/fre?i=001-231077"
    assert "window.__CF" not in il2["document_text"]
    assert stored["001-177720"]["citation"] == (
        "Clavien c. Suisse (déc.), n° 16730/15, 12 septembre 2017"
    )
    assert es.indices.refreshed == ["echr"]
    assert (
        "Imported 2 documents into 'echr' (0 of them OCR text of scans; "
        "5 read from HUDOC, 0 already indexed, 1 untranslated placeholders, "
        "1 without text, 1 failed)." in output
    )
    # Placeholders are not downloaded; documents without text are reported
    # after the PDF rendition was tried too.
    assert "001-253732" not in hudoc.texts_fetched
    assert hudoc.pdfs_fetched == ["001-253733"]
    assert "No text on HUDOC yet (re-run later): 001-253733" in output
    assert "failed: 001-99999: HUDOC text for 001-99999 answered HTTP 403" in (
        output
    )

    # The default query: Swiss judgments and decisions in French/English.
    query = hudoc.search_params[0]["query"]
    assert '(respondent="CHE")' in query
    assert '(documentcollectionid2="JUDGMENTS")' in query
    assert '(documentcollectionid2="DECISIONS")' in query
    assert '(languageisocode="FRE") OR (languageisocode="ENG")' in query


def test_scanned_documents_are_imported_from_the_pdf_text_layer() -> None:
    hudoc = FakeHudoc([SCAN_FRE])
    es = FakeElasticsearch()
    output = run(hudoc, es)
    document = es.indexes["echr"]["001-87911"]
    assert document["ocr"] is True
    assert document["document_text"] == (
        "EN FAIT\n\nLe requerant fut interne dans divers etablissements "
        "psychiatriques en Suisse pendant vingt-trois ans, jusqu'en 1984."
    )
    assert document["citation"] == (
        "K. W. c. Suisse, n° 26382/95, décision de la Commission du "
        "3 décembre 1997"
    )
    assert document["court"] == "Commission européenne des droits de l'homme"
    assert "art. 5 § 5 CEDH" in document["standards"]
    assert hudoc.pdfs_fetched == ["001-87911"]
    assert "Imported 1 documents into 'echr' (1 of them OCR text" in output


def test_rerun_overwrites_instead_of_duplicating() -> None:
    es = FakeElasticsearch()
    run(FakeHudoc(ROWS), es)
    run(FakeHudoc(ROWS), es)
    assert len(es.indexes["echr"]) == 2


def test_skip_existing_does_not_download_indexed_documents() -> None:
    es = FakeElasticsearch()
    es.indexes["echr"] = {"001-231077": {"record_key": "001-231077"}}
    hudoc = FakeHudoc(ROWS)
    output = run(hudoc, es, "--skip-existing")
    assert "001-231077" not in hudoc.texts_fetched
    assert "001-177720" in hudoc.texts_fetched
    assert "1 documents already in 'echr'." in output
    assert "Imported 1 documents into 'echr'" in output
    assert "1 already indexed" in output
    # The existing document is left as it was.
    assert es.indexes["echr"]["001-231077"] == {"record_key": "001-231077"}


def test_dry_run_writes_nothing() -> None:
    hudoc = FakeHudoc(ROWS)
    output = run(hudoc, None, "--dry-run")
    assert "Dry run: 2 documents would be imported into 'echr'" in output
    assert '"citation": "I.L. c. Suisse (n° 2), n° 36609/16' in output


def test_limit_stops_downloading() -> None:
    hudoc = FakeHudoc(ROWS)
    es = FakeElasticsearch()
    output = run(hudoc, es, "--limit", "1")
    assert list(es.indexes["echr"]) == ["001-231077"]
    assert hudoc.texts_fetched == ["001-253733", "001-231077"]
    assert "Imported 1 documents" in output


def test_custom_index_and_filters() -> None:
    hudoc = FakeHudoc([IL2_FRE])
    es = FakeElasticsearch()
    run(
        hudoc,
        es,
        "--index",
        "echr_test",
        "--languages",
        "fre",
        "--article",
        "5,5-5",
        "--since",
        "2000-01-01",
        "--until",
        "2024-12-31",
        "--respondent",
        "che",
        "--collections",
        "grandchamber,chamber",
    )
    assert es.indexes["echr_test"]["001-231077"]["collector_name"] == (
        "echr_test"
    )
    query = hudoc.search_params[0]["query"]
    assert '((languageisocode="FRE"))' in query
    assert '((article="5") OR (article="5-5"))' in query
    assert 'kpdate>="2000-01-01T00:00:00.0Z"' in query
    assert 'kpdate<="2024-12-31T00:00:00.0Z"' in query
    assert (
        '((documentcollectionid2="GRANDCHAMBER") OR '
        '(documentcollectionid2="CHAMBER"))'
    ) in query


def test_bulk_failures_are_reported_not_fatal() -> None:
    es = FakeElasticsearch(failing_ids={"001-177720"})
    output = run(FakeHudoc(ROWS), es)
    assert set(es.indexes["echr"]) == {"001-231077"}
    assert "Imported 1 documents into 'echr'" in output
    assert "2 failed" in output
    assert "failed: 001-177720: indexing failed:" in output


def test_nothing_to_index_does_not_touch_a_missing_index() -> None:
    es = FakeElasticsearch()
    output = run(FakeHudoc([ROUX_FRE, MISSING_FRE]), es)
    assert es.indexes == {}
    assert es.indices.refreshed == []
    assert "Imported 0 documents into 'echr'" in output


def test_hudoc_unavailable_is_a_command_error() -> None:
    with pytest.raises(CommandError, match="HUDOC is unavailable"):
        run(FakeHudoc(ROWS, down=True), FakeElasticsearch())


def test_elasticsearch_unavailable_fails_before_downloading() -> None:
    hudoc = FakeHudoc(ROWS)
    with pytest.raises(CommandError, match="Elasticsearch is unavailable"):
        run(hudoc, FakeElasticsearch(down=True))
    assert hudoc.search_params == []
    assert hudoc.texts_fetched == []


@pytest.mark.parametrize(
    "args, message",
    [
        (["--respondent", "Switzerland"], "respondent"),
        (["--languages", "ger"], "language"),
        (["--article", "5 § 5"], "article"),
        (["--collections", "reports"], "collection"),
        (["--since", "12.01.2021"], "--since"),
        (["--since", "2021-02-01", "--until", "2021-01-01"], "since"),
    ],
)
def test_invalid_options(args: list[str], message: str) -> None:
    with pytest.raises(CommandError, match=message):
        run(FakeHudoc(ROWS), FakeElasticsearch(), *args)


# -- source registration ----------------------------------------------------


def test_echr_is_a_searchable_international_source() -> None:
    info = source_info("echr")
    assert info is not None
    assert info.label == "Cour européenne des droits de l'homme (CourEDH)"
    assert info.level == "international"
    assert info.canton == ""
    assert not info.section_rag
    assert "echr" in SEARCH_SOURCE_VALUES
    assert "echr" not in SECTION_SOURCES
    assert validate_selected_indices(["echr", "bundesgericht"]) == [
        "echr",
        "bundesgericht",
    ]
    option = next(
        item for item in get_search_source_options() if item["value"] == "echr"
    )
    assert option == {
        "value": "echr",
        "label": "Cour européenne des droits de l'homme (CourEDH)",
        "level": "international",
        "canton": "",
    }


def test_echr_projects_use_the_generic_rag_pipeline() -> None:
    from literev.tasks import _section_source_for

    with mock.patch(
        "literev.libs.chroma_utils.has_section_collection",
        side_effect=AssertionError("echr has no section collection"),
    ):
        assert _section_source_for(["echr"]) is None


def test_embed_sections_skips_echr_by_default() -> None:
    from literev.management.commands.embed_sections_to_es import (
        Command as EmbedCommand,
    )

    sources = EmbedCommand()._sources("")
    assert "echr" not in sources
    assert "chambre_penale" in sources


def test_rag_section_status_lists_echr_as_generic_by_design() -> None:
    from literev.management.commands import rag_section_status

    out = StringIO()
    with (
        mock.patch.object(rag_section_status, "chroma_client") as chroma,
        mock.patch.object(
            rag_section_status, "has_section_collection", return_value=True
        ),
        mock.patch.object(
            rag_section_status, "get_chamber_collection"
        ) as collection,
    ):
        chroma.list_collections.return_value = []
        collection.return_value.count.return_value = 3
        call_command("rag_section_status", stdout=out)
    lines = out.getvalue().splitlines()
    assert (
        "  Generic pipeline by design (no section embeddings): echr" in lines
    )
    assert not any(line.split()[:1] == ["echr"] for line in lines)


def test_echr_documents_fit_the_project_document_model(project: Any) -> None:
    """A worst-case ECHR document goes through the project workflow."""
    record = HudocRecord.from_columns(
        {
            **IL2_FRE,
            "appno": ";".join(f"{n}/20" for n in range(10000, 10060)),
            "article": ";".join(f"{n}-1-a" for n in range(1, 60)),
            "conclusion": ";".join(
                f"Violation de l'article {n} - Droit" for n in range(60)
            ),
        }
    )
    source = map_record(record, "Texte de l'arrêt.", collector_name="echr")
    assert source is not None
    metadata = ElasticSearchCollector("echr").extract_document_metadata(
        {**source, "id": source["record_key"], "es_score": 1.0}
    )
    assert metadata is not None
    document = Document.objects.get(id=create_document_db(project, metadata))
    assert document.record_key == "001-231077"
    assert document.chamber == "echr"
    assert str(document.decision_date) == "2024-02-20"
    assert document.language == "fr"
    assert document.decision_type.endswith(", …")
    assert document.result.endswith("…")
    assert len(document.standards) <= 512
