# The tests quote French court texts verbatim (typographic apostrophes).
# ruff: noqa: RUF001
"""Tests for ``manage.py import_echr`` and the ``echr`` source registration.

HUDOC is replaced by a fake ``requests`` session serving rows and HTML
trimmed from real responses (recorded 2026-11-30), and Elasticsearch by an
in-memory fake that implements what ``streaming_bulk`` and ``scan`` call.
"""

from __future__ import annotations

import datetime
import json
import re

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
from lr_search import case_law_index_body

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
# A document whose text request is refused (HTTP 403).
BROKEN_ENG = {
    **IL2_FRE,
    "itemid": "001-99999",
    "docname": "CASE OF X v. SWITZERLAND",
    "languageisocode": "ENG",
}
GOOD_ROWS = [ROUX_FRE, MISSING_FRE, IL2_FRE, CLAVIEN_FRE]
ROWS = [*GOOD_ROWS, BROKEN_ENG]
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
# One bilingual Decisions and Reports scan filed under both languages
# (HUDOC labels the English text French too).
TWIN_FRE = {
    **SCAN_FRE,
    "itemid": "001-90001",
    "docname": "M. c. SUISSE",
    "appno": "12345/86",
    "kpdate": "1988-03-07T00:00:00",
    "article": "6;6-1",
}
TWIN_ENG = {
    **TWIN_FRE,
    "itemid": "001-90002",
    "docname": "M. v. SWITZERLAND",
    "languageisocode": "ENG",
    "doctype": "HEDEC",
    "documentcollectionid2": "CASELAW;DECISIONS;DECCOMMISSION;ENG",
}
# A scan whose text layer has no Unicode map (001-82146 and four others).
TILDE_ENG = {
    **TWIN_ENG,
    "itemid": "001-82146",
    "docname": "GEMEINDE ROTHENTHURM v. SWITZERLAND",
    "appno": "13252/87",
    "kpdate": "1988-12-14T00:00:00",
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


BILINGUAL_SCAN = make_pdf(
    [
        "THE FACTS",
        "The applicant is a Swiss citizen who was born in 1940 and lives in",
        "Zurich. He complains that the length of the proceedings before the",
        "courts of the Canton of Zurich was not reasonable and that he did",
        "not have a fair trial.",
        "THE LAW",
        "The applicant complains of the length of the proceedings and of the",
        "violation of his right to a fair hearing. The Commission has examined",
        "the application and considers that it is inadmissible for the",
        "reasons that follow. It is of the opinion that the applicant has not",
        "exhausted the remedies that were available to him in the domestic",
        "courts of the State.",
        "For these reasons, the Commission DECLARES THE APPLICATION",
        "INADMISSIBLE.",
    ]
)
PDFS = {
    "001-87911": make_pdf(
        [
            "EN FAIT",
            "Le requerant fut interne dans divers etablissements psychiatriques",
            "en Suisse pendant vingt-trois ans, jusqu'en 1984.",
            "24",
        ]
    ),
    "001-90001": BILINGUAL_SCAN,
    "001-90002": BILINGUAL_SCAN,
    "001-82146": make_pdf(
        ["~~~~~~~~~~ ~~~ ~~~~~~~ ~", "~~~~~~~~ ~~ ~~~~~~~~~~~ ~~~~~~~ ~"] * 4
    ),
}
# Scans: page images only.
SCAN_HTML = (
    '<div class="pdfOutput_ pdfOutput_02"><img class="pdfOutput_04" '
    'src="data:image/png;base64,iVBORw0KGgo=" /></div>'
)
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
    "001-87911": SCAN_HTML,
    "001-90001": SCAN_HTML,
    "001-90002": SCAN_HTML,
    "001-82146": SCAN_HTML,
}
DECISION_HTML = (
    "<div><p>DÉCISION</p><p>GRIEF</p><p>Le requérant se plaint de la durée "
    "de la procédure.</p></div>"
)


def numbered_rows(count: int) -> list[dict[str, Any]]:
    """Distinct decisions (own application number) with text."""
    return [
        {**CLAVIEN_FRE, "itemid": f"001-{number}", "appno": f"{number}/20"}
        for number in range(1, count + 1)
    ]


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
    """A ``requests.Session`` stand-in answering like HUDOC.

    ``page_cap`` limits the rows per search page; ``hidden`` ids are listed
    by an id-only search (``select=itemid``) but never returned with their
    metadata; ``default_html`` serves ids without a text of their own.
    """

    def __init__(
        self,
        rows: list[dict[str, Any]],
        *,
        down: bool = False,
        page_cap: int = 1000,
        hidden: tuple[str, ...] = (),
        default_html: str = "",
    ):
        self.rows = rows
        self.down = down
        self.page_cap = page_cap
        self.hidden = set(hidden)
        self.default_html = default_html
        self.headers: dict[str, str] = {}
        self.search_params: list[dict[str, str]] = []
        self.texts_fetched: list[str] = []
        self.pdfs_fetched: list[str] = []

    def matches(self, row: dict[str, Any], query: str) -> bool:
        """Whether ``row`` answers ``query``'s filters (all rows do here)."""
        return True

    def search(self, params: dict[str, str]) -> FakeResponse:
        self.search_params.append(dict(params))
        wanted = re.findall(r'itemid="([^"]+)"', params["query"])
        rows = [
            row
            for row in self.rows
            if (not wanted or row["itemid"] in wanted)
            and self.matches(row, params["query"])
        ]
        if params.get("select") != "itemid":
            rows = [row for row in rows if row["itemid"] not in self.hidden]
        start = int(params["start"])
        length = min(int(params["length"]), self.page_cap)
        return FakeResponse(
            payload={
                "resultcount": len(rows),
                "results": [
                    {"columns": dict(row)}
                    for row in rows[start : start + length]
                ],
            }
        )

    def get(
        self, url: str, params: dict[str, str], timeout: Any = None
    ) -> FakeResponse:
        if self.down:
            return FakeResponse(503)
        if url == HUDOC_RESULTS_URL:
            return self.search(params)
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
        if self.default_html and itemid not in {
            row["itemid"] for row in GOOD_ROWS
        }:
            return FakeResponse(text=self.default_html)
        return FakeResponse(204)


class RefusingHudoc(FakeHudoc):
    """Search works; every text request answers ``status``."""

    def __init__(self, rows: list[dict[str, Any]], status: int) -> None:
        super().__init__(rows)
        self.status = status

    def get(
        self, url: str, params: dict[str, str], timeout: Any = None
    ) -> FakeResponse:
        if url == HUDOC_RESULTS_URL:
            return self.search(params)
        self.texts_fetched.append(params["id"])
        return FakeResponse(self.status)


class FlakySearchHudoc(FakeHudoc):
    """Every search page after the first answers 503; the id list works
    unless ``ids_down``."""

    def __init__(self, rows: list[dict[str, Any]], *, ids_down: bool = False):
        super().__init__(rows, page_cap=1)
        self.ids_down = ids_down

    def search(self, params: dict[str, str]) -> FakeResponse:
        by_id = "itemid=" in params["query"]
        if params.get("select") == "itemid":
            if self.ids_down:
                return FakeResponse(503)
            return super().search(params)
        if int(params["start"]) > 0 and not by_id:
            return FakeResponse(503)
        return super().search(params)


class QueryingHudoc(FakeHudoc):
    """Applies the respondent, collection, importance and language clauses
    of a search to the rows, as HUDOC does: one of a row's ``;``-separated
    values must be one of the clause's values.

    A search whose query holds every string of ``failing`` answers HTTP 503,
    except the one-row request that counts its documents.
    """

    FIELDS = (
        "respondent",
        "documentcollectionid2",
        "importance",
        "languageisocode",
    )

    def __init__(
        self, rows: list[dict[str, Any]], *, failing: tuple[str, ...] = ()
    ) -> None:
        super().__init__(rows, default_html=DECISION_HTML)
        self.failing = failing

    def matches(self, row: dict[str, Any], query: str) -> bool:
        for field in self.FIELDS:
            wanted = set(re.findall(rf'\({field}="([^"]+)"\)', query))
            if wanted and not wanted & set(row[field].split(";")):
                return False
        return True

    def search(self, params: dict[str, str]) -> FakeResponse:
        query = params["query"]
        if (
            self.failing
            and all(clause in query for clause in self.failing)
            and params["length"] != "1"
        ):
            self.search_params.append(dict(params))
            return FakeResponse(503)
        return super().search(params)


class ShrinkingHudoc(FakeHudoc):
    """The newest document is withdrawn after the first page was read."""

    def search(self, params: dict[str, str]) -> FakeResponse:
        if int(params["start"]) > 0 and self.rows[0]["itemid"] == "001-1":
            self.rows = self.rows[1:]
        return super().search(params)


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
        self.created: dict[str, dict[str, Any]] = {}

    def exists(self, index: str) -> bool:
        return index in self.es.indexes

    def create(self, index: str, **body: Any) -> None:
        assert index not in self.es.indexes
        self.created[index] = body
        self.es.indexes[index] = {}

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

    def _index(self, meta: dict[str, Any], source: Any) -> dict[str, Any]:
        if meta["_id"] in self.failing_ids:
            return {
                "_index": meta["_index"],
                "_id": meta["_id"],
                "status": 400,
                "error": {"type": "mapper_parsing_exception"},
            }
        self.indexes.setdefault(meta["_index"], {})[meta["_id"]] = source
        return {"_index": meta["_index"], "_id": meta["_id"], "status": 201}

    def _delete(self, meta: dict[str, Any]) -> dict[str, Any]:
        documents = self.indexes.get(meta["_index"], {})
        found = documents.pop(meta["_id"], None) is not None
        return {
            "_index": meta["_index"],
            "_id": meta["_id"],
            "status": 200 if found else 404,
            "result": "deleted" if found else "not_found",
        }

    def bulk(  # type: ignore[override]
        self, *, operations: list[Any], **_kwargs: Any
    ) -> ObjectApiResponse[Any]:
        self.bulk_calls += 1
        lines = [
            json.loads(line) if isinstance(line, (str, bytes)) else line
            for line in operations
        ]
        items = []
        position = 0
        while position < len(lines):
            operation, meta = next(iter(lines[position].items()))
            position += 1
            if operation == "delete":
                items.append({"delete": self._delete(meta)})
                continue
            assert operation == "index"
            items.append({"index": self._index(meta, lines[position])})
            position += 1
        errors = any("error" in next(iter(item.values())) for item in items)
        return api_response({"errors": errors, "items": items})

    def search(  # type: ignore[override]
        self, *, index: str, **_kwargs: Any
    ) -> ObjectApiResponse[Any]:
        hits = [
            {
                "_id": doc_id,
                "_source": {
                    "duplicate_itemids": source.get("duplicate_itemids", [])
                },
            }
            for doc_id, source in self.indexes.get(index, {}).items()
        ]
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


def _call(
    hudoc: FakeHudoc, es: FakeElasticsearch | None, out: StringIO, *args: str
) -> None:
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


def run(hudoc: FakeHudoc, es: FakeElasticsearch | None, *args: str) -> str:
    """Run the command, which must succeed; return its output."""
    out = StringIO()
    _call(hudoc, es, out, *args)
    return out.getvalue()


def run_failing(
    hudoc: FakeHudoc, es: FakeElasticsearch | None, *args: str
) -> tuple[str, str]:
    """Run the command, which must fail; return its output and error."""
    out = StringIO()
    with pytest.raises(CommandError) as error:
        _call(hudoc, es, out, *args)
    return out.getvalue(), str(error.value)


def test_import_indexes_documents_and_reports_skips() -> None:
    hudoc = FakeHudoc(ROWS)
    es = FakeElasticsearch()
    output, error = run_failing(hudoc, es)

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
    assert il2["credit"] == "© ECHR-CEDH"
    assert il2["duplicate_itemids"] == []
    assert "window.__CF" not in il2["document_text"]
    assert stored["001-177720"]["citation"] == (
        "Clavien c. Suisse (déc.), n° 16730/15, 12 septembre 2017"
    )
    assert es.indices.refreshed == ["echr"]
    # A new index gets the case-law text analyzer (elision).
    assert es.indices.created == {"echr": case_law_index_body()}
    assert (
        "Imported 2 documents into 'echr' (0 of them OCR text of scans, "
        "0 truncated; 5 read from HUDOC, 0 already indexed, 1 untranslated "
        "placeholders, 0 duplicate language twins, 1 without text, "
        "0 unreadable scans, 1 failed)." in output
    )
    # Placeholders are not downloaded; documents without text are reported
    # after the PDF rendition was tried too.
    assert "001-253732" not in hudoc.texts_fetched
    assert hudoc.pdfs_fetched == ["001-253733"]
    assert "No text on HUDOC yet (re-run later): 001-253733" in output
    assert "failed: 001-99999: HUDOC text for 001-99999 answered HTTP 403" in (
        output
    )
    # A failed document makes the command fail (non-zero exit status).
    assert error == "1 failures and 0 documents missing; see above."

    # The default query: Swiss judgments, decisions and Commission reports
    # in French and English.
    query = hudoc.search_params[0]["query"]
    assert '(respondent="CHE")' in query
    assert '(documentcollectionid2="JUDGMENTS")' in query
    assert '(documentcollectionid2="DECISIONS")' in query
    assert '(documentcollectionid2="REPORTS")' in query
    assert '(languageisocode="FRE") OR (languageisocode="ENG")' in query
    # After paging, the list of ids is read to check nothing was missed.
    assert hudoc.search_params[-1]["select"] == "itemid"


def test_a_complete_run_succeeds() -> None:
    es = FakeElasticsearch()
    output = run(FakeHudoc(GOOD_ROWS), es)
    assert set(es.indexes["echr"]) == {"001-231077", "001-177720"}
    assert "1 without text, 0 unreadable scans, 0 failed)." in output


def test_scanned_documents_are_imported_from_the_pdf_text_layer() -> None:
    hudoc = FakeHudoc([SCAN_FRE])
    es = FakeElasticsearch()
    output = run(hudoc, es)
    document = es.indexes["echr"]["001-87911"]
    assert document["ocr"] is True
    assert document["truncated"] is False
    assert document["document_text"] == (
        "EN FAIT\n\nLe requerant fut interne dans divers etablissements "
        "psychiatriques en Suisse pendant vingt-trois ans, jusqu'en 1984."
    )
    assert document["citation"] == (
        "K.W. c. Suisse, n° 26382/95, décision de la Commission du "
        "3 décembre 1997"
    )
    assert document["court"] == "Commission européenne des droits de l'homme"
    assert "art. 5 § 5 CEDH" in document["standards"]
    assert hudoc.pdfs_fetched == ["001-87911"]
    assert "Imported 1 documents into 'echr' (1 of them OCR text" in output


def test_scan_without_a_text_layer_is_reported_not_imported() -> None:
    # 001-82146: the PDF's text layer is "~" glyph noise.
    es = FakeElasticsearch()
    es.indexes["echr"] = {"001-82146": {"document_text": "~~~ ~~"}}
    output = run(FakeHudoc([TILDE_ENG]), es)
    assert es.indexes["echr"] == {}
    assert "0 without text, 1 unreadable scans" in output
    assert (
        "Scans without a text layer (need OCR, never imported): 001-82146"
        in output
    )
    assert "re-run later" not in output
    # The noise indexed by an earlier version is removed.
    assert "Removed 1 documents from 'echr'" in output


def test_bilingual_scan_twins_are_imported_once() -> None:
    es = FakeElasticsearch()
    # An earlier run indexed both entries.
    es.indexes["echr"] = {
        "001-90001": {"record_key": "001-90001"},
        "001-90002": {"record_key": "001-90002"},
    }
    hudoc = FakeHudoc([TWIN_FRE, TWIN_ENG])
    output = run(hudoc, es)
    assert set(es.indexes["echr"]) == {"001-90002"}
    kept = es.indexes["echr"]["001-90002"]
    assert kept["language"] == "en"
    assert kept["duplicate_itemids"] == ["001-90001"]
    assert kept["citation"] == (
        "M. v. Switzerland, no. 12345/86, Commission decision of 7 March 1988"
    )
    assert "1 duplicate language twins" in output
    assert "Removed 1 documents from 'echr'" in output

    # A later --skip-existing run neither downloads nor re-adds the twin.
    hudoc = FakeHudoc([TWIN_FRE, TWIN_ENG])
    output = run(hudoc, es, "--skip-existing")
    assert hudoc.texts_fetched == []
    assert set(es.indexes["echr"]) == {"001-90002"}
    assert "2 already indexed" in output


def test_rerun_overwrites_instead_of_duplicating() -> None:
    es = FakeElasticsearch()
    run(FakeHudoc(GOOD_ROWS), es)
    run(FakeHudoc(GOOD_ROWS), es)
    assert len(es.indexes["echr"]) == 2


def test_document_without_text_is_removed_from_the_index() -> None:
    es = FakeElasticsearch()
    es.indexes["echr"] = {"001-253733": {"record_key": "001-253733"}}
    run(FakeHudoc([MISSING_FRE]), es)
    assert es.indexes["echr"] == {}


def test_skip_existing_does_not_download_indexed_documents() -> None:
    es = FakeElasticsearch()
    es.indexes["echr"] = {"001-231077": {"record_key": "001-231077"}}
    hudoc = FakeHudoc(GOOD_ROWS)
    output = run(hudoc, es, "--skip-existing")
    assert "001-231077" not in hudoc.texts_fetched
    assert "001-177720" in hudoc.texts_fetched
    assert "1 documents already in 'echr'." in output
    assert "Imported 1 documents into 'echr'" in output
    assert "1 already indexed" in output
    # The existing document is left as it was, and so is the index.
    assert es.indexes["echr"]["001-231077"] == {"record_key": "001-231077"}
    assert es.indices.created == {}


@pytest.mark.parametrize("value", ["true", "TRUE", "yes"])
def test_skip_existing_takes_the_makim_form(value: str) -> None:
    es = FakeElasticsearch()
    es.indexes["echr"] = {"001-231077": {"record_key": "001-231077"}}
    hudoc = FakeHudoc(GOOD_ROWS)
    output = run(hudoc, es, "--skip-existing", value)
    assert "001-231077" not in hudoc.texts_fetched
    assert "1 already indexed" in output
    # false downloads everything again.
    hudoc = FakeHudoc(GOOD_ROWS)
    run(hudoc, es, "--skip-existing", "false")
    assert "001-231077" in hudoc.texts_fetched


def test_since_days_reads_the_last_days_for_a_scheduled_run() -> None:
    hudoc = FakeHudoc([IL2_FRE])
    es = FakeElasticsearch()
    with mock.patch.object(
        import_echr.timezone,
        "localdate",
        return_value=datetime.date(2026, 12, 9),
    ):
        output = run(
            hudoc, es, "--since-days", "45", "--skip-existing", "true"
        )
    assert "Documents dated on or after 2026-10-25 (--since-days 45)." in (
        output
    )
    assert (
        'kpdate>="2026-10-25T00:00:00.0Z"' in hudoc.search_params[0]["query"]
    )
    # The same window applies to every search of the leading scope.
    hudoc = FakeHudoc([IL2_FRE])
    with mock.patch.object(
        import_echr.timezone,
        "localdate",
        return_value=datetime.date(2026, 12, 9),
    ):
        run(hudoc, es, "--scope", "leading", "--since-days", "45")
    searches = [p for p in hudoc.search_params if p.get("select") != "itemid"]
    assert searches
    assert all(
        'kpdate>="2026-10-25T00:00:00.0Z"' in p["query"] for p in searches
    )


def test_itemid_option_refreshes_chosen_documents() -> None:
    es = FakeElasticsearch()
    hudoc = FakeHudoc(GOOD_ROWS)
    output = run(hudoc, es, "--itemid", "001-177720")
    assert set(es.indexes["echr"]) == {"001-177720"}
    assert hudoc.texts_fetched == ["001-177720"]
    assert 'itemid="001-177720"' in hudoc.search_params[0]["query"]
    assert "HUDOC:" not in output


def test_itemid_option_reports_unknown_documents() -> None:
    output, error = run_failing(
        FakeHudoc(GOOD_ROWS),
        FakeElasticsearch(),
        "--itemid",
        "001-177720,001-424242",
    )
    assert "missing: 001-424242" in output
    assert error == "0 failures and 1 documents missing; see above."


def test_dry_run_writes_nothing() -> None:
    hudoc = FakeHudoc(GOOD_ROWS)
    output = run(hudoc, None, "--dry-run")
    assert "Dry run: 2 documents would be imported into 'echr'" in output
    assert '"citation": "I.L. c. Suisse (n° 2), n° 36609/16' in output


def test_limit_stops_downloading() -> None:
    hudoc = FakeHudoc(GOOD_ROWS)
    es = FakeElasticsearch()
    output = run(hudoc, es, "--limit", "1")
    assert list(es.indexes["echr"]) == ["001-231077"]
    assert hudoc.texts_fetched == ["001-253733", "001-231077"]
    assert "Imported 1 documents" in output
    # A limited run does not check for documents it did not read.
    assert all(p.get("select") != "itemid" for p in hudoc.search_params)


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


def test_german_and_italian_translations_can_be_added() -> None:
    brun_ger = {
        **CLAVIEN_FRE,
        "itemid": "001-91001",
        "docname": (
            "CASE OF BRUN v. SWITZERLAND - [German Translation] summary by "
            "the Austrian Institute for Human Rights (ÖIM)"
        ),
        "languageisocode": "GER",
    }
    hudoc = FakeHudoc([brun_ger], default_html=DECISION_HTML)
    es = FakeElasticsearch()
    run(hudoc, es, "--languages", "ger,ita")
    document = es.indexes["echr"]["001-91001"]
    assert document["language"] == "de"
    assert document["unofficial_translation"] is True
    assert document["credit"] == (
        "Nichtamtliche Übersetzung (Zusammenfassung): Austrian Institute "
        "for Human Rights (ÖIM)"
    )
    assert document["citation"] == (
        "Brun gegen Schweiz (Entsch.), Nr. 16730/15, 12. September 2017"
    )
    assert (
        '(languageisocode="GER") OR (languageisocode="ITA")'
        in (hudoc.search_params[0]["query"])
    )


def test_bulk_failures_fail_the_command() -> None:
    es = FakeElasticsearch(failing_ids={"001-177720"})
    output, error = run_failing(FakeHudoc(GOOD_ROWS), es)
    assert set(es.indexes["echr"]) == {"001-231077"}
    assert "Imported 1 documents into 'echr'" in output
    assert "1 failed" in output
    assert "failed: 001-177720: index failed:" in output
    assert error == "1 failures and 0 documents missing; see above."


def test_nothing_to_index_does_not_touch_a_missing_index() -> None:
    es = FakeElasticsearch()
    output = run(FakeHudoc([ROUX_FRE, MISSING_FRE]), es)
    assert es.indexes == {}
    assert es.indices.refreshed == []
    assert "Imported 0 documents into 'echr'" in output


# -- HUDOC failing during the run (reviewer probes) --------------------------


def test_search_stopping_early_is_recovered_from_the_id_list() -> None:
    # Page 2 of the search keeps failing (HTTP 503): the documents it would
    # have listed are fetched by id after comparing with the list of ids.
    hudoc = FlakySearchHudoc([IL2_FRE, CLAVIEN_FRE, SCAN_FRE])
    es = FakeElasticsearch()
    output = run(hudoc, es)
    assert "Search stopped early: HUDOC request" in output
    assert "2 documents missed by paging; fetching them." in output
    assert set(es.indexes["echr"]) == {"001-231077", "001-177720", "001-87911"}


def test_search_stopping_early_without_recovery_fails() -> None:
    hudoc = FlakySearchHudoc([IL2_FRE, CLAVIEN_FRE], ids_down=True)
    es = FakeElasticsearch()
    output, error = run_failing(hudoc, es)
    assert set(es.indexes["echr"]) == {"001-231077"}
    assert "failed: HUDOC search failed, documents may be missing" in output
    assert error == "1 failures and 0 documents missing; see above."


def test_document_lost_by_paging_is_detected_and_fetched() -> None:
    # The newest document is withdrawn after the first page: the others
    # move up one place and 001-4 would never be returned.
    hudoc = ShrinkingHudoc(
        numbered_rows(6), page_cap=3, default_html=DECISION_HTML
    )
    es = FakeElasticsearch()
    output = run(hudoc, es)
    assert "1 documents missed by paging; fetching them." in output
    assert "No longer listed by HUDOC (withdrawn during the run): 001-1" in (
        output
    )
    assert set(es.indexes["echr"]) == {f"001-{n}" for n in range(1, 7)}


def test_documents_hudoc_lists_but_does_not_return_fail_the_command() -> None:
    hudoc = FakeHudoc(GOOD_ROWS, hidden=("001-177720",))
    output, error = run_failing(hudoc, FakeElasticsearch())
    assert "missing: 001-177720" in output
    assert error == "0 failures and 1 documents missing; see above."


@pytest.mark.parametrize("status", [403, 429])
def test_hudoc_refusing_requests_stops_the_import(status: int) -> None:
    # Cloudflare challenges (403) or sustained rate limiting (429): stop
    # after five documents in a row instead of trying all fifty.
    es = FakeElasticsearch()
    hudoc = RefusingHudoc(numbered_rows(50), status)
    output, error = run_failing(hudoc, es)
    attempts = 1 if status == 403 else 5
    assert len(hudoc.texts_fetched) == 5 * attempts
    assert error.startswith(
        "Import stopped: HUDOC refused 5 requests in a row"
    )
    assert "re-run with --skip-existing to resume" in error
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
        (["--languages", "rus"], "language"),
        (["--article", "5 § 5"], "article"),
        (["--collections", "judgements"], "collection"),
        (["--since", "12.01.2021"], "--since"),
        (["--since", "2021-02-01", "--until", "2021-01-01"], "since"),
        (["--since", "2021-02-01", "--since-days", "45"], "--since-days"),
        (["--since-days", "-1"], "--since-days"),
        (["--since-days", "a week"], "--since-days"),
        (["--skip-existing", "maybe"], "--skip-existing"),
        (["--itemid", "231077"], "itemid"),
        (["--respondent", ""], "respondent"),
        (["--importance", "key"], "importance"),
        (["--importance", "5"], "importance"),
        (["--scope", "leading", "--respondent", "che"], "drop --respondent"),
        (
            [
                "--scope",
                "leading",
                "--collections",
                "chamber",
                "--importance",
                "1",
            ],
            "drop --collections, --importance",
        ),
        (["--count-only", "--itemid", "001-177720"], "--count-only"),
    ],
)
def test_invalid_options(args: list[str], message: str) -> None:
    hudoc = FakeHudoc(ROWS)
    with pytest.raises(CommandError, match=message):
        run(hudoc, FakeElasticsearch(), *args)
    assert hudoc.texts_fetched == []


# -- the leading case law of every State (--scope leading) -------------------

# Hand-made rows in HUDOC's shape (itemids invented). A Swiss Grand Chamber
# judgment, found again by the Grand Chamber and key-case searches.
SWISS_GC_FRE = {
    **IL2_FRE,
    "itemid": "001-990120",
    "docname": "AFFAIRE AL-DULIMI ET MONTANA MANAGEMENT INC. c. SUISSE",
    "appno": "5809/08",
    "doctypebranch": "GRANDCHAMBER",
    "documentcollectionid2": "CASELAW;JUDGMENTS;GRANDCHAMBER;FRE",
    "kpdate": "2016-06-21T00:00:00",
    "judgementdate": "21/06/2016 00:00:00",
    "importance": "1",
}
# A Grand Chamber key case against Turkey, also a key-case judgment.
SALDUZ_ENG = {
    **SWISS_GC_FRE,
    "itemid": "001-990101",
    "docname": "CASE OF SALDUZ v. TURKEY",
    "appno": "36391/02",
    "doctype": "HEJUD",
    "documentcollectionid2": "CASELAW;JUDGMENTS;GRANDCHAMBER;ENG",
    "kpdate": "2008-11-27T00:00:00",
    "judgementdate": "27/11/2008 00:00:00",
    "languageisocode": "ENG",
    "respondent": "TUR",
}
KEY_CHAMBER_FRE = {
    **IL2_FRE,
    "itemid": "001-990104",
    "docname": "AFFAIRE A.B. c. FRANCE",
    "appno": "12001/16",
    "kpdate": "2020-03-03T00:00:00",
    "judgementdate": "03/03/2020 00:00:00",
    "respondent": "FRA",
    "importance": "1",
}
KEY_DECISION_ENG = {
    **CLAVIEN_FRE,
    "itemid": "001-990109",
    "docname": "I.J. v. GERMANY",
    "appno": "12005/16",
    "doctype": "HEDEC",
    "documentcollectionid2": "CASELAW;DECISIONS;ADMISSIBILITY;ENG",
    "kpdate": "2018-01-09T00:00:00",
    "languageisocode": "ENG",
    "respondent": "DEU",
    "importance": "1",
}
LEVEL2_ENG = {
    **KEY_CHAMBER_FRE,
    "itemid": "001-990105",
    "docname": "CASE OF C.D. v. ITALY",
    "appno": "12002/16",
    "doctype": "HEJUD",
    "documentcollectionid2": "CASELAW;JUDGMENTS;CHAMBER;ENG",
    "kpdate": "2021-03-04T00:00:00",
    "judgementdate": "04/03/2021 00:00:00",
    "languageisocode": "ENG",
    "respondent": "ITA",
    "importance": "3",
}
# Out of the scope: a Chamber judgment of level 3 and an ordinary
# inadmissibility decision against other States.
LEVEL3_FRE = {
    **KEY_CHAMBER_FRE,
    "itemid": "001-990107",
    "docname": "AFFAIRE E.F. c. TURQUIE",
    "appno": "12003/16",
    "kpdate": "2019-05-07T00:00:00",
    "judgementdate": "07/05/2019 00:00:00",
    "respondent": "TUR",
    "importance": "4",
}
OTHER_DECISION_FRE = {
    **CLAVIEN_FRE,
    "itemid": "001-990110",
    "docname": "K.L. c. BELGIQUE",
    "appno": "12006/16",
    "kpdate": "2017-06-13T00:00:00",
    "respondent": "BEL",
}
SCOPE_ROWS = [
    IL2_FRE,
    LEVEL2_ENG,
    KEY_CHAMBER_FRE,
    LEVEL3_FRE,
    KEY_DECISION_ENG,
    CLAVIEN_FRE,
    OTHER_DECISION_FRE,
    SWISS_GC_FRE,
    SALDUZ_ENG,
]
IN_SCOPE = {
    "001-231077",
    "001-177720",
    "001-990120",
    "001-990101",
    "001-990104",
    "001-990109",
    "001-990105",
}


def test_leading_scope_imports_each_document_once() -> None:
    hudoc = QueryingHudoc(SCOPE_ROWS)
    es = FakeElasticsearch()
    output = run(hudoc, es, "--scope", "leading")

    assert set(es.indexes["echr"]) == IN_SCOPE
    # A document found by several searches is downloaded once.
    assert sorted(hudoc.texts_fetched) == sorted(IN_SCOPE)
    for line in (
        "HUDOC, switzerland: 3 documents match (every case against "
        "Switzerland).",
        "HUDOC, grand-chamber: 2 documents match",
        "HUDOC, key-judgments: 3 documents match",
        "HUDOC, key-decisions: 1 documents match",
        "HUDOC, chamber-level-2: 1 documents match",
        "HUDOC: 10 documents match in all (a document found by several "
        "searches is imported once).",
        "Part 1/5, switzerland: every case against Switzerland.",
        "Part 5/5, chamber-level-2: Chamber judgments of level 2, every "
        "State.",
        "Imported 7 documents into 'echr'",
        "7 read from HUDOC",
        "3 documents found again by a later search of the scope were "
        "handled once.",
    ):
        assert line in output
    # The searches run in the scope's order, each checked by its id list.
    searches = [
        params["query"]
        for params in hudoc.search_params
        if params["length"] != "1" and params.get("select") != "itemid"
    ]
    assert ['respondent="CHE"' in query for query in searches] == [
        True,
        False,
        False,
        False,
        False,
    ]
    assert 'importance="3"' in searches[-1]

    # What research ranks by is stored on every document.
    salduz = es.indexes["echr"]["001-990101"]
    assert salduz["respondents"] == ["TUR"]
    assert salduz["importance"] == 1
    assert salduz["grand_chamber"] is True
    assert salduz["citation"] == (
        "Salduz v. Turkey [GC], no. 36391/02, 27 November 2008"
    )
    assert es.indexes["echr"]["001-990120"]["respondents"] == ["CHE"]
    assert es.indexes["echr"]["001-990120"]["grand_chamber"] is True
    level2 = es.indexes["echr"]["001-990105"]
    assert (level2["importance"], level2["grand_chamber"]) == (3, False)


def test_an_interrupted_scope_resumes_with_skip_existing() -> None:
    es = FakeElasticsearch()
    first = QueryingHudoc(SCOPE_ROWS)
    run(first, es, "--scope", "leading", "--limit", "4")
    assert len(es.indexes["echr"]) == 4

    second = QueryingHudoc(SCOPE_ROWS)
    output = run(second, es, "--scope", "leading", "--skip-existing")
    assert set(es.indexes["echr"]) == IN_SCOPE
    # Only what the first run did not import is downloaded.
    assert set(first.texts_fetched).isdisjoint(second.texts_fetched)
    assert set(first.texts_fetched) | set(second.texts_fetched) == IN_SCOPE
    assert "4 already indexed" in output


def test_a_failing_search_does_not_stop_the_scope() -> None:
    hudoc = QueryingHudoc(
        SCOPE_ROWS,
        failing=('(documentcollectionid2="DECISIONS")', '(importance="1")'),
    )
    es = FakeElasticsearch()
    output, error = run_failing(hudoc, es, "--scope", "leading")
    # The key-case decision is missing; the next search still ran.
    assert set(es.indexes["echr"]) == IN_SCOPE - {"001-990109"}
    assert "001-990105" in es.indexes["echr"]
    assert "Search stopped early (key-decisions): HUDOC request" in output
    assert (
        "failed: HUDOC search failed, documents may be missing "
        "(key-decisions): HUDOC request"
    ) in output
    assert error == "1 failures and 0 documents missing; see above."


def test_count_only_downloads_nothing_and_leaves_elasticsearch_alone() -> None:
    hudoc = QueryingHudoc(SCOPE_ROWS)
    output = run(hudoc, None, "--scope", "leading", "--count-only")
    assert "HUDOC: 10 documents match in all" in output
    assert hudoc.texts_fetched == []
    assert [params["length"] for params in hudoc.search_params] == ["1"] * 5

    hudoc = QueryingHudoc(SCOPE_ROWS)
    output = run(
        hudoc, None, "--respondent", "all", "--importance", "1", "--count-only"
    )
    # Key cases of every State and collection: Al-Dulimi, Salduz, A.B. and
    # I.J.
    assert output == "HUDOC: 4 documents match.\n"
    query = hudoc.search_params[0]["query"]
    assert "respondent=" not in query
    assert '((importance="1"))' in query


def test_level_3_chamber_judgments_of_every_state_can_be_added() -> None:
    hudoc = QueryingHudoc(SCOPE_ROWS)
    output = run(
        hudoc,
        None,
        "--respondent",
        "all",
        "--collections",
        "chamber",
        "--importance",
        "4",
        "--dry-run",
    )
    assert "Dry run: 2 documents would be imported" in output
    assert sorted(hudoc.texts_fetched) == ["001-231077", "001-990107"]


# -- source registration ----------------------------------------------------


ECHR_LABEL = (
    "Cour européenne des droits de l'homme (CourEDH) — affaires suisses et "
    "jurisprudence de principe"
)


def test_echr_is_a_searchable_international_source() -> None:
    info = source_info("echr")
    assert info is not None
    # The source covers the Court's leading case law, not only Switzerland.
    assert info.label == ECHR_LABEL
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
    assert option["label"] == ECHR_LABEL
    assert option["level"] == "international"
    assert option["canton"] == ""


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
    prefix = "  Generic pipeline by design (no section embeddings): "
    generic = next(line for line in lines if line.startswith(prefix))
    assert "echr" in generic[len(prefix) :].split(", ")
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
