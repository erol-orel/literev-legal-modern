"""One table of statute citations, checked against every use the engine
makes of them (``test_citation_cases.py``).

Parsing is lr_fedlex's (:mod:`lr_fedlex.references`); the engine adds a thin
layer for the forms lr_fedlex does not read. Each case gives a citation as a
planner or a memo writes it and the articles it designates, as
``(act, article, paragraph, letter, implied)`` with the act in the
catalogue's French abbreviation, a Geneva act's in the Geneva catalogue
(or as written when it is in neither). ``native`` marks the forms
lr_fedlex reads on its own.
"""

from __future__ import annotations

from dataclasses import dataclass

Article = tuple[str, str, str, str, bool]


@dataclass(frozen=True)
class CitationCase:
    text: str
    articles: tuple[Article, ...]
    native: bool = True


def _art(
    act: str,
    article: str,
    paragraph: str = "",
    letter: str = "",
    implied: bool = False,
) -> Article:
    return (act, article, paragraph, letter, implied)


CASES: tuple[CitationCase, ...] = (
    # French, German, Italian forms.
    CitationCase("art. 429 al. 1 let. c CPP", (_art("CPP", "429", "1", "c"),)),
    CitationCase(
        "Art. 429 Abs. 1 lit. c StPO", (_art("CPP", "429", "1", "c"),)
    ),
    CitationCase(
        "Art. 429 Abs. 1 Bst. c StPO", (_art("CPP", "429", "1", "c"),)
    ),
    CitationCase(
        "art. 429 cpv. 1 lett. c CPP", (_art("CPP", "429", "1", "c"),)
    ),
    CitationCase("art. 5 par. 5 CEDH", (_art("CEDH", "5", "5"),)),
    CitationCase("art. 5 § 5 CEDH", (_art("CEDH", "5", "5"),)),
    CitationCase("Art. 5 Ziff. 5 EMRK", (_art("CEDH", "5", "5"),)),
    CitationCase("art. 6 n. 1 CEDU", (_art("CEDH", "6", "1"),)),
    CitationCase("art. 41 ss CO", (_art("CO", "41"),)),
    CitationCase("Art. 41 ff. OR", (_art("CO", "41"),)),
    CitationCase("art. 260 bis CP", (_art("CP", "260bis"),)),
    CitationCase("art. 29 al. 2 Cst.", (_art("Cst.", "29", "2"),)),
    CitationCase("Art. 8 BV", (_art("Cst.", "8"),)),
    # Ranges: "429 bis 431" is a range, not article 429bis.
    CitationCase(
        "Art. 429 bis 431 StPO",
        (
            _art("CPP", "429"),
            _art("CPP", "430", implied=True),
            _art("CPP", "431"),
        ),
    ),
    CitationCase(
        "art. 429 à 431 CPP",
        (
            _art("CPP", "429"),
            _art("CPP", "430", implied=True),
            _art("CPP", "431"),
        ),
    ),
    CitationCase(
        "art. 429-431 CPP",
        (
            _art("CPP", "429"),
            _art("CPP", "430", implied=True),
            _art("CPP", "431"),
        ),
    ),
    # Lists.
    CitationCase(
        "art. 429 et 430 CPP", (_art("CPP", "429"), _art("CPP", "430"))
    ),
    CitationCase(
        "art. 8 CEDH et 13 Cst.", (_art("CEDH", "8"), _art("Cst.", "13"))
    ),
    CitationCase(
        "art. 41 al. 1 et 2 CO", (_art("CO", "41", "1"), _art("CO", "41", "2"))
    ),
    CitationCase(
        "Art. 336 Abs. 1-3 OR",
        (
            _art("CO", "336", "1"),
            _art("CO", "336", "2"),
            _art("CO", "336", "3"),
        ),
    ),
    CitationCase(
        "art. 429 al. 1 let. a, b et c CPP",
        (
            _art("CPP", "429", "1", "a"),
            _art("CPP", "429", "1", "b"),
            _art("CPP", "429", "1", "c"),
        ),
    ),
    CitationCase(
        "art. 431 al. 1, al. 2 et al. 3 CPP",
        (
            _art("CPP", "431", "1"),
            _art("CPP", "431", "2"),
            _art("CPP", "431", "3"),
        ),
    ),
    # Related provisions.
    CitationCase(
        "Art. 337c Abs. 1 i.V.m. Art. 337 OR",
        (_art("CO", "337c", "1"), _art("CO", "337")),
    ),
    CitationCase(
        "art. 271 en relation avec art. 271a CO",
        (_art("CO", "271"), _art("CO", "271a")),
    ),
    CitationCase(
        "art. 82 cpv. 1 in combinato disposto con art. 80 LEF",
        (_art("LP", "82", "1"), _art("LP", "80")),
    ),
    # The final title of the Civil Code.
    CitationCase("Art. 1 SchlT ZGB", (_art("CC", "1 Tit. fin."),)),
    CitationCase("art. 1 Tit. fin. CC", (_art("CC", "1 Tit. fin."),)),
    # Act before the article, no "art.".
    CitationCase("CPP 429 al. 1", (_art("CPP", "429", "1"),)),
    CitationCase("429 al. 1 CPP", (_art("CPP", "429", "1"),)),
    # Acts outside the catalogue stay as written: they are never another act.
    CitationCase("art. 6 LPP", (_art("LPP", "6"),)),
    CitationCase("art. 3 LCD", (_art("LCD", "3"),)),
    # A Geneva act, named by the Geneva catalogue's abbreviation.
    CitationCase("art. 36 Cst./GE", (_art("Cst-GE", "36"),)),
    CitationCase("art. 62 al. 1 LPA/GE", (_art("LPA", "62", "1"),)),
    # What the engine's layer adds.
    CitationCase("Article 5(5) ECHR", (_art("CEDH", "5", "5"),), native=False),
    CitationCase(
        "art. 429(1)(c) CPP", (_art("CPP", "429", "1", "c"),), native=False
    ),
    CitationCase(
        "Article 5 paragraph 5 ECHR", (_art("CEDH", "5", "5"),), native=False
    ),
    CitationCase(
        "Article 5 § 5 read with Article 5 § 1 ECHR",
        (_art("CEDH", "5", "5"), _art("CEDH", "5", "1")),
        native=False,
    ),
    CitationCase("art. 41 et seq. CO", (_art("CO", "41"),), native=False),
    CitationCase(
        "art. 5 par. 5 de la Convention européenne des droits de l'homme",
        (_art("CEDH", "5", "5"),),
        native=False,
    ),
    CitationCase(
        "art. 429 al. 1 let. c du Code de procédure pénale suisse",
        (_art("CPP", "429", "1", "c"),),
        native=False,
    ),
    CitationCase(
        "Article 5 of the European Convention on Human Rights",
        (_art("CEDH", "5"),),
        native=False,
    ),
    CitationCase(
        "art. 6 de la Convention de Lugano",
        (_art("Convention de Lugano", "6"),),
        native=False,
    ),
    CitationCase(
        "art. 12 de la loi sur la police",
        (_art("loi sur la police", "12"),),
        native=False,
    ),
)
