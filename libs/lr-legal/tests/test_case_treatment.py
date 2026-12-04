from __future__ import annotations

import pytest

from lr_legal import (
    Treatment,
    build_citation_edges,
    classify_treatment,
    extract_citations_with_context,
    is_negative_treatment,
    treatment_cues,
)


class TestClassifyTreatment:
    def test_overruled_fr(self) -> None:
        passage = (
            "Il y a lieu d'opérer un revirement de jurisprudence : "
            "l'ATF 130 III 28 ne saurait être maintenue."
        )
        assert classify_treatment(passage) == Treatment.OVERRULED

    def test_overruled_de(self) -> None:
        assert (
            classify_treatment(
                "In einer Praxisänderung wird BGE 130 III 28 aufgegeben."
            )
            == Treatment.OVERRULED
        )

    def test_criticized(self) -> None:
        assert (
            classify_treatment(
                "Cette solution est contestable et critiquable."
            )
            == Treatment.CRITICIZED
        )

    def test_distinguished(self) -> None:
        assert (
            classify_treatment(
                "Contrairement à l'ATF 145 III 72, ce cas différent…"
            )
            == Treatment.DISTINGUISHED
        )

    def test_followed(self) -> None:
        assert (
            classify_treatment(
                "Le Tribunal confirme la jurisprudence de l'ATF 145 III 72."
            )
            == Treatment.FOLLOWED
        )

    def test_followed_needs_a_reference_to_case_law(self) -> None:
        # "gemäss" / "conformément à" introducing a statute say nothing
        # about how the cited decision is treated.
        assert (
            classify_treatment(
                "Genugtuung gemäss Art. 429 Abs. 1 lit. c StPO "
                "(BGE 143 IV 339 E. 3.1)."
            )
            == Treatment.CITED
        )
        assert (
            classify_treatment(
                "Indemnité allouée conformément à l'art. 429 CPP "
                "(ATF 143 IV 339)."
            )
            == Treatment.CITED
        )
        assert (
            classify_treatment(
                "Gemäss bundesgerichtlicher Rechtsprechung (BGE 143 IV 339)"
            )
            == Treatment.FOLLOWED
        )

    # Citing passages of the corpus that the first cue list misread.
    @pytest.mark.parametrize(
        "passage",
        [
            # A negated cue.
            "il y a cas grave au sens de l'art. 19 ch. 2 let. a LStup à "
            "partir de 18 g de drogue pure (ATF 109 IV 143, JdT 1984 IV 84, "
            "dont les principes n'ont pas été affectés par le changement de "
            "jurisprudence consacré par l'ATF 117 IV 314).",
            "Ses développements n'emportent nullement la conviction et ne "
            "sauraient conduire à un revirement de jurisprudence "
            "(ATF 143 IV 339).",
            "doch ist in jenem Entscheid (BGE 143 IV 339) weder eine "
            "Praxisänderung zu erblicken",
            "Il n'est pas contestable que l'ATF 143 IV 339 s'applique.",
            # A cue inside another word.
            "Il est incontestable que l'indemnité est due (ATF 143 IV 339).",
            # A party's argument, a provision, the lower court's judgment.
            "Contrairement à ce que suggèrent les développements du "
            "recourant, on ne saurait déduire de la jurisprudence que la "
            "quotité journalière ne pourrait être réduite (ATF 143 IV 339).",
            "Auch im Rahmen der - vorliegend zwar nicht anwendbaren - "
            "Bestimmungen nach Art. 429 Abs. 1 lit. c StPO beurteilt sich der "
            "Genugtuungsanspruch nach Art. 49 OR (BGE 146 IV 231 E. 2.3.1).",
            "Vu l'issue de l'appel, la condamnation étant confirmée, il n'y "
            "a pas de place pour une indemnité (ATF 139 IV 241 consid. 1).",
        ],
    )
    def test_no_treatment_is_guessed(self, passage: str) -> None:
        assert classify_treatment(passage) == Treatment.CITED

    def test_a_sentence_end_closes_the_negated_clause(self) -> None:
        assert (
            classify_treatment(
                "Le recourant ne le conteste pas. Selon la jurisprudence, "
                "l'arrestation constitue une mesure privative de liberté "
                "(ATF 143 IV 339 consid. 3.2)."
            )
            == Treatment.FOLLOWED
        )
        assert (
            classify_treatment(
                "Gemäss bundesgerichtlicher Rechtsprechung ist Art. 430 StPO "
                "auf unzurechnungsfähige Beschuldigte nicht anwendbar "
                "(BGE 145 IV 94 Erw. 2.1)."
            )
            == Treatment.FOLLOWED
        )

    def test_neutral_default(self) -> None:
        assert (
            classify_treatment("Voir aussi ATF 145 III 72.") == Treatment.CITED
        )
        assert classify_treatment("") == Treatment.CITED

    def test_severity_order_overruled_beats_followed(self) -> None:
        # Both cues present — the more severe one wins.
        passage = (
            "Le tribunal confirme, mais opère un revirement de jurisprudence."
        )
        assert classify_treatment(passage) == Treatment.OVERRULED

    def test_cues_are_the_classifier_s(self) -> None:
        for cue in treatment_cues(Treatment.OVERRULED):
            assert classify_treatment(f"x {cue} y") == Treatment.OVERRULED
        assert "praxisänderung" in treatment_cues(Treatment.OVERRULED)
        assert treatment_cues(Treatment.CITED) == ()

    def test_is_negative(self) -> None:
        assert is_negative_treatment(Treatment.OVERRULED)
        assert is_negative_treatment(Treatment.CRITICIZED)
        assert not is_negative_treatment(Treatment.DISTINGUISHED)
        assert not is_negative_treatment(Treatment.FOLLOWED)
        assert not is_negative_treatment(Treatment.CITED)


class TestContextAndEdges:
    def test_extract_with_context_returns_passage(self) -> None:
        text = (
            "x" * 50 + "un revirement : ATF 130 III 28 abandonnée" + "y" * 50
        )
        [(citation, context)] = extract_citations_with_context(text, window=30)
        assert citation.key == "ATF_130_III_28"
        assert "revirement" in context

    def test_edges_default_shape_unchanged(self) -> None:
        edges = build_citation_edges([("k", "voir ATF 145 III 72")])
        assert edges == [
            {"source": "k", "target": "ATF_145_III_72", "kind": "ATF"}
        ]

    def test_edges_with_treatment(self) -> None:
        records = [
            (
                "k1",
                "revirement de jurisprudence : ATF 130 III 28 ne saurait être maintenue",
            ),
            ("k2", "confirme la jurisprudence de l'ATF 145 III 72"),
        ]
        edges = build_citation_edges(records, with_treatment=True)
        by_target = {e["target"]: e for e in edges}
        assert by_target["ATF_130_III_28"]["treatment"] == "overruled"
        assert by_target["ATF_145_III_72"]["treatment"] == "followed"
