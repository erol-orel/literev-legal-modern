"""Unit tests for the links of a decision's text (``decision_links``).

The Elasticsearch client is a mock; the passages are trimmed from decisions
of the corpus.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from elasticsearch import ConnectionError as ESConnectionError

from literev.libs.research.decision_links import (
    citation_references,
    decision_links,
    resolve_citations,
)
from lr_fedlex import CATALOGUE, ActCatalogue, FedlexAct
from lr_fedlex import catalogue as catalogue_module
from lr_legal import extract_citations

# ATF 149 IV 289, consid. 2.1.2 (trimmed).
TEXT = (
    "L'indemnité allouée doit toutefois être équitable (ATF 143 IV 339 "
    "consid. 3.1; arrêt 6B_1374/2021 du 18 janvier 2023 consid. 3.1; cf. "
    "art. 49 CO et 4 CC). Selon la jurisprudence, un montant de 200 fr. par "
    "jour constitue une indemnité appropriée (ATF 146 IV 231 consid. "
    "2.3.2; 143 IV 339 consid. 3.1; arrêt 6B_909/2015). Art. 20 LPAC."
)


def _hit(index: str, record_key: str, **source: str) -> dict:
    return {
        "_index": index,
        "_id": record_key,
        "_source": {"record_key": record_key, **source},
    }


def _client(*hits: dict) -> MagicMock:
    client = MagicMock()
    client.search.return_value = {"hits": {"hits": list(hits)}}
    return client


ATF_143 = _hit(
    "atf-20261201155559",
    "CH_BGE_006_BGE-143-IV-339_2017",
    citation="ATF 143 IV 339",
    decision_type="BGE 143 IV 339",
    collector_name="atf",
)
BGER_1374 = _hit(
    "bundesgericht",
    "CH_BGer_006_6B-1374-2021_2023-01-18",
    citation="6B_1374/2021",
    decision_type="6B_1374/2021",
)


def test_citation_references() -> None:
    atf, docket = extract_citations("ATF 143 IV 339 et 6B_478/2016")
    assert citation_references(atf) == [
        "ATF 143 IV 339",
        "BGE 143 IV 339",
        "DTF 143 IV 339",
    ]
    assert citation_references(docket) == ["6B_478/2016"]


def test_links_resolved_decisions_and_federal_statutes() -> None:
    client = _client(ATF_143, BGER_1374)

    links = decision_links(
        TEXT, source="atf", record_key="CH_BGE_149", client=client
    )

    spans = [
        (TEXT[link["start"] : link["end"]], link["kind"]) for link in links
    ]
    assert spans == [
        ("ATF 143 IV 339", "decision"),
        ("6B_1374/2021", "decision"),
        ("art. 49 CO", "statute"),
        ("4 CC", "statute"),
        ("143 IV 339", "decision"),
    ]
    assert links[0] == {
        "start": links[0]["start"],
        "end": links[0]["end"],
        "kind": "decision",
        "source": "atf",
        "record_key": "CH_BGE_006_BGE-143-IV-339_2017",
    }
    assert links[2] == {
        "start": links[2]["start"],
        "end": links[2]["end"],
        "kind": "statute",
        "act": "CO",
        "sr": "220",
        "article": "49",
    }
    # One search resolves every cited decision, by exact references.
    client.search.assert_called_once()
    body = client.search.call_args.kwargs["body"]
    wanted = body["query"]["bool"]["should"][0]["terms"]["citation.keyword"]
    assert "BGE 146 IV 231" in wanted
    assert "6B_909/2015" in wanted


def test_a_leading_decision_opens_the_atf_index() -> None:
    # Only a document of the ATF indexes resolves "ATF 143 IV 339", only a
    # Federal Court document a docket.
    hit = _hit(
        "atf", "CH_BGE_143", citation="ATF 143 IV 339", decision_type="x"
    )
    twin = _hit("bundesgericht", "CH_BGer_478", citation="ATF 143 IV 339")
    resolved = resolve_citations(
        _client(twin, hit), extract_citations("ATF 143 IV 339")
    )
    assert resolved == {"ATF_143_IV_339": ("atf", "CH_BGE_143")}


def test_never_links_the_decision_to_itself() -> None:
    links = decision_links(
        "ATF 143 IV 339",
        source="atf",
        record_key="CH_BGE_006_BGE-143-IV-339_2017",
        client=_client(ATF_143),
    )
    assert links == []


def test_a_failed_search_keeps_the_statute_links() -> None:
    client = MagicMock()
    client.search.side_effect = ESConnectionError("down")

    links = decision_links(TEXT, source="atf", record_key="x", client=client)

    assert {link["kind"] for link in links} == {"statute"}


def test_no_search_without_cited_decisions() -> None:
    client = MagicMock()
    assert decision_links(
        "Vu l'art. 429 CPP.", source="atf", record_key="x", client=client
    ) == [
        {
            "start": 5,
            "end": 17,
            "kind": "statute",
            "act": "CPP",
            "sr": "312.0",
            "article": "429",
        }
    ]
    assert (
        decision_links("", source="atf", record_key="x", client=client) == []
    )
    client.search.assert_not_called()


def test_a_generated_act_a_geneva_act_abbreviates_links_in_federal_decisions_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # ``LCI`` is the Geneva building act (rsGE L 5 05), whatever generated
    # federal act bears the abbreviation; ``LPers``, which no Geneva act
    # bears, is the federal staff act in a Geneva decision too.
    lci = FedlexAct(
        sr="999.1",
        eli="eli/cc/2001/999",
        abbreviations=(("fr", "LCI"),),
        titles=(("fr", "Loi fédérale fictive"),),
        kind="act",
    )
    lpers = FedlexAct(
        sr="172.220.1",
        eli="eli/cc/2001/123",
        abbreviations=(("fr", "LPers"), ("de", "BPG")),
        titles=(("fr", "Loi sur le personnel de la Confédération"),),
        kind="act",
    )
    monkeypatch.setattr(catalogue_module, "_path", "")
    monkeypatch.setattr(
        catalogue_module,
        "_current",
        catalogue_module.CatalogueSource(
            ActCatalogue(CATALOGUE, [lci, lpers])
        ),
    )
    text = "Vu l'art. 12 LCI, l'art. 3 LPers et l'art. 429 CPP."

    def linked(source: str, text: str = text) -> list[str | None]:
        links = decision_links(
            text, source=source, record_key="x", client=MagicMock()
        )
        return [link["sr"] for link in links if not link.get("canton")]

    assert linked("bundesgericht") == ["172.220.1", "312.0"]
    assert linked("chambre_administrative") == ["172.220.1", "312.0"]
    geneva = decision_links(
        text,
        source="chambre_administrative",
        record_key="x",
        client=MagicMock(),
    )
    assert [link["canton"] for link in geneva if link.get("canton")] == ["GE"]


# As the Geneva administrative chamber writes it.
GENEVA_TEXT = (
    "Interjeté en temps utile devant la juridiction compétente, le recours "
    "est recevable (art. 62 al. 1 let. a LPA). Selon l'art. 4 LREC, l'État "
    "répond du dommage. Art. 429 CPP."
)


def _statute_links(text: str, source: str) -> list[tuple[str, str, str, str]]:
    return [
        (
            text[link["start"] : link["end"]],
            link["sr"],
            link["article"],
            link.get("canton", ""),
        )
        for link in decision_links(
            text, source=source, record_key="X", client=_client()
        )
        if link["kind"] == "statute"
    ]


def test_a_geneva_decision_links_the_geneva_acts() -> None:
    assert _statute_links(GENEVA_TEXT, "chambre_administrative") == [
        ("art. 62 al. 1 let. a LPA", "E 5 10", "62", "GE"),
        ("art. 4 LREC", "A 2 40", "4", "GE"),
        ("Art. 429 CPP", "312.0", "429", ""),
    ]


def test_elsewhere_only_a_named_geneva_act_links() -> None:
    text = GENEVA_TEXT + " Voir aussi l'art. 9 LaCP/GE."
    # A Vaud decision: the bare abbreviations are not Geneva's.
    assert _statute_links(text, "vd_tc") == [
        ("Art. 429 CPP", "312.0", "429", ""),
        ("art. 9 LaCP/GE", "E 4 10", "9", "GE"),
    ]
    # The Federal Supreme Court too.
    assert _statute_links(text, "bundesgericht")[-1] == (
        "art. 9 LaCP/GE",
        "E 4 10",
        "9",
        "GE",
    )
