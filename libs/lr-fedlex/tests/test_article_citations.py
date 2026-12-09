"""How decisions cite one article: the search forms and their confirmation.

The passages are trimmed from decisions of the corpus.
"""

from __future__ import annotations

import itertools

import pytest

import lr_fedlex.catalogue as catalogue_module

from lr_fedlex import (
    CANTONAL_SUFFIXES,
    CATALOGUE,
    ActCatalogue,
    FedlexAct,
    article_citation_forms,
    article_references,
    find_act,
)
from lr_fedlex.article_citations import RENUMBERED

# The paragraphs of art. 429 CPP and their letters.
ART_429 = [("1", ["a", "b", "c"]), ("2", []), ("3", [])]

LPERS = FedlexAct(
    sr="172.220.1",
    eli="eli/cc/2001/123",
    abbreviations=(("fr", "LPers"), ("de", "BPG"), ("it", "LPers")),
    titles=(
        ("fr", "Loi sur le personnel de la Confédération"),
        ("de", "Bundespersonalgesetz"),
    ),
    kind="act",
)
# A generated act named like a withheld (cantonal) abbreviation.
WITHHELD = FedlexAct(
    sr="999.9",
    eli="eli/cc/2001/999",
    abbreviations=(("fr", "LPA"), ("de", "XYG")),
    titles=(("fr", "Loi fictive"),),
    kind="act",
)


def _use(monkeypatch: pytest.MonkeyPatch, catalogue: ActCatalogue) -> None:
    """Make ``catalogue`` the default catalogue for one test."""
    monkeypatch.setattr(catalogue_module, "_path", "")
    monkeypatch.setattr(
        catalogue_module,
        "_current",
        catalogue_module.CatalogueSource(catalogue),
    )


def _act(name: str) -> FedlexAct:
    act = find_act(name)
    assert act is not None
    return act


class TestArticleCitationForms:
    def test_criminal_procedure_code(self) -> None:
        forms = article_citation_forms(_act("CPP"), "429", ART_429)

        assert forms is not None
        assert forms.sr == "312.0"
        assert forms.article == "429"
        assert forms.articles[0] == "art. 429"
        assert forms.acts == ("CPP", "StPO")
        assert forms.examples == ("art. 429 CPP", "art. 429 StPO")
        assert forms.paragraphs == ("1", "2", "3")
        assert forms.letters == ("a", "b", "c")
        assert {"al.", "Abs.", "cpv."} <= set(forms.paragraph_markers)
        assert {"let.", "lit.", "Bst.", "lett."} == set(forms.letter_markers)
        assert {"ss", "ff.", "segg."} <= set(forms.following)
        assert not forms.bare_paragraphs
        # Curated acts count in any decision; the CPP replaced the
        # cantonal codes in 2011.
        assert forms.designations == ()
        assert forms.since == "2011-01-01"

    def test_every_abbreviation_and_alias(self) -> None:
        forms = article_citation_forms(_act("101"), "29", [("1", [])])
        assert forms is not None
        assert forms.acts == ("Cst.", "BV", "Cost.", "Cst. féd.", "Cost. fed.")
        assert forms.since == "2000-01-01"

    def test_an_article_without_paragraphs_has_no_paragraph_form(
        self,
    ) -> None:
        forms = article_citation_forms(_act("CO"), "41")
        assert forms is not None
        assert forms.paragraphs == ()
        assert forms.paragraph_markers == ()
        assert forms.letter_markers == ()

    def test_treaty_paragraphs(self) -> None:
        forms = article_citation_forms(
            _act("CEDH"), "6", [("1", []), ("2", [])]
        )
        assert forms is not None
        # "art. 6 par. 1 CEDH", "Art. 6 Ziff. 1 EMRK", "art. 6 § 1 CEDH".
        assert {"par.", "Ziff.", "n."} <= set(forms.paragraph_markers)
        assert "al." not in forms.paragraph_markers
        assert forms.bare_paragraphs

    @pytest.mark.parametrize(
        ("article", "expected"),
        [
            ("269bis", {"art. 269bis", "art. 269 bis"}),
            ("1", {"art. 1", "art. 1er"}),
            ("5a", {"art. 5a"}),
        ],
    )
    def test_article_designations(
        self, article: str, expected: set[str]
    ) -> None:
        forms = article_citation_forms(_act("CP"), article)
        assert forms is not None
        assert expected <= set(forms.articles)
        assert "Artikel " + article in forms.articles

    def test_final_title_of_the_civil_code(self) -> None:
        forms = article_citation_forms(_act("CC"), "1 Tit. fin.")
        assert forms is not None
        assert forms.article == "1 Tit. fin."
        assert forms.articles[0] == "art. 1"
        assert {"Tit. fin. CC", "SchlT ZGB"} <= set(forms.acts)

    def test_no_article_no_forms(self) -> None:
        assert article_citation_forms(_act("CPP"), "abc") is None

    def test_generated_act_needs_a_designation_in_cantonal_decisions(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _use(monkeypatch, ActCatalogue(CATALOGUE, [LPERS]))
        forms = article_citation_forms(LPERS, "34")
        assert forms is not None
        assert forms.acts == ("LPers", "BPG")
        assert forms.designations == (
            "RS 172.220.1",
            "SR 172.220.1",
            "Loi sur le personnel de la Confédération",
            "Bundespersonalgesetz",
        )
        assert forms.since == ""

    def test_withheld_abbreviation_is_never_searched(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _use(monkeypatch, ActCatalogue(CATALOGUE, [WITHHELD]))
        forms = article_citation_forms(WITHHELD, "61")
        assert forms is not None
        assert forms.acts == ("XYG",)
        only_withheld = FedlexAct(
            sr="999.8",
            eli="eli/cc/2001/998",
            abbreviations=(("fr", "LPA"),),
            titles=(("fr", "Loi fictive"),),
            kind="act",
        )
        _use(monkeypatch, ActCatalogue(CATALOGUE, [only_withheld]))
        assert article_citation_forms(only_withheld, "61") is None

    def test_cantonal_suffixes_are_lower_case_words(self) -> None:
        # « art. 36 Cst-GE » fills the Geneva decisions.
        for code in ("vd", "ge", "ju", "ti", "ag", "ar", "zh"):
            assert code in CANTONAL_SUFFIXES
        assert "genevoise" in CANTONAL_SUFFIXES
        # Common words are left to the parser: "l'art. 429 CPP ne
        # s'applique pas", "lu en relation avec", "StPO). Fr. 400",
        # "StPO Ur-teil".
        for word in ("ne", "so", "ai", "lu", "fr", "be", "ur"):
            assert word not in CANTONAL_SUFFIXES
        assert all(word == word.lower() for word in CANTONAL_SUFFIXES)

    @pytest.mark.parametrize(
        ("act", "article", "since"),
        [
            # The general part of the Criminal Code, revised in 2007: art.
            # 41 was the suspended sentence.
            ("CP", "41", "2007-01-01"),
            ("CP", "110", "2007-01-01"),
            ("CP", "333", "2007-01-01"),
            ("CP", "111", ""),
            ("CP", "393", ""),
            # The adult protection law (2013) replaced guardianship.
            ("CC", "360", "2013-01-01"),
            ("CC", "426", "2013-01-01"),
            ("CC", "456", "2013-01-01"),
            ("CC", "457", ""),
            ("CC", "8", ""),
            ("CC", "1 Tit. fin.", ""),
            # Divorce took the numbers of the celebration of marriage
            # (2000); the matrimonial property was revised in 1988.
            ("CC", "110", ""),
            ("CC", "111", "2000-01-01"),
            ("CC", "134", "2000-01-01"),
            ("CC", "158", ""),
            ("CC", "159", "1988-01-01"),
            ("CC", "251", "1988-01-01"),
            # The property (1995) and sexual (1992) offences.
            ("CP", "137", "1995-01-01"),
            ("CP", "172ter", "1995-01-01"),
            ("CP", "187", "1992-10-01"),
            ("CP", "200", "1992-10-01"),
            ("CP", "201", ""),
            # The audit and the limited liability company (2008), the
            # commercial register (2021), the accounting law (2013).
            ("CO", "726", ""),
            ("CO", "727", "2008-01-01"),
            ("CO", "731a", "2008-01-01"),
            ("CO", "731b", "2008-01-01"),
            ("CO", "772", "2008-01-01"),
            ("CO", "827", "2008-01-01"),
            ("CO", "927", "2021-01-01"),
            ("CO", "943", "2021-01-01"),
            ("CO", "957", "2013-01-01"),
            ("CO", "964", "2013-01-01"),
            ("CO", "97", ""),
            # The act replaced the act its abbreviation named.
            ("CPP", "429", "2011-01-01"),
        ],
    )
    def test_since_when_the_article_means_this_one(
        self, act: str, article: str, since: str
    ) -> None:
        forms = article_citation_forms(_act(act), article)
        assert forms is not None
        assert forms.since == since

    def test_renumbered_ranges_are_dates(self) -> None:
        for _, first, last, date in RENUMBERED:
            assert first <= last
            assert len(date) == 10 and date[4] == date[7] == "-"
        # The ranges of one act do not overlap.
        for sr in {sr for sr, *_ in RENUMBERED}:
            ranges = sorted(
                (first, last)
                for act, first, last, _ in RENUMBERED
                if act == sr
            )
            for (_, last), (first, _) in itertools.pairwise(ranges):
                assert last < first, sr

    def test_treaties_are_told_apart(self) -> None:
        cedh = article_citation_forms(_act("CEDH"), "6")
        cpp = article_citation_forms(_act("CPP"), "429")
        assert cedh is not None and cedh.treaty
        assert cpp is not None and not cpp.treaty


class TestArticleReferences:
    @pytest.mark.parametrize(
        "passage",
        [
            "une indemnité au sens de l'art. 429 al. 1 let. c CPP d'un "
            "montant de 200 fr.",
            "Gemäss Art. 429 Abs. 1 lit. a StPO hat die beschuldigte Person "
            "Anspruch auf Entschädigung.",
            "ex art. 429 cpv. 1 lett. c CPP",
            "Vgl. Art. 429 ff. StPO.",
            "Les art. 426 et 429 CPP règlent les frais.",
            "Artikel 429-434 StPO",
        ],
    )
    def test_the_article_is_cited(self, passage: str) -> None:
        [reference] = article_references(passage, "312.0", "429")
        # The span is the citation; a later item of a list starts at its
        # number ("429 CPP" in "art. 426 et 429 CPP").
        cited = passage[reference.start : reference.end]
        assert "429" in cited
        assert cited.endswith(("CPP", "StPO", "ff."))
        assert reference.sr == "312.0"

    @pytest.mark.parametrize(
        "passage",
        [
            # Another article, which begins like it.
            "Selon l'art. 42 CPP, les autorités pénales",
            "Selon l'art. 42 al. 9 CPP",
            "art. 4290 CPP",
            # Another act.
            "art. 429 CP",
            # A canton's constitution.
            "art. 36 Cst./GE",
            "art. 36 Cst-GE",
            "art. 36 Cst. genevoise",
        ],
    )
    def test_other_citations_are_not(self, passage: str) -> None:
        article = "36" if "Cst" in passage else "429"
        sr = "101" if "Cst" in passage else "312.0"
        assert article_references(passage, sr, article) == []

    @pytest.mark.parametrize(
        "passage",
        [
            # « or » is English, « Or, » opens a French sentence: not the
            # Code of Obligations (OR), which is written in capitals.
            "The applicant relied on Article 6 or Article 13 of the "
            "Convention.",
            "a violation of Article 6 or 14 of the Convention",
            "selon l'art. 6. Or, le recourant",
        ],
    )
    def test_a_word_is_no_two_letter_act(self, passage: str) -> None:
        assert article_references(passage, "220", "6") == []

    @pytest.mark.parametrize("passage", ["Art. 6 OR", "art. 6 al. 1 CO"])
    def test_two_letter_acts_in_capitals(self, passage: str) -> None:
        [reference] = article_references(passage, "220", "6")
        assert passage[reference.start : reference.end] == passage

    def test_the_federal_constitution_beside_a_cantonal_one(self) -> None:
        passage = "Il invoque les art. 36 Cst./GE et 36 Cst."
        [reference] = article_references(passage, "101", "36")
        assert passage[reference.start : reference.end] == "36 Cst."

    def test_withheld_abbreviation_is_not_the_federal_act(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _use(monkeypatch, ActCatalogue(CATALOGUE, [WITHHELD]))
        assert article_references("art. 61 al. 1 LPA", "999.9", "61") == []
        assert article_references("Art. 61 XYG", "999.9", "61") != []

    def test_no_text(self) -> None:
        assert article_references(None, "312.0", "429") == []
        assert article_references("art. 429 CPP", "312.0", "x") == []
