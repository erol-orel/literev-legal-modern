"""Unit tests for « Cité par » and the subsequent history.

``libs.research.cited_by``. The Elasticsearch client is a mock; the texts
and passages are trimmed from decisions of the corpus.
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
    decision_history,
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
CANTONAL_DOCUMENT = {
    "record_key": "NE_TC_008_ARMP-2023-167_2024-01-22",
    "citation": "ARMP.2023.167",
    "decision_date": "2024-01-22",
    "language": "fr",
}
# Trimmed from 7B_229/2024.
APPEAL_RULING = (
    "Arrêt du 24 juin 2025 IIe Cour de droit pénal. Objet Ordonnance de "
    "classement (indemnisation), recours contre l'arrêt rendu le 22 janvier "
    "2024 par l'Autorité de recours en matière pénale du Tribunal cantonal "
    "de la République et canton de Neuchâtel (ARMP.2023.167/sk). Faits : "
    "A. Le ministère public a classé la procédure. Par ces motifs, le "
    "Tribunal fédéral prononce : 1. Le recours est rejeté dans la mesure où "
    "il est recevable. 2. Les frais judiciaires sont mis à la charge du "
    "recourant. Lausanne, le 24 juin 2025"
)


def _mark(text: str, phrase: str) -> str:
    return text.replace(phrase, f"{HIGHLIGHT_PRE}{phrase}{HIGHLIGHT_POST}")


def _hit(index: str, record_key: str, *fragments: str, **source) -> dict:
    return {
        "_index": index,
        "_id": record_key,
        "_source": {"record_key": record_key, **source},
        "highlight": {"document_text": list(fragments)},
    }


def _text_hit(index: str, record_key: str, text: str, **source) -> dict:
    """A hit returned with its full text (signal and appeal searches)."""
    return {
        "_index": index,
        "_id": record_key,
        "_source": {"record_key": record_key, "document_text": text, **source},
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
        assert forms.docket is None
        assert set(forms.own_references) == {
            "ATF 143 IV 339",
            "BGE 143 IV 339",
            "DTF 143 IV 339",
            "6B_478/2016",
        }

    def test_every_docket_of_a_joined_or_old_judgment(self) -> None:
        head = (
            "Urteilskopf\n\n144 IV 52\n\n7. Extrait de l'arrêt de la Cour de "
            "droit pénal dans la cause X. contre Y. (recours en matière "
            "pénale)\n6B_1265/2017, 6B_1271/2017 du 5 avril 2018\n\nRegeste"
            "\n\nVoir l'arrêt 6B_1/2015."
        )
        forms = citation_forms(
            "atf", {"citation": "ATF 144 IV 52", "document_text": head}
        )
        assert forms.phrases == ("144 IV 52", "6B_1265/2017", "6B_1271/2017")
        old = "Urteilskopf\n\n133 IV 1\n\n6S.317/2006 vom 21. Dezember 2006\nRegeste"
        forms = citation_forms(
            "atf", {"citation": "ATF 133 IV 1", "document_text": old}
        )
        assert forms.phrases == ("133 IV 1", "6S.317/2006")

    def test_a_judgment_the_header_only_mentions_still_cites_it(self) -> None:
        # The revised judgment is another judgment: its citers are listed.
        head = (
            "Urteilskopf\n\n145 III 1\n\n1. Extrait de l'arrêt dans la cause "
            "A. contre B. (demande de révision de l'arrêt 4A_123/2018 du 1er "
            "mai 2018)\n\n4F_1/2019 du 5 mars 2019\n\nRegeste"
        )
        forms = citation_forms(
            "atf", {"citation": "ATF 145 III 1", "document_text": head}
        )
        assert forms.phrases == ("145 III 1", "4F_1/2019")
        assert "4A_123/2018" not in forms.own_references

    def test_the_dockets_field_comes_first(self) -> None:
        forms = citation_forms(
            "atf",
            {**ATF_DOCUMENT, "dockets": ["6B_478/2016", "6B_479/2016"]},
        )
        assert forms.phrases == ("143 IV 339", "6B_478/2016", "6B_479/2016")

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
        distinguished = (
            "Le cas d'espèce se distingue ainsi de l'arrêt publié aux ATF "
            "143 IV 339, dans lequel la détention avait duré un jour."
        )
        client = _client(
            ATF_DOCUMENT,
            _page(
                # A versioned index behind its alias, whose collector name
                # is not a source key (the Geneva chambers').
                _hit(
                    "ju_tpi-20261201161006",
                    "JU_TPI_1",
                    _mark(passage, "143 IV 339"),
                    citation="TPI 2026 66",
                    decision_date="2026-09-23",
                    collector_name="tpi",
                ),
                _hit(
                    "vd_tc",
                    "VD_TC_1",
                    _mark(distinguished, "143 IV 339"),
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
        assert first["appeal"] is None
        [quoted] = first["passages"]
        assert quoted["text"] == passage
        start, end = quoted["highlights"][0]
        assert passage[start:end] == "143 IV 339"
        assert second["treatment"] == "distinguished"

        # One msearch: the page, then the negative-cue search; no appeal
        # lies from a leading decision.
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
        assert "document_text" in searches[3]["_source"]

    def test_signals_are_classified_in_the_full_text(self) -> None:
        # The citation is the reference of "la jurisprudence antérieure";
        # a highlighted fragment would start at it and lose those words.
        negative = (
            "Alors que la jurisprudence antérieure (ATF 143 IV 339 consid. "
            "2.1) considérait que l'indemnité était exclue, le Tribunal "
            "fédéral est revenu sur cette jurisprudence. En l'espèce, le "
            "recours est admis."
        )
        # The cue is about another decision.
        elsewhere = (
            "Voir l'ATF 143 IV 339. Plus loin, l'ATF 120 IV 1 est critiqué "
            "par la doctrine. Cette jurisprudence est critiquée."
        )
        citing = _hit(
            "bundesgericht",
            "BGER_1",
            _mark("Voir ATF 143 IV 339 consid. 2.1.", "143 IV 339"),
            citation="6B_1/2026",
        )
        client = _client(
            ATF_DOCUMENT,
            _page(citing),
            _page(
                _text_hit(
                    "bundesgericht", "BGER_1", negative, citation="6B_1/2026"
                ),
                _text_hit(
                    "bundesgericht", "BGER_2", elsewhere, citation="6B_2/2026"
                ),
            ),
        )

        result = cited_by("atf", "x", client=client)

        assert result is not None
        [signal] = result["signals"]
        assert signal["citation"] == "6B_1/2026"
        assert signal["treatment"] == "overruled"
        [passage] = signal["passages"]
        # The citation's sentence and the next one, with the citation.
        assert passage["text"].startswith("Alors que la jurisprudence")
        assert passage["text"].endswith("le recours est admis.")
        start, end = passage["highlights"][0]
        assert passage["text"][start:end] == "ATF 143 IV 339"
        # The page shows the decision with the signal's treatment.
        [decision] = result["results"]
        assert decision["treatment"] == "overruled"
        assert decision["passages"][0] == passage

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
        # The page, the signals, the appeals, the published version.
        assert len(searches) == 8
        # Only the ATF publishing this judgment is left out, not every ATF
        # of the same day.
        must_not = str(searches[1]["query"]["bool"]["must_not"])
        assert "'dockets': '6B_1160/2022'" in must_not
        assert "2023-05-01" in must_not

    def test_appeal_rulings_are_marked(self) -> None:
        ruling = _hit(
            "bundesgericht",
            "CH_BGer_007_7B-229-2024_2025-06-24",
            _mark("(ARMP.2023.167/sk)", "ARMP.2023.167"),
            citation="7B_229/2024",
            decision_date="2025-06-24",
        )
        client = _client(
            CANTONAL_DOCUMENT,
            _page(ruling),
            _page(),
            _page(
                _text_hit(
                    "bundesgericht",
                    "CH_BGer_007_7B-229-2024_2025-06-24",
                    APPEAL_RULING,
                    citation="7B_229/2024",
                    decision_date="2025-06-24",
                )
            ),
        )

        result = cited_by("ne_tc", "x", client=client)

        assert result is not None
        [decision] = result["results"]
        assert decision["appeal"] == {
            "outcome": "dismissed",
            "passage": "1. Le recours est rejeté dans la mesure où il est "
            "recevable.",
        }
        appeal_body = client.msearch.call_args.kwargs["searches"][5]
        assert appeal_body["query"]["bool"]["filter"][1] == {
            "range": {"decision_date": {"gte": "2024-01-22"}}
        }

    def test_citing_decisions_carry_their_outcome(self) -> None:
        # Trimmed from 7B_229/2024.
        ruling = (
            "Faits :\n\nA.\nLe ministère public a classé la procédure. "
            + "Le recourant demande une indemnité. " * 8
            + "\n\nConsidérant en droit :\n\n1.\nLe recours est recevable. "
            + "Le grief est infondé. " * 25
            + "\n\nPar ces motifs, le Tribunal fédéral prononce :\n\n1.\nLe "
            "recours est rejeté dans la mesure où il est recevable.\n\n2.\n"
            "Les frais judiciaires sont mis à la charge du recourant.\n\n"
            "Lausanne, le 24 juin 2025\n"
        )
        cited = _mark("Voir ATF 143 IV 339 consid. 2.1.", "143 IV 339")
        client = _client(
            ATF_DOCUMENT,
            _page(
                _hit(
                    "bundesgericht",
                    "BGER_1",
                    cited,
                    citation="7B_229/2024",
                    document_text=ruling,
                ),
                # No operative part: the court's own label.
                _hit(
                    "ge_cj_014",
                    "GE_1",
                    cited,
                    citation="ACPR/1/2025",
                    document_text="Vu l'ATF 143 IV 339.",
                    result="PARTIELMNT ADMIS",
                ),
                _hit("vd_tc", "VD_1", cited, citation="CAPE 1/2025"),
            ),
            _page(),
        )

        result = cited_by("atf", "x", client=client)

        assert result is not None
        assert [decision["outcome"] for decision in result["results"]] == [
            {
                "value": "dismissed",
                "basis": "operative",
                "passage": (
                    "Le recours est rejeté dans la mesure où il est recevable."
                ),
            },
            {"value": "partly_admitted", "basis": "court", "passage": ""},
            None,
        ]
        # The text is read for the badge, never sent with the page.
        for decision in result["results"]:
            assert "document_text" not in decision
            assert "result" not in decision
        main = client.msearch.call_args.kwargs["searches"][1]
        assert {"document_text", "result"} <= set(main["_source"])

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


class TestDecisionHistory:
    def test_appeal_ruling_and_count(self) -> None:
        client = _client(
            CANTONAL_DOCUMENT,
            _page(total=3),
            _page(
                _text_hit(
                    "bundesgericht",
                    "CH_BGer_007_7B-229-2024_2025-06-24",
                    APPEAL_RULING,
                    citation="7B_229/2024",
                    decision_date="2025-06-24",
                ),
                # Names the case number, but in the facts: not an appeal.
                _text_hit(
                    "bundesgericht",
                    "CH_BGer_007_7B-1-2025_2025-07-01",
                    APPEAL_RULING.replace("(ARMP.2023.167/sk)", "(X)")
                    + " Voir ARMP.2023.167.",
                    citation="7B_1/2025",
                ),
            ),
        )

        result = decision_history("ne_tc", "x", client=client)

        assert result is not None
        assert result["cited_by_total"] == 3
        [ruling] = result["subsequent_history"]
        assert ruling["citation"] == "7B_229/2024"
        assert ruling["source"] == "bundesgericht"
        assert ruling["outcome"] == "dismissed"
        assert ruling["passage"].startswith("1. Le recours est rejeté")
        searches = client.msearch.call_args.kwargs["searches"]
        assert len(searches) == 4
        assert searches[1]["size"] == 0
        assert searches[1]["track_total_hits"] is True

    def test_no_appeal_lies_from_a_leading_decision(self) -> None:
        client = _client(ATF_DOCUMENT, _page(total=12))
        result = decision_history("atf", "x", client=client)
        assert result is not None
        assert result["cited_by_total"] == 12
        assert result["subsequent_history"] == []
        assert len(client.msearch.call_args.kwargs["searches"]) == 2

    def test_failed_appeal_search_still_counts(self) -> None:
        error = {"error": {"type": "search_phase_execution_exception"}}
        client = _client(CANTONAL_DOCUMENT, _page(total=2), error)
        result = decision_history("ne_tc", "x", client=client)
        assert result is not None
        assert result["cited_by_total"] == 2
        assert result["subsequent_history"] == []
        with pytest.raises(CaseLawUnavailable):
            decision_history(
                "ne_tc", "x", client=_client(CANTONAL_DOCUMENT, error)
            )

    def test_unknown_is_none(self) -> None:
        assert decision_history(".security", "x", client=MagicMock()) is None
