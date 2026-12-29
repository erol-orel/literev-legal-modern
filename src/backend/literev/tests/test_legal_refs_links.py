"""Tests for legal-norm URL enrichment in the document + RAG payloads.

These exercise the pure enrichment helpers (no database, no OpenAI): the
document ``standards`` splitter and the RAG ``law_articles`` URL resolver.
"""

from __future__ import annotations

from literev.libs.document_content import _build_standards_refs
from literev.libs.rag_workspace import _enrich_law_articles

FEDLEX_CO = "https://www.fedlex.admin.ch/eli/cc/27/317_321_377/fr"


def test_build_standards_refs_links_federal_cantonal_and_plain() -> None:
    refs = _build_standards_refs("Cst.29.al2;LPAC.20;CO.336c.al1.letb;XYZ.1")

    assert [r["token"] for r in refs] == [
        "Cst.29.al2",
        "LPAC.20",
        "CO.336c.al1.letb",
        "XYZ.1",
    ]
    by_token = {r["token"]: r for r in refs}
    # Federal codes resolve to Fedlex deep links.
    assert by_token["Cst.29.al2"]["url"] == (
        "https://www.fedlex.admin.ch/eli/cc/1999/404/fr#art_29"
    )
    assert by_token["CO.336c.al1.letb"]["url"] == f"{FEDLEX_CO}#art_336_c"
    assert by_token["CO.336c.al1.letb"]["label"] == "CO art. 336c al. 1 let. b"
    # Geneva cantonal code resolves to its rsGE act page.
    assert by_token["LPAC.20"]["url"] == (
        "https://silgeneve.ch/legis/data/rsg_b5_05.htm"
    )
    # Any act of the catalogues, not only the codes lr_legal maps.
    more = {
        r["token"]: r["url"]
        for r in _build_standards_refs("LTr.9;LTPH.1;LP.82")
    }
    assert more["LTr.9"] == (
        "https://www.fedlex.admin.ch/eli/cc/1966/57_57_57/fr#art_9"
    )
    assert more["LTPH.1"] == "https://silgeneve.ch/legis/data/rsg_e3_10.htm"
    assert more["LP.82"].endswith("#art_82")
    # A truly unmapped code stays as plain text.
    assert by_token["XYZ.1"]["url"] is None
    assert by_token["XYZ.1"]["label"] == "XYZ art. 1"


def test_build_standards_refs_empty() -> None:
    assert _build_standards_refs("") == []
    assert _build_standards_refs("   ;  ;") == []


def test_build_standards_refs_keeps_written_citations() -> None:
    # ECHR documents store written citations, not compact tokens: they must
    # not be split on dots into "art".
    refs = _build_standards_refs(
        "art. 3 CEDH; art. 5 § 1 let. e CEDH; Art. 1 of Protocol No. 1 "
        "to the ECHR; art. 336c al. 1 let. b CO"
    )
    assert [r["label"] for r in refs] == [
        "art. 3 CEDH",
        "art. 5 § 1 let. e CEDH",
        "Art. 1 of Protocol No. 1 to the ECHR",
        "art. 336c al. 1 let. b CO",
    ]
    # The Convention is in the federal collection (RS 0.101).
    cedh = "https://www.fedlex.admin.ch/eli/cc/1974/2151_2151_2151/fr"
    assert [r["url"] for r in refs] == [
        f"{cedh}#art_3",
        None,  # « § 1 » is not read: the label stays plain text
        None,
        f"{FEDLEX_CO}#art_336_c",
    ]


def test_enrich_law_articles_adds_url_for_federal_citation() -> None:
    rows = [
        {
            "article": "art. 336c CO",
            "content": "résiliation en temps inopportun",
        },
        {"article": "art. 20 LPAC", "content": "droit cantonal genevois"},
        {"article": "art. 5 XYZ", "content": "unmapped code"},
        {"content": "row without an article key"},
    ]
    enriched = _enrich_law_articles(rows, 1)

    assert enriched[0]["article_url"] == f"{FEDLEX_CO}#art_336_c"
    # Geneva cantonal citation resolves to its rsGE act page.
    assert enriched[1]["article_url"] == (
        "https://silgeneve.ch/legis/data/rsg_b5_05.htm"
    )
    # A truly unmapped code is left unlinked.
    assert "article_url" not in enriched[2]
    # Rows without an article are passed through untouched.
    assert "article_url" not in enriched[3]


def test_enrich_law_articles_non_list_is_empty() -> None:
    assert _enrich_law_articles(None, 1) == []
    assert _enrich_law_articles("not a list", 1) == []
