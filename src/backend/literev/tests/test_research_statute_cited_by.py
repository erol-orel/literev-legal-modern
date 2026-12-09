"""Unit tests for « Décisions qui appliquent cet article ».

``libs.research.statute_cited_by``. The statute store and the Elasticsearch
client are fakes; the passages are trimmed from decisions of the corpus.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from django.core.cache import cache
from elasticsearch import ConnectionError as ESConnectionError

from literev.libs.research import statute_cited_by as module
from literev.libs.research.case_law import CaseLawUnavailable
from literev.libs.research.statute_cited_by import (
    PAGE_SIZE,
    article_forms,
    statute_cited_by,
)
from lr_contracts import StatuteArticle, StatuteParagraph
from lr_search import HIGHLIGHT_POST, HIGHLIGHT_PRE

ART_429 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    article="429",
    heading="Prétentions",
    text="1 Si le prévenu est acquitté ...",
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
    paragraphs=(
        StatuteParagraph(
            number="1",
            text="Si le prévenu est acquitté, il a droit à:",
            letters=(("a", "une indemnité"), ("c", "une réparation")),
        ),
        StatuteParagraph(number="2", text="L'autorité pénale examine."),
    ),
)
# Trimmed from 7B_229/2024.
RULING = (
    "Faits :\n\nA.\nLe ministère public a classé la procédure. "
    + "Le recourant demande une indemnité. " * 8
    + "\n\nConsidérant en droit :\n\n1.\nLe recours est recevable. "
    + "Le grief est infondé. " * 25
    + "\n\nPar ces motifs, le Tribunal fédéral prononce :\n\n1.\nLe "
    "recours est rejeté.\n\n2.\nLes frais judiciaires sont mis à la "
    "charge du recourant.\n\nLausanne, le 24 juin 2025\n"
)


def _mark(text: str, *phrases: str) -> str:
    for phrase in phrases:
        text = text.replace(phrase, f"{HIGHLIGHT_PRE}{phrase}{HIGHLIGHT_POST}")
    return text


def _hit(index: str, record_key: str, *fragments: str, **source) -> dict:
    return {
        "_index": index,
        "_id": record_key,
        "_source": {"record_key": record_key, **source},
        "highlight": {"document_text": list(fragments)},
    }


def _page(*hits: dict, total: int | None = None) -> dict:
    count = len(hits) if total is None else total
    return {"hits": {"total": {"value": count}, "hits": list(hits)}}


@pytest.fixture(autouse=True)
def _clear_cache() -> Any:
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def store() -> Any:
    """The statute store, answering art. 429 CPP only."""
    fake = MagicMock()
    fake.get.side_effect = lambda act, article, lang: (
        ART_429
        if (act, article) in {("CPP", "429"), ("StPO", "429")}
        else None
    )
    with patch.object(module, "get_statute_store", return_value=fake):
        yield fake


def _client(*responses: dict) -> MagicMock:
    client = MagicMock()
    client.msearch.return_value = {"responses": list(responses)}
    return client


class TestArticleForms:
    def test_from_the_articles_paragraphs(self) -> None:
        forms = article_forms(ART_429)
        assert forms is not None
        assert forms.acts == ("CPP", "StPO")
        assert forms.paragraphs == ("1", "2")
        assert forms.letters == ("a", "c")

    def test_an_act_outside_the_catalogue_has_none(self) -> None:
        assert article_forms(replace(ART_429, sr="999.999")) is None


@pytest.mark.usefixtures("store")
class TestStatuteCitedBy:
    def test_page_of_decisions_with_confirmed_passages(self) -> None:
        cited = (
            "Le grief est dès lors fondé, de sorte qu'une indemnité au sens "
            "de l'art. 429 al. 1 let. c CPP d'un montant de 200 fr. lui est "
            "allouée."
        )
        german = (
            "Die Entschädigung richtet sich nach Art. 429 Abs. 1 lit. a StPO."
        )
        # The highlighter's sentence break after « art. ».
        cut = ". 429 al. 1 let. a CPP pour les dépenses occasionnées."
        cantonal = "Selon l'art. 429 CPP/GE, l'indemnité est due."
        client = _client(
            _page(
                _hit(
                    "bundesgericht",
                    "BGER_1",
                    _mark(cited, "art", "429", "al", "1", "let", "c", "CPP"),
                    citation="7B_229/2024",
                    decision_date="2025-06-24",
                    document_text=RULING,
                ),
                _hit(
                    "ag_og-20261205195741078174",
                    "AG_1",
                    _mark(german, "Art", "429", "StPO"),
                    citation="SST.2026.175",
                    decision_date="2026-11-10",
                    collector_name="ag_og",
                ),
                _hit("vd_tc", "VD_1", _mark(cut, "429", "CPP")),
                # Its only passage cites the Geneva code: not shown.
                _hit("ge_cj_014", "GE_1", _mark(cantonal, "429", "CPP")),
                total=254,
            )
        )

        result = statute_cited_by("CPP", "429", lang="fr", client=client)

        assert result is not None
        assert {
            key: value for key, value in result.items() if key != "results"
        } == {
            "sr": "312.0",
            "act": "CPP",
            "article": "429",
            "lang": "fr",
            "citation": "art. 429 CPP",
            "phrases": ["art. 429 CPP", "art. 429 StPO"],
            "since": "2011-01-01",
            "page": 1,
            "page_size": PAGE_SIZE,
            "total": 254,
            "timed_out": False,
            # The Geneva decision's only passage cites the Geneva code.
            "unconfirmed": 1,
            "has_more": True,
        }
        first, second, third = result["results"]
        assert first["source"] == "bundesgericht"
        assert first["citation"] == "7B_229/2024"
        assert first["outcome"] == {
            "value": "dismissed",
            "basis": "operative",
            "passage": "Le recours est rejeté.",
        }
        [passage] = first["passages"]
        assert passage["text"] == cited
        [[start, end]] = passage["highlights"]
        assert cited[start:end] == "art. 429 al. 1 let. c CPP"
        assert second["source"] == "ag_og"
        assert second["outcome"] is None
        text = second["passages"][0]["text"]
        [[start, end]] = second["passages"][0]["highlights"]
        assert text[start:end] == "Art. 429 Abs. 1 lit. a StPO"
        # The cut citation reads again from « art ».
        assert third["passages"][0]["text"].startswith("art. 429 al. 1 let. a")
        for decision in result["results"]:
            assert "document_text" not in decision

    def test_one_search_over_every_case_law_index(self) -> None:
        client = _client(_page())
        statute_cited_by("StPO", "429", lang="de", page=3, client=client)

        header, body = client.msearch.call_args.kwargs["searches"]
        assert "bundesgericht" in header["index"].split(",")
        assert "vd_tc" in header["index"].split(",")
        assert body["from"] == 40
        assert body["size"] == PAGE_SIZE
        assert {"document_text", "result"} <= set(body["_source"])
        filters = body["query"]["bool"]["filter"]
        assert "intervals" in filters[0]
        assert {"range": {"decision_date": {"gte": "2011-01-01"}}} in filters
        # The CPP is a curated act: no designation needed.
        assert len(filters) == 2
        assert body["sort"][0]["decision_date"]["order"] == "desc"

    def test_count_only(self) -> None:
        client = _client({"hits": {"total": {"value": 12878}, "hits": []}})
        result = statute_cited_by("CPP", "429", count_only=True, client=client)
        assert result is not None
        assert result["total"] == 12878
        assert result["results"] == []
        [_, body] = client.msearch.call_args.kwargs["searches"]
        assert body["size"] == 0
        assert body["timeout"] == f"{module.SEARCH_TIMEOUT_S}s"
        assert "highlight" not in body

    def test_a_count_is_cached(self, store: Any) -> None:
        client = _client({"hits": {"total": {"value": 7}, "hits": []}})
        first = statute_cited_by("CPP", "429", count_only=True, client=client)
        again = statute_cited_by("CPP", "429", count_only=True, client=client)
        assert first == again
        assert first is not None and first["total"] == 7
        client.msearch.assert_called_once()
        store.get.assert_called_once()
        # A page is cached apart from the count, each page on its own.
        page = _client(_page())
        first_page = statute_cited_by("CPP", "429", client=page)
        assert statute_cited_by("CPP", "429", client=page) == first_page
        assert page.msearch.call_count == 1
        assert store.get.call_count == 2
        statute_cited_by("CPP", "429", page=2, client=page)
        assert page.msearch.call_count == 2
        # Another language is another entry.
        statute_cited_by("CPP", "429", lang="de", client=page)
        assert page.msearch.call_count == 3

    def test_a_count_cut_short_is_flagged_and_not_cached(
        self, store: Any
    ) -> None:
        cut = {"timed_out": True, "hits": {"total": {"value": 3}, "hits": []}}
        client = _client(cut)
        first = statute_cited_by("CPP", "429", count_only=True, client=client)
        assert first is not None
        assert (first["timed_out"], first["total"]) == (True, 3)
        # Asked again, the search runs again, and its full count is kept.
        client.msearch.return_value = {
            "responses": [{"hits": {"total": {"value": 41}, "hits": []}}]
        }
        again = statute_cited_by("CPP", "429", count_only=True, client=client)
        cached = statute_cited_by("CPP", "429", count_only=True, client=client)
        assert again == cached
        assert again is not None
        assert (again["timed_out"], again["total"]) == (False, 41)
        assert client.msearch.call_count == 2

    def test_a_page_cut_short_is_flagged(self) -> None:
        page = _page(total=2)
        page["timed_out"] = True
        result = statute_cited_by("CPP", "429", client=_client(page))
        assert result is not None
        assert result["timed_out"] is True
        # Asked again, it is searched again.
        client = _client(_page(total=2))
        again = statute_cited_by("CPP", "429", client=client)
        assert again is not None and again["timed_out"] is False
        client.msearch.assert_called_once()

    def test_the_shared_client_does_not_retry(self) -> None:
        shared = MagicMock()
        shared.options.return_value.msearch.return_value = {
            "responses": [_page()]
        }
        with patch.object(module, "elasticsearch_client", return_value=shared):
            statute_cited_by("CPP", "429", count_only=True)
        options = shared.options.call_args.kwargs
        assert options["max_retries"] == 0
        assert options["retry_on_timeout"] is False
        assert options["request_timeout"] <= 20
        shared.options.return_value.msearch.assert_called_once()

    def test_a_swiss_act_is_not_searched_in_the_ecthr(self) -> None:
        client = _client(_page())
        statute_cited_by("CPP", "429", client=client)
        [_, body] = client.msearch.call_args.kwargs["searches"]
        assert body["query"]["bool"]["must_not"] == [
            {"terms": {"_index": ["echr"]}}
        ]

    def test_unknown_article_is_none(self) -> None:
        client = _client()
        assert statute_cited_by("CPP", "9999", client=client) is None
        client.msearch.assert_not_called()

    def test_an_act_without_forms_has_no_search(self, store: Any) -> None:
        store.get.side_effect = None
        store.get.return_value = replace(ART_429, sr="999.999")
        client = _client()
        result = statute_cited_by("X", "1", client=client)
        assert result is not None
        assert (result["total"], result["results"], result["phrases"]) == (
            0,
            [],
            [],
        )
        client.msearch.assert_not_called()

    def test_outage_and_failed_search_raise(self) -> None:
        client = _client()
        client.msearch.side_effect = ESConnectionError("down")
        with pytest.raises(CaseLawUnavailable):
            statute_cited_by("CPP", "429", client=client)
        error = {"error": {"type": "search_phase_execution_exception"}}
        with pytest.raises(CaseLawUnavailable):
            statute_cited_by("CPP", "429", client=_client(error))
