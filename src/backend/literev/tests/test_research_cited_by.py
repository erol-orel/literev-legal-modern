"""Unit tests for « Cité par » (``libs.research.cited_by``).

The Elasticsearch client is a mock; the texts and passages are trimmed from
decisions of the corpus.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from elasticsearch import ConnectionError as ESConnectionError
from elasticsearch import NotFoundError

from literev.libs.research.case_law import CaseLawUnavailable
from literev.libs.research.cited_by import (
    PAGE_SIZE,
    citation_forms,
    cited_by,
)
from lr_search import HIGHLIGHT_POST, HIGHLIGHT_PRE

# Head of ATF 143 IV 339.
ATF_HEAD = (
    "Urteilskopf\n\n\n143 IV 339\n\n\n43. Extrait de l'arrêt de la Cour de "
    "droit pénal dans la cause X. contre Ministère public de la République "
    "et canton de Genève (recours en matière pénale)\n\n6B_478/2016 du 8 "
    "juin 2017\n\n  \n  \n\nRegeste\n\nArt. 429 al. 1 let. c CPP; voir "
    "aussi l'arrêt 6B_1/2015."
)
ATF_DOCUMENT = {
    "record_key": "CH_BGE_006_BGE-143-IV-339_2017",
    "citation": "ATF 143 IV 339",
    "decision_type": "BGE 143 IV 339",
    "decision_date": "2017-06-08",
    "language": "fr",
    "document_text": ATF_HEAD,
}


def _mark(text: str, phrase: str) -> str:
    return text.replace(phrase, f"{HIGHLIGHT_PRE}{phrase}{HIGHLIGHT_POST}")


def _hit(index: str, record_key: str, *fragments: str, **source) -> dict:
    return {
        "_index": index,
        "_id": record_key,
        "_source": {"record_key": record_key, **source},
        "highlight": {"document_text": list(fragments)},
    }


def _client(document: dict, *responses: dict) -> MagicMock:
    client = MagicMock()
    client.get.return_value = {"found": True, "_source": document}
    client.msearch.return_value = {"responses": list(responses)}
    return client


def _page(*hits: dict, total: int | None = None) -> dict:
    count = len(hits) if total is None else total
    return {"hits": {"total": {"value": count}, "hits": list(hits)}}


class TestCitationForms:
    def test_leading_decision_and_the_judgment_it_publishes(self) -> None:
        forms = citation_forms("atf", ATF_DOCUMENT)
        assert forms.phrases == ("143 IV 339", "6B_478/2016")
        assert forms.docket == "6B_478/2016"
        assert set(forms.own_references) == {
            "ATF 143 IV 339",
            "BGE 143 IV 339",
            "DTF 143 IV 339",
            "6B_478/2016",
        }

    def test_federal_court_judgment(self) -> None:
        forms = citation_forms(
            "bundesgericht",
            {"citation": "6B_1160/2022", "decision_type": "6B_1160/2022"},
        )
        assert forms.phrases == ("6B_1160/2022",)
        assert forms.own_references == ("6B_1160/2022",)
        assert forms.docket == "6B_1160/2022"

    @pytest.mark.parametrize(
        ("citation", "phrases"),
        [
            ("ARMP.2021.71", ("ARMP.2021.71",)),
            ("UH110338", ("UH110338",)),
            ("CAPE 6 décembre 2019/429", ("CAPE 6 décembre 2019/429",)),
            ("501 2017 35", ("501 2017 35",)),
            # Too common to search: no phrase, so no result.
            ("2020/12", ()),
        ],
    )
    def test_cantonal_case_numbers(
        self, citation: str, phrases: tuple[str, ...]
    ) -> None:
        forms = citation_forms("vd_tc", {"citation": citation})
        assert forms.phrases == phrases
        assert forms.docket is None

    def test_echr_application_numbers(self) -> None:
        forms = citation_forms(
            "echr",
            {
                "citation": "Eigel c. Suisse (déc.), n° 29553/08, 2014",
                "decision_type": "29553/08",
                "application_numbers": ["29553/08", "x"],
            },
        )
        assert forms.phrases == ("29553/08",)


class TestCitedBy:
    def test_page_of_citing_decisions_with_passages(self) -> None:
        passage = (
            "L'indemnité allouée doit toutefois être équitable (ATF 143 IV "
            "339, consid. 3.1 ; 141 III 97, consid. 11.2)."
        )
        followed = (
            "Selon la jurisprudence, l'arrestation au sens de l'art. 217 CPP "
            "constitue une mesure privative de liberté (ATF 143 IV 339 "
            "consid. 3.2)."
        )
        client = _client(
            ATF_DOCUMENT,
            _page(
                _hit(
                    "ju_tpi-20261201161006",
                    "JU_TPI_1",
                    _mark(passage, "143 IV 339"),
                    citation="TPI 2026 66",
                    decision_date="2026-09-23",
                    collector_name="ju_tpi",
                ),
                _hit(
                    "vd_tc",
                    "VD_TC_1",
                    _mark(followed, "143 IV 339"),
                    citation="CAPE 30 juillet 2019/315",
                    decision_date="2019-07-30",
                ),
                total=254,
            ),
            _page(),
        )

        result = cited_by(
            "atf", "CH_BGE_006_BGE-143-IV-339_2017", client=client
        )

        assert result is not None
        assert {
            key: result[key]
            for key in (
                "source",
                "citation",
                "phrases",
                "page",
                "page_size",
                "total",
                "has_more",
                "signals",
                "published_as",
            )
        } == {
            "source": "atf",
            "citation": "ATF 143 IV 339",
            "phrases": ["143 IV 339", "6B_478/2016"],
            "page": 1,
            "page_size": PAGE_SIZE,
            "total": 254,
            "has_more": True,
            "signals": [],
            "published_as": None,
        }
        first, second = result["results"]
        assert first["source"] == "ju_tpi"
        assert first["citation"] == "TPI 2026 66"
        assert first["decision_date"] == "2026-09-23"
        assert first["treatment"] == "cited"
        [quoted] = first["passages"]
        assert quoted["text"] == passage
        start, end = quoted["highlights"][0]
        assert passage[start:end] == "143 IV 339"
        assert second["treatment"] == "followed"

        # One msearch: the page, then the negative-cue search.
        searches = client.msearch.call_args.kwargs["searches"]
        assert len(searches) == 4
        header, body = searches[0], searches[1]
        assert "atf" in header["index"].split(",")
        assert "bundesgericht" in header["index"].split(",")
        must_not = body["query"]["bool"]["must_not"]
        assert {"ids": {"values": ["CH_BGE_006_BGE-143-IV-339_2017"]}} in (
            must_not
        )
        assert "intervals" in str(searches[3])

    def test_negative_signals_need_the_citation_in_the_passage(self) -> None:
        negative = (
            "Il y a lieu d'opérer un revirement de jurisprudence : "
            "l'ATF 143 IV 339 ne saurait être maintenu."
        )
        elsewhere = "Un revirement de jurisprudence est intervenu."
        client = _client(
            ATF_DOCUMENT,
            _page(),
            _page(
                _hit(
                    "bundesgericht",
                    "BGER_1",
                    _mark(negative, "143 IV 339"),
                    citation="6B_1/2026",
                ),
                _hit(
                    "bundesgericht",
                    "BGER_2",
                    _mark(elsewhere, "revirement"),
                    citation="6B_2/2026",
                ),
            ),
        )

        result = cited_by("atf", "x", client=client)

        assert result is not None
        [signal] = result["signals"]
        assert signal["citation"] == "6B_1/2026"
        assert signal["treatment"] == "overruled"
        assert [p["text"] for p in signal["passages"]] == [negative]

    def test_published_version_of_a_federal_court_judgment(self) -> None:
        client = _client(
            {
                "record_key": "CH_BGer_006_6B-1160-2022_2023-05-01",
                "citation": "6B_1160/2022",
                "decision_type": "6B_1160/2022",
                "decision_date": "2023-05-01",
            },
            _page(),
            _page(),
            _page(
                _hit(
                    "atf",
                    "CH_BGE_006_BGE-149-IV-289_2023",
                    citation="ATF 149 IV 289",
                    decision_date="2023-05-01",
                )
            ),
        )

        result = cited_by(
            "bundesgericht",
            "CH_BGer_006_6B-1160-2022_2023-05-01",
            client=client,
        )

        assert result is not None
        assert result["published_as"] == {
            "source": "atf",
            "record_key": "CH_BGE_006_BGE-149-IV-289_2023",
            "citation": "ATF 149 IV 289",
            "decision_date": "2023-05-01",
        }
        searches = client.msearch.call_args.kwargs["searches"]
        assert len(searches) == 6
        # The ATF of the same day is the same decision, not a citing one.
        assert "2023-05-01" in str(searches[1]["query"]["bool"]["must_not"])

    def test_pages(self) -> None:
        client = _client(ATF_DOCUMENT, _page(total=45), _page())
        result = cited_by("atf", "x", page=3, client=client)
        assert result is not None
        assert client.msearch.call_args.kwargs["searches"][1]["from"] == 40
        assert result["page"] == 3
        assert result["has_more"] is False

    def test_no_phrase_means_no_search(self) -> None:
        client = _client({"record_key": "x", "citation": "2020/12"})
        result = cited_by("vd_tc", "x", client=client)
        assert result is not None
        assert result["total"] == 0
        assert result["results"] == []
        client.msearch.assert_not_called()

    def test_unknown_source_or_decision_is_none(self) -> None:
        client = MagicMock()
        assert cited_by(".security", "x", client=client) is None
        client.get.assert_not_called()
        client.get.side_effect = NotFoundError(
            "not found", MagicMock(status=404), {}
        )
        client.search.return_value = {"hits": {"hits": []}}
        assert cited_by("atf", "missing", client=client) is None

    def test_outage_raises(self) -> None:
        client = _client(ATF_DOCUMENT)
        client.msearch.side_effect = ESConnectionError("down")
        with pytest.raises(CaseLawUnavailable):
            cited_by("atf", "x", client=client)

    def test_failed_main_search_raises_but_a_failed_signal_search_not(
        self,
    ) -> None:
        error = {"error": {"type": "search_phase_execution_exception"}}
        with pytest.raises(CaseLawUnavailable):
            cited_by("atf", "x", client=_client(ATF_DOCUMENT, error, _page()))
        result = cited_by(
            "atf", "x", client=_client(ATF_DOCUMENT, _page(total=0), error)
        )
        assert result is not None
        assert result["signals"] == []
