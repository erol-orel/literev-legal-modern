"""Tests of the citation treatment rules.

The positive passages are citing passages of the corpus that the probe of
docs/adverse-authority.md labelled and checked by eye; the negative ones
are the corpus passages the earlier cue lists misread (the author of a
change of case law, a party's criticism, a party's comparison).
"""

from __future__ import annotations

import pytest

from lr_legal import (
    Treatment,
    build_citation_edges,
    classify_treatment,
    is_negative_treatment,
    most_severe,
    treatment_cues,
    treatment_passage,
)


def treat(text: str, citation: str) -> Treatment:
    """The treatment of the first ``citation`` in ``text``."""
    start = text.index(citation)
    return classify_treatment(text, start, start + len(citation))


class TestOverruled:
    def test_subject_of_ueberholt(self) -> None:
        text = (
            "Vor diesem Hintergrund erweist sich der von der Staatsanwaltschaft "
            "zur Untermauerung ihres Standpunktes zitierte BGE 108 Ia 13 als "
            "überholt."
        )
        assert treat(text, "BGE 108 Ia 13") == Treatment.OVERRULED

    def test_former_case_law_fr(self) -> None:
        text = (
            "Alors que la jurisprudence antérieure (ATF 134 IV 328 consid. "
            "2.1) considérait que l'art. 97 al. 3 CP ne trouvait application "
            "qu'en présence d'un jugement de condamnation, le Tribunal "
            "fédéral, dans un arrêt publié aux ATF 139 IV 62 (consid. 1.5) "
            "est revenu sur cette jurisprudence."
        )
        assert treat(text, "ATF 134 IV 328") == Treatment.OVERRULED
        # The decision that changed the case law still stands.
        assert treat(text, "ATF 139 IV 62") == Treatment.CITED

    def test_change_of_former_case_law(self) -> None:
        text = (
            "Dans ce cas, contrairement à la lettre de la disposition et en "
            "modification de la jurisprudence antérieure (ATF 134 IV 132 "
            "consid. 6.1), il s'agit de diminuer la faute et non la peine "
            "(ATF 136 IV 55 consid. 5.5)."
        )
        assert treat(text, "ATF 134 IV 132") == Treatment.OVERRULED
        assert treat(text, "ATF 136 IV 55") == Treatment.CITED

    def test_former_case_law_de(self) -> None:
        text = (
            "Diese Bestimmung betraf nach der früheren Rechtsprechung des "
            "Bundesgerichts zunächst das sogenannte fortgesetzte Delikt (vgl. "
            "z.B. BGE 109 IV 84 E. 1). Sie erfasst gemäss der durch BGE 131 "
            "IV 83 E. 2.4 begründeten neuen Rechtsprechung nur noch die Fälle "
            "der Handlungseinheit."
        )
        assert treat(text, "BGE 109 IV 84") == Treatment.OVERRULED
        assert treat(text, "BGE 131 IV 83") == Treatment.CITED

    def test_practice_changed_by_a_later_decision(self) -> None:
        text = (
            "Das Bundesgericht hat in BGE 136 IV 1 seine bisherige Praxis, "
            "wonach Vorstrafenlosigkeit zwingend strafmindernd zu "
            "berücksichtigen war (vgl. nur BGE 98 IV 124, Erw. 11), geändert."
        )
        assert treat(text, "BGE 98 IV 124") == Treatment.OVERRULED
        assert treat(text, "BGE 136 IV 1") == Treatment.CITED

    @pytest.mark.parametrize(
        "text",
        [
            # The author of a change of case law is not overruled.
            "Dans l'ATF 134 I 75, le Tribunal fédéral a procédé à un "
            "revirement de jurisprudence.",
            "Mit BGE 145 IV 10 hat das Bundesgericht eine Praxisänderung "
            "vorgenommen.",
            # The case law that came after an older one.
            "Il s'agit d'une ancienne jurisprudence, antérieure à celle "
            "publiée sous l'ATF 136 IV 55.",
            # Abandoned conclusions, not case law.
            "Le recourant a abandonné ses conclusions en indemnisation "
            "(ATF 140 IV 1).",
            # A negated cue.
            "doch ist in jenem Entscheid (BGE 143 IV 339) weder eine "
            "Praxisänderung zu erblicken noch wurde die frühere "
            "Rechtsprechung aufgegeben.",
        ],
    )
    def test_not_overruled(self, text: str) -> None:
        citation = next(
            word
            for word in (
                "ATF 134 I 75",
                "BGE 145 IV 10",
                "ATF 136 IV 55",
                "ATF 140 IV 1",
                "BGE 143 IV 339",
            )
            if word in text
        )
        assert treat(text, citation) == Treatment.CITED


class TestCriticized:
    def test_next_sentence_names_this_case_law(self) -> None:
        text = (
            "La jurisprudence reconnaît certes la qualité de titres aux "
            "formulaires A (arrêt 6B_1315/2019 du 3 juin 2020). Cette "
            "jurisprudence fait l'objet de critiques dans la doctrine "
            "(TRECHSEL, Praxiskommentar, 4e éd., 2021, p. 1284)."
        )
        assert treat(text, "6B_1315/2019") == Treatment.CRITICIZED

    def test_after_a_paragraph_number(self) -> None:
        text = (
            "On peut voir un besoin de protection dans le simple fait de "
            "mettre un tiers en danger (cf. ATF 138 III 593, considérant "
            "5.2). Cette jurisprudence a cependant été vivement critiquée "
            "par la doctrine."
        )
        assert treat(text, "ATF 138 III 593") == Treatment.CRITICIZED

    @pytest.mark.parametrize(
        "text",
        [
            # A party criticising the lower court, not the case law.
            "Les constatations de l'autorité précédente, fondées sur l'ATF "
            "141 IV 369, sont critiquées par le recourant.",
            "Le recourant critique l'application de l'ATF 141 IV 369 par la "
            "cour cantonale.",
        ],
    )
    def test_not_criticized(self, text: str) -> None:
        assert treat(text, "ATF 141 IV 369") == Treatment.CITED


class TestDistinguished:
    def test_present_case_differs(self) -> None:
        text = (
            "En l'occurrence, le cas d'espèce se distingue des arrêts "
            "6B_1052/2014 et 6B_437/2014 dont se prévaut le recourant."
        )
        assert treat(text, "6B_1052/2014") == Treatment.DISTINGUISHED
        assert treat(text, "6B_437/2014") == Treatment.DISTINGUISHED

    def test_unlike_the_decision(self) -> None:
        text = (
            "Anders als im Urteil des Bundesgerichts 6B_369/2013 vom 31. "
            "Oktober 2013, bei dem sich das Opfer nur noch oberflächlich "
            "erinnern konnte, kann hier nicht von einer bloss formellen "
            "Gewährung des Konfrontationsrechts die Rede sein."
        )
        assert treat(text, "6B_369/2013") == Treatment.DISTINGUISHED

    def test_not_comparable(self) -> None:
        text = (
            "Das von der Verteidigung angeführte Urteil 6B_695/2011 vom 15. "
            "März 2012 sei nicht vergleichbar, da das Opfer in jenem Fall "
            "ein junger Erwachsener gewesen sei."
        )
        assert treat(text, "6B_695/2011") == Treatment.DISTINGUISHED

    @pytest.mark.parametrize(
        "text",
        [
            # A party's comparison.
            "Il estime qu'à la différence de ces affaires (arrêt "
            "6B_100/2020), sa situation justifiait une indemnité.",
            # A lower court departing from a remand, not a case set apart.
            "La cour cantonale a statué contrairement aux considérants "
            "contraignants de l'arrêt de renvoi 6B_100/2020.",
            # "Contrairement à ce que soutient le recourant".
            "Contrairement à ce que soutient le recourant, la jurisprudence "
            "s'applique (arrêt 6B_100/2020).",
        ],
    )
    def test_not_distinguished(self, text: str) -> None:
        assert treat(text, "6B_100/2020") == Treatment.CITED


class TestApi:
    def test_neutral_default(self) -> None:
        assert treat("Voir aussi ATF 145 III 72.", "ATF 145 III 72") == (
            Treatment.CITED
        )
        assert classify_treatment("", 0, 0) == Treatment.CITED
        assert classify_treatment("ATF 1 I 1", 5, 2) == Treatment.CITED

    def test_most_severe(self) -> None:
        assert (
            most_severe([Treatment.DISTINGUISHED, Treatment.OVERRULED])
            == Treatment.OVERRULED
        )
        assert most_severe([]) == Treatment.CITED

    def test_cues_are_whole_words(self) -> None:
        for treatment in Treatment:
            for cue in treatment_cues(treatment):
                assert "'" not in cue and "\u2019" not in cue
        assert "überholt" in treatment_cues(Treatment.OVERRULED)
        assert "praxisänderung" not in {
            cue.casefold() for cue in treatment_cues(Treatment.OVERRULED)
        }
        assert treatment_cues(Treatment.CITED) == ()

    def test_is_negative(self) -> None:
        assert is_negative_treatment(Treatment.OVERRULED)
        assert is_negative_treatment(Treatment.CRITICIZED)
        assert not is_negative_treatment(Treatment.DISTINGUISHED)
        assert not is_negative_treatment(Treatment.CITED)

    def test_passage_is_the_sentence_and_the_next(self) -> None:
        text = (
            "Premier point. La jurisprudence est constante (ATF 1 I 1). "
            "Elle est critiquée. Dernier point."
        )
        start = text.index("ATF 1 I 1")
        low, high = treatment_passage(text, start, start + 9)
        assert text[low:high].strip() == (
            "La jurisprudence est constante (ATF 1 I 1). Elle est critiquée."
        )


class TestEdges:
    def test_default_shape(self) -> None:
        edges = build_citation_edges([("k", "voir ATF 145 III 72")])
        assert edges == [
            {"source": "k", "target": "ATF_145_III_72", "kind": "ATF"}
        ]

    def test_with_treatment_takes_the_most_severe_citation(self) -> None:
        records = [
            (
                "k1",
                "Voir ATF 134 IV 132. En modification de la jurisprudence "
                "antérieure (ATF 134 IV 132 consid. 6.1), il s'agit de "
                "diminuer la faute.",
            ),
            ("k2", "Voir ATF 145 III 72."),
        ]
        edges = build_citation_edges(records, with_treatment=True)
        by_target = {edge["target"]: edge for edge in edges}
        assert by_target["ATF_134_IV_132"]["treatment"] == "overruled"
        assert by_target["ATF_145_III_72"]["treatment"] == "cited"
        assert len(edges) == 2
