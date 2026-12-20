"""Fake ports and a French corpus for the research engine tests.

The matter is compensation after pre-trial detention (art. 429 ss CPP).

- ATF 143 IV 339 (6B_478/2016 of 8 June 2017) is a real decision: its text
  below is an excerpt of the published considérants 3, 3.1 and 3.2, with
  omissions marked ``[...]``. The case itself concerned a seven-hour arrest;
  no fact of it is invented here.
- Every other decision is fictitious and says so in its first line: dockets
  numbered 9001 and up, year 2099, application no. 99999/99. Their facts,
  amounts and wording are invented for the tests.
- The statute texts are the current Fedlex versions (CPP consolidated on
  1 April 2025, including art. 429 as revised on 1 January 2024), with
  typographic apostrophes written as ASCII ones.
"""

from __future__ import annotations

import re
import threading
import unicodedata

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from lr_contracts.research import (
    CaseLawHit,
    StatuteArticle,
    StatuteParagraph,
)

QUESTION = (
    "éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de "
    "détention préventive"
)

PLANNING_MARK = "A colleague brings you a client matter"
READING_MARK = "reviewing a court decision"
WRITING_MARK = "you now write the research memo"
AFTER_READING_MARK = "no decision read decides the issue"
GROUNDING_MARK = "Each numbered sentence below is in the memo"


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# Case law -------------------------------------------------------------------

ATF_TEXT = """\
Urteilskopf
143 IV 339
43. Extrait de l'arrêt de la Cour de droit pénal dans la cause X. contre \
Ministère public de la République et canton de Genève (recours en matière \
pénale)
6B_478/2016 du 8 juin 2017

Extrait des considérants:
3.
Le recourant, qui se réfère aux art. 215, 217 et 429 al. 1 let. c CPP, \
conteste le refus de l'autorité précédente de lui allouer une indemnité pour \
le tort moral qu'il allègue avoir subi en raison d'atteintes \
particulièrement graves à sa personnalité.
3.1
Afin d'avoir droit à l'indemnité visée par l'art. 429 al. 1 let. c CPP, \
l'intensité de l'atteinte à la personnalité doit être analogue à celle \
requise dans le contexte de l'art. 49 CO (arrêt 6B_928/2014 du 10 mars 2016 \
consid. 5.1, non publié in ATF 142 IV 163).
L'indemnité pour tort moral sera régulièrement allouée si le prévenu s'est \
trouvé en détention provisoire ou en détention pour des motifs de sûreté. \
[...]
Selon la jurisprudence, un montant de 200 fr. par jour en cas de détention \
injustifiée de courte durée constitue une indemnité appropriée, dans la \
mesure où il n'existe pas de circonstances particulières qui pourraient \
fonder le versement d'un montant inférieur ou supérieur (arrêt 6B_909/2015 du \
22 juin 2016 consid. 2.2.1). Le taux journalier n'est qu'un critère qui \
permet de déterminer un ordre de grandeur pour le tort moral. Il convient \
ensuite de corriger ce montant compte tenu des particularités du cas (durée \
de la détention, retentissement de la procédure sur l'environnement de la \
personne acquittée, gravité des faits reprochés, etc.). Lorsque la détention \
injustifiée s'étend sur une longue période, une augmentation linéaire du \
montant accordé dans les cas de détention plus courte n'est pas adaptée, car \
le fait de l'arrestation et de la détention pèse d'un poids en tout cas aussi \
important que l'élément de durée pour apprécier l'atteinte que subit la \
personne incarcérée. Aussi, lorsque la durée de détention est de plusieurs \
mois, convient-il en règle générale de réduire le montant journalier de \
l'indemnité (arrêt 6B_909/2015 précité consid. 2.2.1; cf. ATF 113 Ib 155 \
consid. 3b p. 156).
3.2
La notion de privation de liberté au sens de l'art. 429 al. 1 let. c CPP \
doit s'interpréter à la lumière des art. 51 et 110 al. 7 CP. [...] Il \
s'ensuit qu'une appréhension, suivie d'une arrestation, qui s'étendent sur \
une durée totalisant plus de trois heures, constituent une atteinte à la \
liberté qui peut donner lieu à indemnisation. [...]
"""

BGER_FAULT_TEXT = """\
Arrêt fictif établi pour les tests (6B_9001/2099), Cour de droit pénal.

Considérant en droit :
2.1 Selon l'art. 430 al. 1 let. a CPP, l'autorité pénale peut réduire ou
refuser l'indemnité ou la réparation du tort moral lorsque le prévenu a
provoqué illicitement et fautivement l'ouverture de la procédure ou a rendu
plus difficile la conduite de celle-ci.
2.3 En l'espèce, la recourante a menti sur son emploi du temps et a ainsi
rendu plus difficile la conduite de l'enquête. C'est sans arbitraire que
l'autorité cantonale a réduit de moitié la réparation du tort moral, soit
50 % du montant de 200 fr. par jour retenu en première instance
(cf. ATF 143 IV 339 consid. 3.1).

Par ces motifs : le recours est rejeté.
"""

BGER_DE_TEXT = """\
Fiktives, für die Tests verfasstes Urteil (6B_9002/2099), Strafrechtliche
Abteilung.

Erwägungen:
4.1 Nach Art. 429 Abs. 1 lit. c StPO hat die beschuldigte Person bei einem
Freispruch Anspruch auf Genugtuung für besonders schwere Verletzungen ihrer
persönlichen Verhältnisse, insbesondere bei Freiheitsentzug. Bei
Untersuchungshaft von kurzer Dauer erachtet das Bundesgericht eine
Genugtuung von Fr. 200.-- pro Tag als angemessen (BGE 143 IV 339 E. 3.1).
4.2 Bei längerer Haft ist der Betrag pro Tag in der Regel zu senken.
"""

GE_TEXT = """\
ACPR/9001/2099 — décision fictive établie pour les tests (Chambre pénale de
recours).

En fait :
La recourante, qui exerce la prostitution, a été détenue provisoirement
pendant 70 jours avant le classement de la procédure.

En droit :
4. La recourante réclame une indemnité pour perte de gain. Elle n'a toutefois
produit aucune pièce établissant les revenus tirés de son activité de
prostitution, ni déclaration fiscale, ni relevé bancaire. Faute de preuve du
dommage économique, sa prétention fondée sur l'art. 429 al. 1 let. b CPP doit
être rejetée.
5. S'agissant du tort moral (art. 429 al. 1 let. c CPP), la Chambre se réfère
à l'ATF 143 IV 339 consid. 3.1 et fixe la réparation à 200 fr. par jour de
détention, soit 14'000 fr. pour 70 jours.

PAR CES MOTIFS, LA COUR : alloue à la recourante 14'000 fr. à titre de
réparation du tort moral ; rejette la demande d'indemnité pour perte de gain.
"""

VD_TEXT = """\
Arrêt fictif établi pour les tests (CREP 2099/9001), Chambre des recours
pénale.

En droit :
3. Pour une détention provisoire de plusieurs mois, la jurisprudence admet de
réduire le montant journalier de la réparation du tort moral (ATF 143 IV 339
consid. 3.1). En l'espèce, pour 150 jours de détention injustifiée, une
indemnité de 100 fr. par jour, soit 15'000 fr., apparaît adéquate
(art. 429 al. 1 let. c CPP).
"""

ECHR_TEXT = """\
CASE OF A.B. v. SWITZERLAND (Application no. 99999/99) — fictitious judgment
written for the tests.

THE LAW
45. The Court reiterates that Article 5 § 5 of the Convention is complied
with where it is possible to apply for compensation in respect of a
deprivation of liberty effected in conditions contrary to paragraphs 1, 2,
3 or 4. The right to compensation set forth in paragraph 5 presupposes that
a violation of one of its other paragraphs has been established.
"""

TENANCY_TEXT = """\
Arrêt fictif établi pour les tests (4A_9003/2099) — droit du bail.
3. L'indemnité due par le locataire pour l'occupation illicite des locaux
après la fin du bail correspond au loyer convenu.
"""


@dataclass(slots=True)
class StoredDecision:
    """A decision of the fake case-law store."""

    hit: CaseLawHit
    text: str


def _hit(
    source: str,
    record_key: str,
    *,
    court: str,
    level: str,
    citation: str,
    date: str,
    language: str,
    title: str,
    summary: str = "",
) -> CaseLawHit:
    return CaseLawHit(
        source=source,
        record_key=record_key,
        court=court,
        level=level,  # type: ignore[arg-type]
        citation=citation,
        decision_date=date,
        language=language,
        title=title,
        summary=summary,
        url=f"https://example.test/{source}/{record_key}",
        score=0.0,
    )


def atf_143_iv_339() -> StoredDecision:
    """The real leading decision (excerpt)."""
    return StoredDecision(
        _hit(
            "atf",
            "ATF_143_IV_339",
            court="Tribunal fédéral",
            level="federal",
            citation="ATF 143 IV 339",
            date="2017-06-08",
            language="fr",
            title="Tort moral pour privation de liberté injustifiée",
            summary="Réparation du tort moral selon l'art. 429 al. 1 let. c "
            "CPP ; privation de liberté de plus de trois heures.",
        ),
        ATF_TEXT,
    )


def french_corpus() -> list[StoredDecision]:
    """The corpus used by the end-to-end tests."""
    return [
        atf_143_iv_339(),
        StoredDecision(
            _hit(
                "bundesgericht",
                "CH_BGer_6B_9001_2099",
                court="Tribunal fédéral",
                level="federal",
                citation="6B_9001/2099",
                date="2099-03-03",
                language="fr",
                title="Arrêt fictif : réduction de l'indemnité pour faute",
            ),
            BGER_FAULT_TEXT,
        ),
        StoredDecision(
            _hit(
                "bundesgericht",
                "CH_BGer_6B_9002_2099",
                court="Bundesgericht",
                level="federal",
                citation="6B_9002/2099",
                date="2099-05-12",
                language="de",
                title="Fiktives Urteil: Genugtuung für Untersuchungshaft",
            ),
            BGER_DE_TEXT,
        ),
        StoredDecision(
            _hit(
                "chambre_penale",
                "ACPR_9001_2099",
                court="Chambre pénale de recours (GE)",
                level="cantonal",
                citation="ACPR/9001/2099",
                date="2099-02-10",
                language="fr",
                title="Décision fictive : indemnisation, prostitution, perte "
                "de gain",
            ),
            GE_TEXT,
        ),
        StoredDecision(
            _hit(
                "vd_tc",
                "VD_CREP_2099_9001",
                court="Tribunal cantonal (VD)",
                level="cantonal",
                citation="CREP 2099/9001",
                date="2099-09-01",
                language="fr",
                title="Arrêt fictif : détention de longue durée, montant "
                "journalier réduit",
            ),
            VD_TEXT,
        ),
        StoredDecision(
            _hit(
                "echr",
                "001-999999",
                court="European Court of Human Rights",
                level="international",
                citation="A.B. v. Switzerland, no. 99999/99",
                date="2099-01-12",
                language="en",
                title="Fictitious judgment: Article 5 § 5 compensation",
            ),
            ECHR_TEXT,
        ),
        StoredDecision(
            _hit(
                "bundesgericht",
                "CH_BGer_4A_9003_2099",
                court="Tribunal fédéral",
                level="federal",
                citation="4A_9003/2099",
                date="2099-11-30",
                language="fr",
                title="Arrêt fictif : bail, indemnité pour occupation "
                "illicite",
            ),
            TENANCY_TEXT,
        ),
    ]


class FakeCaseLaw:
    """In-memory case-law search.

    A decision is a hit when a query word (four letters or more) is in its
    text or title, or when the query contains its citation (as a lookup by
    citation does). Decisions listed in ``citation_only`` are found only by
    their citation.
    """

    def __init__(
        self,
        decisions: list[StoredDecision],
        *,
        failing_queries: Sequence[str] = (),
        fail_all: bool = False,
        unavailable_texts: Sequence[str] = (),
        passages: bool = False,
        citation_only: Sequence[str] = (),
    ) -> None:
        self.decisions = decisions
        self.failing_queries = set(failing_queries)
        self.fail_all = fail_all
        self.unavailable_texts = set(unavailable_texts)
        self.with_passages = passages
        self.citation_only = set(citation_only)
        self.calls: list[
            tuple[str, tuple[str, ...], tuple[str, ...] | None]
        ] = []
        self.scoped: list[tuple[str, tuple[str, ...]]] = []
        self.most_terms: dict[str, bool] = {}
        self.levels: dict[str, tuple[str, ...] | None] = {}
        self.fetched: list[str] = []
        self._lock = threading.Lock()

    def search(
        self,
        query: str,
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
        cantons: Sequence[str] | None = None,
        require_most_terms: bool = False,
        levels: Sequence[str] | None = None,
    ) -> list[CaseLawHit]:
        with self._lock:
            self.levels[query] = tuple(levels) if levels is not None else None
            self.calls.append(
                (
                    query,
                    tuple(languages),
                    tuple(sources) if sources is not None else None,
                )
            )
            self.scoped.append((query, tuple(cantons or ())))
            self.most_terms[query] = require_most_terms
        if self.fail_all or query in self.failing_queries:
            raise ConnectionError("elasticsearch unavailable")
        folded_query = _fold(query)
        words = [w for w in re.findall(r"\w+", folded_query) if len(w) >= 4]
        hits: list[CaseLawHit] = []
        for stored in self.decisions:
            hit = stored.hit
            if languages and hit.language not in languages:
                continue
            if sources is not None and hit.source not in sources:
                continue
            if cantons is not None and (
                hit.level != "cantonal" or hit.canton not in cantons
            ):
                continue
            if levels is not None and hit.level not in levels:
                continue
            score = 0
            if hit.record_key not in self.citation_only:
                folded = _fold(stored.text + " " + hit.title)
                score = sum(folded.count(word) for word in words)
            if hit.citation and _fold(hit.citation) in folded_query:
                score += 100
            if score:
                passages: tuple[str, ...] = ()
                if self.with_passages:
                    passages = (stored.text[:300],)
                hits.append(
                    CaseLawHit(
                        **{
                            **_asdict(hit),
                            "score": float(score),
                            "passages": passages,
                        }
                    )
                )
        hits.sort(key=lambda h: -h.score)
        return hits[:size]

    def fetch_text(self, source: str, record_key: str) -> str:
        with self._lock:
            self.fetched.append(record_key)
        if record_key in self.unavailable_texts:
            raise KeyError(record_key)
        for stored in self.decisions:
            if (stored.hit.source, stored.hit.record_key) == (
                source,
                record_key,
            ):
                return stored.text
        raise KeyError(record_key)


def _asdict(hit: CaseLawHit) -> dict[str, Any]:
    return {name: getattr(hit, name) for name in CaseLawHit.__slots__}


SEMANTIC_TEXT = """\
Arrêt fictif établi pour les tests (AARP/9009/2099).
La requérante, travailleuse du sexe, fut incarcérée cent trente jours ; la
Cour lui alloue 18'000 fr. pour l'atteinte subie.
"""


def semantic_only() -> StoredDecision:
    """A fictitious decision sharing no word with the planned queries."""
    return StoredDecision(
        _hit(
            "chambre_penale",
            "AARP_9009_2099",
            court="Chambre pénale d'appel et de révision (GE)",
            level="cantonal",
            citation="AARP/9009/2099",
            date="2099-04-04",
            language="fr",
            title="Arrêt fictif : travailleuse du sexe incarcérée",
        ),
        SEMANTIC_TEXT,
    )


class FakeSimilarCaseLaw:
    """In-memory semantic search (the dense leg).

    ``matches`` maps a phrase to the record keys of the decisions "close in
    meaning" to any text containing it (accents and case ignored), best
    first. Each hit carries one passage: the second line of its text (the
    first says the decision is fictitious).
    """

    def __init__(
        self,
        decisions: list[StoredDecision],
        matches: dict[str, Sequence[str]],
        *,
        fail: bool = False,
        drop_last: bool = False,
    ) -> None:
        self.decisions = {d.hit.record_key: d for d in decisions}
        self.matches = {
            _fold(phrase): keys for phrase, keys in matches.items()
        }
        self.fail = fail
        self.drop_last = drop_last
        self.calls: list[
            tuple[
                tuple[str, ...],
                tuple[str, ...],
                tuple[str, ...] | None,
                int,
            ]
        ] = []

    def similar(
        self,
        texts: Sequence[str],
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
    ) -> list[list[CaseLawHit]]:
        self.calls.append(
            (
                tuple(texts),
                tuple(languages),
                tuple(sources) if sources is not None else None,
                size,
            )
        )
        if self.fail:
            raise ConnectionError("embedding service unavailable")
        answers: list[list[CaseLawHit]] = []
        for text in texts:
            folded = _fold(text)
            keys = [
                key
                for phrase, listed in self.matches.items()
                if phrase in folded
                for key in listed
            ]
            hits: list[CaseLawHit] = []
            for rank, key in enumerate(dict.fromkeys(keys)):
                stored = self.decisions[key]
                if sources is not None and stored.hit.source not in sources:
                    continue
                hits.append(
                    CaseLawHit(
                        **{
                            **_asdict(stored.hit),
                            "score": 1.0 - rank / 100,
                            "passages": (stored.text.splitlines()[1],),
                        }
                    )
                )
            answers.append(hits[:size])
        return answers[:-1] if self.drop_last else answers


# Statutes -------------------------------------------------------------------

ART_429 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    version_date="2025-04-01",
    article="429",
    heading="Prétentions",
    text=(
        "1 Si le prévenu est acquitté totalement ou en partie ou s'il "
        "bénéficie d'une ordonnance de classement, il a droit à:\n"
        "a. une indemnité fixée conformément au tarif des avocats, pour les "
        "dépenses occasionnées par l'exercice raisonnable de ses droits de "
        "procédure; les tarifs des avocats n'opèrent aucune distinction "
        "entre l'indemnité allouée et les honoraires dus en cas de défense "
        "privée;\n"
        "b. une indemnité pour le dommage économique subi au titre de sa "
        "participation obligatoire à la procédure pénale;\n"
        "c. une réparation du tort moral subi en raison d'une atteinte "
        "particulièrement grave à sa personnalité, notamment en cas de "
        "privation de liberté.\n"
        "2 L'autorité pénale examine d'office les prétentions du prévenu. "
        "Elle peut enjoindre à celui-ci de les chiffrer et de les justifier.\n"
        "3 Lorsque le prévenu a chargé un défenseur privé de sa défense, "
        "celui-ci a un droit exclusif à l'indemnité prévue à l'al. 1, let. a, "
        "sous réserve de règlement de compte avec son client. Le défenseur "
        "peut contester la décision fixant l'indemnité en usant des voies de "
        "droit autorisées pour attaquer la décision finale."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
    paragraphs=(
        StatuteParagraph(
            "1",
            "Si le prévenu est acquitté totalement ou en partie ou s'il "
            "bénéficie d'une ordonnance de classement, il a droit à:",
            (
                ("a", "une indemnité fixée conformément au tarif des avocats"),
                ("b", "une indemnité pour le dommage économique"),
                ("c", "une réparation du tort moral"),
            ),
        ),
        StatuteParagraph(
            "2",
            "L'autorité pénale examine d'office les prétentions du prévenu.",
        ),
        StatuteParagraph(
            "3", "Lorsque le prévenu a chargé un défenseur privé de sa défense"
        ),
    ),
)
ART_430 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    version_date="2025-04-01",
    article="430",
    heading="Réduction ou refus de l'indemnité ou de la réparation du tort "
    "moral",
    text=(
        "1 L'autorité pénale peut réduire ou refuser l'indemnité ou la "
        "réparation du tort moral dans les cas suivants:\n"
        "a. le prévenu a provoqué illicitement et fautivement l'ouverture de "
        "la procédure ou a rendu plus difficile la conduite de celle-ci;\n"
        "b. la partie plaignante est astreinte à indemniser le prévenu;\n"
        "c. les dépenses du prévenu sont insignifiantes.\n"
        "2 Dans la procédure de recours, l'indemnité et la réparation du tort "
        "moral peuvent également être réduites si les conditions fixées à "
        "l'art. 428, al. 2, sont remplies."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_430",
    paragraphs=(
        StatuteParagraph(
            "1",
            "L'autorité pénale peut réduire ou refuser l'indemnité ou la "
            "réparation du tort moral dans les cas suivants:",
            (
                ("a", "le prévenu a provoqué illicitement et fautivement"),
                ("b", "la partie plaignante est astreinte à indemniser"),
                ("c", "les dépenses du prévenu sont insignifiantes"),
            ),
        ),
        StatuteParagraph("2", "Dans la procédure de recours"),
    ),
)
ART_431 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    version_date="2025-04-01",
    article="431",
    heading="Indemnité et réparation du tort moral en cas de mesures de "
    "contrainte illicites ou de détention excédant la durée autorisée",
    text=(
        "1 Si le prévenu a, de manière illicite, fait l'objet de mesures de "
        "contrainte, l'autorité pénale lui alloue une juste indemnité et "
        "réparation du tort moral.\n"
        "2 En cas de détention provisoire et de détention pour des motifs de "
        "sûreté, le prévenu a droit à une indemnité ou à une réparation du "
        "tort moral lorsque la détention a excédé la durée autorisée et que "
        "la privation de liberté excessive ne peut être imputée sur les "
        "sanctions prononcées à raison d'autres infractions.\n"
        "3 Le prévenu n'a pas droit aux prestations mentionnées à l'al. 2 "
        "s'il:\n"
        "a. est condamné à une peine pécuniaire, à un travail d'intérêt "
        "général ou à une amende, dont la conversion donnerait lieu à une "
        "peine privative de liberté qui ne serait pas notablement plus courte "
        "que la détention provisoire ou la détention pour des motifs de "
        "sûreté;\n"
        "b. est condamné à une peine privative de liberté assortie du sursis, "
        "dont la durée dépasse celle de la détention provisoire ou de la "
        "détention pour des motifs de sûreté qu'il a subie."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_431",
    paragraphs=(
        StatuteParagraph("1", "Si le prévenu a, de manière illicite"),
        StatuteParagraph("2", "En cas de détention provisoire"),
        StatuteParagraph(
            "3",
            "Le prévenu n'a pas droit aux prestations mentionnées à l'al. 2 "
            "s'il:",
            (("a", "est condamné à une peine pécuniaire"), ("b", "sursis")),
        ),
    ),
)
ART_396 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    version_date="2025-04-01",
    article="396",
    heading="Forme et délai",
    text=(
        "1 Le recours contre les décisions notifiées par écrit ou oralement "
        "est motivé et adressé par écrit, dans le délai de dix jours, à "
        "l'autorité de recours.\n"
        "2 Le recours pour déni de justice ou retard injustifié n'est soumis "
        "à aucun délai."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_396",
    paragraphs=(
        StatuteParagraph("1", "Le recours contre les décisions notifiées"),
        StatuteParagraph("2", "Le recours pour déni de justice"),
    ),
)
ART_89 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    version_date="2025-04-01",
    article="89",
    heading="Dispositions générales",
    text=(
        "1 Les délais fixés par la loi ne peuvent être prolongés.\n"
        "2 La procédure pénale ne connaît pas de féries judiciaires."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_89",
    paragraphs=(
        StatuteParagraph("1", "Les délais fixés par la loi"),
        StatuteParagraph("2", "La procédure pénale ne connaît pas de féries"),
    ),
)
ART_51 = StatuteArticle(
    sr="311.0",
    act_abbr="CP",
    act_title="Code pénal suisse",
    lang="fr",
    version_date="2026-11-01",
    article="51",
    heading="Imputation de la détention avant jugement",
    text=(
        "Le juge impute sur la peine la détention avant jugement subie par "
        "l'auteur dans le cadre de l'affaire qui vient d'être jugée ou d'une "
        "autre procédure. Un jour de détention correspond à un jour-amende."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/54/757_781_799/fr#art_51",
)
ART_5_CEDH = StatuteArticle(
    sr="0.101",
    act_abbr="CEDH",
    act_title="Convention de sauvegarde des droits de l'homme et des "
    "libertés fondamentales",
    lang="fr",
    version_date="2022-09-16",
    article="5",
    heading="Droit à la liberté et à la sûreté",
    text=(
        "1 Toute personne a droit à la liberté et à la sûreté. Nul ne peut "
        "être privé de sa liberté, sauf dans les cas suivants et selon les "
        "voies légales: a. s'il est détenu régulièrement après condamnation "
        "par un tribunal compétent; b. s'il a fait l'objet d'une arrestation "
        "ou d'une détention régulières pour insoumission à une ordonnance "
        "rendue, conformément à la loi, par un tribunal ou en vue de "
        "garantir l'exécution d'une obligation prescrite par la loi; c. s'il "
        "a été arrêté et détenu en vue d'être conduit devant l'autorité "
        "judiciaire compétente, lorsqu'il y a des raisons plausibles de "
        "soupçonner qu'il a commis une infraction ou qu'il y a des motifs "
        "raisonnables de croire à la nécessité de l'empêcher de commettre une "
        "infraction ou de s'enfuir après l'accomplissement de celle-ci; "
        "d. s'il s'agit de la détention régulière d'un mineur, décidée pour "
        "son éducation surveillée ou de sa détention régulière, afin de le "
        "traduire devant l'autorité compétente; e. s'il s'agit de la "
        "détention régulière d'une personne susceptible de propager une "
        "maladie contagieuse, d'un aliéné, d'un alcoolique, d'un toxicomane "
        "ou d'un vagabond; f. s'il s'agit de l'arrestation ou de la détention "
        "régulières d'une personne pour l'empêcher de pénétrer "
        "irrégulièrement dans le territoire, ou contre laquelle une procédure "
        "d'expulsion ou d'extradition est en cours.\n"
        "2 Toute personne arrêtée doit être informée, dans le plus court "
        "délai et dans une langue qu'elle comprend, des raisons de son "
        "arrestation et de toute accusation portée contre elle.\n"
        "3 Toute personne arrêtée ou détenue, dans les conditions prévues au "
        "par. 1.c du présent article, doit être aussitôt traduite devant un "
        "juge ou un autre magistrat habilité par la loi à exercer des "
        "fonctions judiciaires et a le droit d'être jugée dans un délai "
        "raisonnable, ou libérée pendant la procédure. La mise en liberté "
        "peut être subordonnée à une garantie assurant la comparution de "
        "l'intéressé à l'audience.\n"
        "4 Toute personne privée de sa liberté par arrestation ou détention a "
        "le droit d'introduire un recours devant un tribunal, afin qu'il "
        "statue à bref délai sur la légalité de sa détention et ordonne sa "
        "libération si la détention est illégale.\n"
        "5 Toute personne victime d'une arrestation ou d'une détention dans "
        "des conditions contraires aux dispositions de cet article a droit à "
        "réparation."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/1974/2151_2151_2151/fr#art_5",
    paragraphs=tuple(
        StatuteParagraph(str(n), f"paragraphe {n}") for n in range(1, 6)
    ),
)
ART_100_LTF = StatuteArticle(
    sr="173.110",
    act_abbr="LTF",
    act_title="Loi sur le Tribunal fédéral",
    lang="fr",
    version_date="2026-04-01",
    article="100",
    heading="Recours contre une décision",
    text=(
        "1 Le recours contre une décision doit être déposé devant le Tribunal "
        "fédéral dans les 30 jours qui suivent la notification de "
        "l'expédition complète.\n"
        "2 Le délai de recours est de dix jours contre: a. les décisions "
        "d'une autorité cantonale de surveillance en matière de poursuite "
        "pour dettes et de faillite; b. les décisions en matière d'entraide "
        "pénale internationale et d'assistance administrative internationale "
        "en matière fiscale; c. les décisions portant sur le retour d'un "
        "enfant fondées sur la Convention européenne du 20 mai 1980 sur la "
        "reconnaissance et l'exécution des décisions en matière de garde des "
        "enfants et le rétablissement de la garde des enfants ou sur la "
        "Convention du 25 octobre 1980 sur les aspects civils de "
        "l'enlèvement international d'enfants. d. les décisions du Tribunal "
        "fédéral des brevets concernant l'octroi d'une licence visée à "
        "l'art. 40d de la loi du 25 juin 1954 sur les brevets.\n"
        "3 Le délai de recours est de cinq jours contre: a. les décisions "
        "d'une autorité cantonale de surveillance en matière de poursuite "
        "pour effets de change; b. les décisions d'un gouvernement cantonal "
        "sur recours concernant des votations fédérales.\n"
        "4 Le délai de recours est de trois jours contre les décisions d'un "
        "gouvernement cantonal sur recours touchant aux élections au Conseil "
        "national.\n"
        "5 En matière de recours pour conflit de compétence entre deux "
        "cantons, le délai de recours commence à courir au plus tard le jour "
        "où chaque canton a pris une décision pouvant faire l'objet d'un "
        "recours devant le Tribunal fédéral.\n"
        "7 Le recours pour déni de justice ou retard injustifié peut être "
        "formé en tout temps."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2006/218/fr#art_100",
    paragraphs=tuple(
        StatuteParagraph(n, f"alinéa {n}")
        for n in ("1", "2", "3", "4", "5", "7")
    ),
)
ART_46_LTF = StatuteArticle(
    sr="173.110",
    act_abbr="LTF",
    act_title="Loi sur le Tribunal fédéral",
    lang="fr",
    version_date="2026-04-01",
    article="46",
    heading="Suspension",
    text=(
        "1 Les délais fixés en jours par la loi ou par le juge ne courent "
        "pas: a. du septième jour avant Pâques au septième jour après Pâques "
        "inclus; b. du 15 juillet au 15 août inclus; c. du 18 décembre au "
        "2 janvier inclus.\n"
        "2 L'al. 1 ne s'applique pas: a. aux procédures concernant l'octroi "
        "de l'effet suspensif ou d'autres mesures provisionnelles; b. à la "
        "poursuite pour effets de change; c. aux questions relatives aux "
        "droits politiques (art. 82, let. c); d. à l'entraide pénale "
        "internationale ni à l'assistance administrative internationale en "
        "matière fiscale; e. aux marchés publics."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2006/218/fr#art_46",
    paragraphs=(
        StatuteParagraph("1", "Les délais fixés en jours"),
        StatuteParagraph("2", "L'al. 1 ne s'applique pas"),
    ),
)

ALL_ARTICLES = (
    ART_429,
    ART_430,
    ART_431,
    ART_396,
    ART_89,
    ART_51,
    ART_5_CEDH,
    ART_100_LTF,
    ART_46_LTF,
)

ACT_ALIASES = {
    "CPP": "CPP",
    "StPO": "CPP",
    "CP": "CP",
    "StGB": "CP",
    "CEDH": "CEDH",
    "EMRK": "CEDH",
    "LTF": "LTF",
    "BGG": "LTF",
}


class FakeStatutes:
    """In-memory statute index (French only) with alias lookup.

    A cantonal article answers its number (the rsGE number, ``BE 161.1``)
    and its abbreviation with the canton (``GSOG/BE``), like the cantonal
    stores, and is searched only for its canton's forum.
    """

    def __init__(
        self,
        articles: Sequence[StatuteArticle],
        *,
        fail: bool = False,
    ) -> None:
        self.articles = list(articles)
        self.fail = fail
        self.get_calls: list[tuple[str, str, str]] = []
        self.search_calls: list[tuple[str, str]] = []
        self.search_cantons: list[str] = []

    def get(
        self, act: str, article: str, *, lang: str
    ) -> StatuteArticle | None:
        self.get_calls.append((act, article, lang))
        if self.fail:
            raise ConnectionError("statute index unavailable")
        canonical = ACT_ALIASES.get(act, act)
        matches = [
            stored
            for stored in self.articles
            if (
                act in (stored.sr, f"{stored.act_abbr}/{stored.canton}")
                if stored.canton
                else ACT_ALIASES.get(stored.act_abbr, stored.act_abbr)
                == canonical
            )
            and stored.article == article
        ]
        # Like lr_fedlex: the requested language first, then any other.
        matches.sort(key=lambda stored: stored.lang != lang)
        return matches[0] if matches else None

    def search(
        self, query: str, *, lang: str, size: int = 10, canton: str = ""
    ) -> list[StatuteArticle]:
        self.search_calls.append((query, lang))
        self.search_cantons.append(canton)
        if self.fail:
            raise ConnectionError("statute index unavailable")
        words = [w for w in re.findall(r"\w+", _fold(query)) if len(w) >= 5]
        scored = []
        for stored in self.articles:
            if stored.lang != lang or stored.canton not in ("", canton):
                continue
            score = sum(_fold(stored.text).count(word) for word in words)
            if score:
                scored.append((score, stored))
        scored.sort(key=lambda pair: -pair[0])
        return [stored for _, stored in scored[:size]]


# LLM ------------------------------------------------------------------------


Responder = Callable[[str, str], dict[str, Any]]


def no_queries(system: str, user: str) -> dict[str, Any]:
    """The search after reading's reply when it has no query to add."""
    return {"issues": []}


def keep_all(system: str, user: str) -> dict[str, Any]:
    """The grounding pass's reply when it leaves every sentence as it is."""
    return {"sentences": []}


@dataclass(slots=True)
class FakeLLM:
    """Chat model that answers by stage, recognised from the system prompt.

    Each stage maps to a responder ``(system, user) -> dict``; a responder may
    raise to simulate failures. Calls are recorded as ``(stage, system,
    user)``. The search after reading writes no query unless a test gives
    it a responder.
    """

    planning: Responder
    reading: Responder
    writing: Responder
    after_reading: Responder = no_queries
    grounding: Responder = keep_all
    calls: list[tuple[str, str, str]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @staticmethod
    def stage_of(system: str) -> str:
        if PLANNING_MARK in system:
            return "planning"
        if READING_MARK in system:
            return "reading"
        if WRITING_MARK in system:
            return "writing"
        if AFTER_READING_MARK in system:
            return "after_reading"
        if GROUNDING_MARK in system:
            return "grounding"
        raise AssertionError("unknown prompt")

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        stage = self.stage_of(system)
        with self.lock:
            self.calls.append((stage, system, user))
        responder = getattr(self, stage)
        return responder(system, user)

    def complete_text(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> str:
        raise AssertionError("the engine only asks for JSON")

    def stage_calls(self, stage: str) -> list[tuple[str, str, str]]:
        return [call for call in self.calls if call[0] == stage]


def plan_response() -> dict[str, Any]:
    """A planner reply for :data:`QUESTION`."""
    return {
        "language": "fr",
        "title": "Indemnisation après 4,5 mois de détention provisoire",
        "facts": "La cliente, qui exerce la prostitution, a passé 4,5 mois "
        "en détention avant jugement (« détention préventive »).",
        "terminology": [
            "« détention préventive » → « détention provisoire » ou "
            "« détention pour des motifs de sûreté »"
        ],
        "assumptions": [
            "La détention a été ordonnée dans une procédure pénale suisse."
        ],
        "missing_facts": [
            "Issue de la procédure (acquittement, classement, condamnation) : "
            "elle détermine le droit à une indemnité",
            "Revenus de la cliente et moyens de les prouver",
        ],
        "scenarios": [
            {"id": "A", "condition": "Acquittement ou classement"},
            {
                "id": "B",
                "condition": "Condamnation à une peine au moins égale à la "
                "détention subie",
            },
            {
                "id": "C",
                "condition": "Condamnation à une peine plus courte que la "
                "détention subie",
            },
        ],
        "issues": [
            {
                "question": "Droit à une réparation du tort moral pour la "
                "détention subie",
                "legal_bases": [
                    {
                        "reference": "art. 429 al. 1 let. c CPP",
                        "why": "Base de la réparation du tort moral.",
                    },
                    {
                        "reference": "art. 431 al. 2 CPP",
                        "why": "Détention excessive.",
                    },
                    {
                        "reference": "art. 5 par. 5 CEDH",
                        "why": "Droit conventionnel à réparation.",
                    },
                    {
                        "reference": "art. 51 CP",
                        "why": "Imputation en cas de condamnation.",
                    },
                ],
                "queries": {
                    "fr": [
                        "429 CPP tort moral détention provisoire injustifiée",
                        "montant journalier tort moral détention",
                    ],
                    "de": ["429 StPO Genugtuung Untersuchungshaft pro Tag"],
                    "it": ["429 CPP riparazione torto morale carcerazione"],
                },
                "adverse_queries": {
                    "fr": ["430 CPP réduction indemnité faute prévenu"],
                },
                "echr_queries": {
                    "en": ["Switzerland Article 5 § 5 compensation detention"],
                    "fr": ["Suisse article 5 § 5 réparation détention"],
                },
            },
            {
                "question": "Indemnisation de la perte de gain d'une "
                "activité de prostitution",
                "legal_bases": [
                    {
                        "reference": "art. 429 al. 1 let. b CPP",
                        "why": "Dommage économique.",
                    },
                    {
                        "reference": "art. 999 CPP",
                        "why": "Disposition inexistante (test).",
                    },
                ],
                "queries": {
                    "fr": ["429 CPP perte de gain prostitution revenus"],
                },
                "adverse_queries": {
                    "fr": ["preuve dommage économique rejetée"],
                },
            },
            {
                "question": "Réduction ou refus de l'indemnité ; voies de "
                "droit et délais",
                "legal_bases": [
                    {
                        "reference": "art. 430 al. 1 let. a CPP",
                        "why": "Faute du prévenu.",
                    },
                    {
                        "reference": "art. 396 al. 1 CPP",
                        "why": "Délai de recours.",
                    },
                    {
                        "reference": "art. 89 al. 2 CPP",
                        "why": "Pas de féries en procédure pénale.",
                    },
                    {
                        "reference": "art. 100 al. 1 LTF",
                        "why": "Délai du recours au Tribunal fédéral.",
                    },
                    {
                        "reference": "art. 46 LTF",
                        "why": "Féries devant le Tribunal fédéral.",
                    },
                ],
                "queries": {"fr": ["réduction refus indemnité faute"]},
            },
        ],
        "regime_changes": [{"act": "CPP", "since": "2011-01-01"}],
        "procedure": ["Requête d'indemnisation devant l'autorité pénale"],
        "evidence": ["Relevés bancaires, témoignages sur les revenus"],
    }


def _ids(user: str) -> dict[str, str]:
    """Map each source label of the writing brief to its id."""
    found: dict[str, str] = {}
    for match in re.finditer(r"^\[([LS]\d+)\] (.+)$", user, re.MULTILINE):
        found[match.group(2)] = match.group(1)
    return found


def id_for(user: str, needle: str) -> str:
    """Return the id whose brief line contains ``needle``."""
    for label, source_id in _ids(user).items():
        if needle in label:
            return source_id
    raise AssertionError(f"{needle!r} not in the brief")


ATF_QUOTE = (
    "un montant de 200 fr. par jour en cas de détention injustifiée de "
    "courte durée constitue une indemnité appropriée"
)

READINGS: dict[str, dict[str, Any]] = {
    "ATF 143 IV 339": {
        "relevance_level": "high",
        "stance": "favourable",
        "issues": ["I1"],
        "holding": "Un montant de 200 fr. par jour constitue en règle "
        "générale une indemnité appropriée pour une détention injustifiée de "
        "courte durée ; il est réduit lorsque la détention dure plusieurs "
        "mois.",
        "relevance": "Fixe le taux journalier de référence (I1).",
        "quote": ATF_QUOTE,
        "points": [
            {
                "rule": "Le taux journalier n'est qu'un ordre de grandeur, "
                "corrigé selon les particularités du cas.",
                "quote": "Le taux journalier n'est qu'un critère qui permet "
                "de déterminer un ordre de grandeur pour le tort moral.",
            },
            {
                "rule": "Pour une détention de plusieurs mois, le montant "
                "journalier est en règle générale réduit.",
                "quote": "lorsque la durée de détention est de plusieurs "
                "mois, convient-il en règle générale de réduire le montant "
                "journalier de l'indemnité",
            },
            {
                "rule": "Une privation de liberté de plus de trois heures "
                "peut donner lieu à indemnisation.",
                "quote": "une appréhension, suivie d'une arrestation, qui "
                "s'étendent sur une durée totalisant plus de trois heures, "
                "constituent une atteinte à la liberté qui peut donner lieu à "
                "indemnisation",
            },
        ],
        "cited": [
            "arrêt 6B_909/2015 du 22 juin 2016 consid. 2.2.1",
            "ATF 113 Ib 155 consid. 3b",
        ],
        "amounts": [
            {
                "amount": 200,
                "currency": "CHF",
                "unit": "per_day",
                "days": None,
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "tort moral pour une détention injustifiée de "
                "courte durée",
            }
        ],
    },
    "6B_9001/2099": {
        "relevance_level": "high",
        "stance": "adverse",
        "issues": ["I3"],
        "holding": "La réparation peut être réduite de moitié lorsque la "
        "prévenue a rendu plus difficile la conduite de la procédure.",
        "relevance": "Motif de réduction invoqué par l'État (I3).",
        "quote": "C'est sans arbitraire que l'autorité cantonale a réduit de "
        "moitié la réparation du tort moral",
        "cited": ["ATF 143 IV 339 consid. 3.1"],
        "amounts": [
            {
                "amount": 50,
                "currency": "",
                "unit": "percent",
                "basis": "art. 430 al. 1 let. a CPP",
                "context": "réduction du tort moral pour faute",
            }
        ],
    },
    "6B_9002/2099": {
        "relevance_level": "medium",
        "stance": "favourable",
        "issues": ["I1"],
        "holding": "Genugtuung de Fr. 200.-- par jour pour une détention "
        "de courte durée.",
        "relevance": "Confirme le taux de référence en allemand (I1).",
        "quote": "Bei Untersuchungshaft von kurzer Dauer erachtet das "
        "Bundesgericht eine Genugtuung von Fr. 200.-- pro Tag als angemessen",
        "cited": ["BGE 143 IV 339 E. 3.1"],
        "amounts": [
            {
                "amount": 200,
                "currency": "CHF",
                "unit": "per_day",
                "basis": "Art. 429 Abs. 1 lit. c StPO",
                "context": "Genugtuung, détention de courte durée",
            }
        ],
    },
    "ACPR/9001/2099": {
        "relevance_level": "high",
        "stance": "mixed",
        "issues": ["I1", "I2"],
        "holding": "Tort moral de 200 fr. par jour alloué ; perte de gain "
        "d'une prostituée rejetée faute de preuve des revenus.",
        "relevance": "Cas très proche : preuve des revenus de la "
        "prostitution (I2).",
        "quote": "Elle n'a toutefois produit aucune pièce établissant les "
        "revenus tirés de son activité de prostitution",
        "points": [
            {
                "rule": "Sans pièce sur les revenus, la perte de gain est "
                "rejetée.",
                "quote": "Faute de preuve du dommage économique, sa "
                "prétention fondée sur l'art. 429 al. 1 let. b CPP doit être "
                "rejetée.",
            },
            {
                "rule": "Règle inventée par le modèle.",
                "quote": "La Chambre alloue toujours le double du tarif "
                "fédéral aux personnes détenues",
            },
        ],
        "cited": ["ATF 143 IV 339 consid. 3.1", "ATF 146 IV 231"],
        "amounts": [
            {
                "amount": 14000,
                "currency": "CHF",
                "unit": "total",
                "days": 70,
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "tort moral pour 70 jours de détention",
            },
            {
                "amount": 900,
                "currency": "CHF",
                "unit": "per_day",
                "context": "tort moral (montant inventé par le modèle)",
            },
        ],
    },
    "CREP 2099/9001": {
        "relevance_level": "medium",
        "stance": "adverse",
        "issues": ["I1"],
        "holding": "Pour 150 jours de détention, 100 fr. par jour.",
        "relevance": "Taux réduit pour une détention de plusieurs mois (I1).",
        "pinpoint": "consid. 9.9",
        "quote": "Le Tribunal cantonal a toujours accordé mille francs par "
        "jour à toute personne détenue",
        "cited": ["ATF 143 IV 339 consid. 3.1"],
        "amounts": [
            {
                "amount": 100,
                "currency": "CHF",
                "unit": "per_day",
                "days": 150,
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "tort moral pour une détention de longue durée",
            },
            {
                "amount": 15000,
                "currency": "CHF",
                "unit": "total",
                "days": 150,
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "tort moral pour 150 jours de détention",
            },
        ],
    },
    "A.B. v. Switzerland": {
        "relevance_level": "low",
        "stance": "neutral",
        "issues": ["I1"],
        "holding": "L'art. 5 § 5 CEDH suppose une violation d'un autre "
        "paragraphe de l'art. 5.",
        "relevance": "Portée limitée du droit conventionnel (I1).",
        "quote": "The right to compensation set forth in paragraph 5 "
        "presupposes that a violation of one of its other paragraphs has "
        "been established.",
        "amounts": [],
    },
    "4A_9003/2099": {
        "relevance_level": "none",
        "stance": "neutral",
        "issues": [],
        "holding": "Droit du bail, sans rapport.",
        "relevance": "",
        "quote": "",
        "amounts": [],
    },
}


def reading_response(system: str, user: str) -> dict[str, Any]:
    """Answer the reading prompt of the decision named in ``user``."""
    for citation, reply in READINGS.items():
        if f"Citation: {citation}" in user:
            return reply
    raise AssertionError("unexpected decision")


def writing_response(system: str, user: str) -> dict[str, Any]:
    """A memo citing the brief's ids, with deliberate defects to catch."""
    atf = id_for(user, "ATF 143 IV 339")
    fault = id_for(user, "6B_9001/2099")
    geneva = id_for(user, "ACPR/9001/2099")
    art429 = id_for(user, "Art. 429 al. 1 CPP")
    art430 = id_for(user, "Art. 430 al. 1 let. a CPP")
    art396 = id_for(user, "Art. 396 al. 1 CPP")
    art89 = id_for(user, "Art. 89 al. 2 CPP")
    art51 = id_for(user, "Art. 51 CP")
    return {
        "title": "Indemnisation après 4,5 mois de détention provisoire",
        "short_answer": (
            f"La cliente peut prétendre à une réparation du tort moral si "
            f"la procédure s'est terminée par un acquittement ou un "
            f"classement [{art429}]. Le Tribunal fédéral retient en règle "
            f"générale 200 fr. par jour pour une détention de courte durée "
            f"[{atf}]. Le montant journalier est souvent réduit pour une "
            f"détention de plusieurs mois [S99]. La perte de gain liée à la "
            f"prostitution sera très difficile à faire admettre sans pièces "
            f"justificatives."
        ),
        "assessment": {
            "scenarios": [
                {
                    "id": "A",
                    "condition": "Acquittement ou classement",
                    "outcome": f"Réparation du tort moral [{art429}] : "
                    f"estimation 135 \N{MULTIPLICATION SIGN} 200 = CHF 27'000 [{atf}], à réduire "
                    f"pour une détention de plusieurs mois [{atf}].",
                    "amount_range": "CHF 13'500 \N{EN DASH} 27'000",
                    "citations": [art429, atf],
                },
                {
                    "id": "B",
                    "condition": "Condamnation à une peine au moins égale à "
                    "la détention subie",
                    "outcome": f"La détention est imputée sur la peine "
                    f"[{art51}].",
                    "amount_range": "",
                    "citations": [art51],
                },
                {
                    "id": "C",
                    "condition": "",
                    "outcome": "",
                    "amount_range": "",
                    "citations": [],
                },
            ],
            "chances": {
                "rating": "excellent",
                "reason": "Les revenus de la cliente ne sont pas documentés.",
            },
            "confidence": {
                "level": "high",
                "reason": "Taux journalier confirmé par le Tribunal fédéral.",
            },
            "next_action": {
                "action": "Recours en matière pénale au Tribunal fédéral",
                "deadline": f"30 jours dès la notification de l'expédition "
                f"complète [{art429}]",
                "citations": [art429],
            },
        },
        "next_steps": [
            {
                "action": "Recours contre la décision sur l'indemnité",
                "deadline": f"10 jours [{art396}]",
                "trigger": "",
                "authority": "Chambre pénale de recours",
                "citations": [art396],
            },
            {
                "action": "Chiffrer et déposer la demande d'indemnisation",
                "deadline": "avant la clôture de l'instruction",
                "trigger": "avis de prochaine clôture",
                "authority": "Ministère public",
                "forfeiture": True,
                "citations": [art429],
            },
        ],
        "facts": {
            # A time limit in the facts is told, not one to observe.
            "summary": "Détention provisoire de 4,5 mois, au-delà du délai "
            "fixé à la détention.",
            "assumptions": ["Classement de la procédure."],
            "missing_facts": ["Revenus effectifs de la cliente."],
        },
        "issues": [
            {
                "id": "I1",
                "question": "Droit au tort moral",
                "analysis": (
                    f"Selon l'ATF 143 IV 339 consid. 3.1 [{atf}], "
                    f"« {ATF_QUOTE} » [{atf}]. Pour 4,5 mois, soit "
                    f"135 jours, l'estimation est de 135 \N{MULTIPLICATION SIGN} 200 = CHF 27'000 "
                    f"[{atf}]. L'ATF 113 Ib 155 consid. 3b, cité in [{atf}], "
                    f"est la référence historique de cette réduction. Le "
                    f"Tribunal fédéral a jugé que « les personnes détenues "
                    f"à tort reçoivent toujours mille francs par jour sans "
                    f"autre examen » [{atf}]."
                ),
                "conclusion": "Droit probable à une réparation.",
                "confidence": "high",
                "citations": [art429, atf],
            },
            {
                "id": "I2",
                "question": "Perte de gain",
                "analysis": (
                    f"La Chambre pénale de recours a rejeté une demande "
                    f"identique faute de pièces [{geneva}]. L'ATF 141 IV 236 "
                    f"consid. 3.3, cité in [{geneva}], confirme ce principe."
                ),
                "conclusion": "Prétention fragile sans preuves.",
                "confidence": "medium",
                "citations": [geneva],
            },
            {
                "id": "I3",
                "question": "Réduction",
                "analysis": (
                    f"Une réduction de moitié est possible en cas de faute "
                    f"[{art430}, {fault}]."
                ),
                "conclusion": "Risque de réduction.",
                "confidence": "medium",
                "citations": [art430, fault, "S42"],
            },
        ],
        "amounts": {
            "summary": f"Les tribunaux allouent de 100 à 200 fr. par jour "
            f"[{atf}].",
            "calculation": {
                "text": f"135 jours \N{MULTIPLICATION SIGN} CHF 200 "
                f"= CHF 27'000 [{atf}].",
                "components": [
                    {
                        "label": "Tort moral",
                        "quantity": 135,
                        "unit": "day",
                        "rate": {"amount": 200, "citations": [atf]},
                        "low": 27000,
                        "high": 28000,
                        "citations": [atf],
                    }
                ],
                "low": 27000,
                "high": 28000,
                "interest": "5 % dès la date moyenne de la détention",
                "citations": [atf],
            },
            "items": [
                {
                    "label": "Tort moral",
                    "value": "CHF 200 par jour",
                    "days": None,
                    "basis": "art. 429 al. 1 let. c CPP",
                    "citations": [atf],
                },
                {
                    "label": "Tort moral (montant non sourcé)",
                    "value": "CHF 750 par jour",
                    "days": 135,
                    "basis": "",
                    "citations": [],
                },
            ],
        },
        "arguments": {
            "for": [
                {
                    "text": "Le taux de référence est de 200 fr. par jour.",
                    "citations": [atf],
                }
            ],
            "against": [
                {
                    "text": f"La faute de la cliente peut justifier une "
                    f"réduction [{fault}].",
                    "citations": [],
                },
                {
                    "text": "L'État contestera toute perte de gain non "
                    "déclarée fiscalement.",
                    "citations": [],
                },
            ],
        },
        "procedure": [
            {
                "step": "Recours contre la décision sur l'indemnité",
                "details": "Recours écrit et motivé.",
                "deadline": f"10 jours [{art396}], sans féries [{art89}]",
                "trigger": "notification de la décision",
                "authority": "Chambre pénale de recours",
                "citations": [art396, art89],
            },
            {
                "step": "Requête au Tribunal fédéral",
                "details": "Recours en matière pénale.",
                "deadline": "30 jours",
                "citations": [],
            },
        ],
        "court_preparation": {
            "checklist": ["Chiffrer les prétentions"],
            "evidence": ["Relevés bancaires"],
            "client_questions": ["Quels étaient vos revenus mensuels ?"],
            "pleading_outline": ["Principe", "Quotité", "Réduction"],
        },
        "draft": {
            "title": "Requête en indemnisation (art. 429 ss CPP)",
            "outline": [
                f"1. Conclusions : CHF 27'000 à titre de réparation du tort "
                f"moral, soit 135 \N{MULTIPLICATION SIGN} 200 [{art429}] [{atf}].",
                "2. Faits : détention de 135 jours.",
                f"3. Droit : ATF 143 IV 339 consid. 3.1 [{atf}].",
            ],
        },
        "conclusions": [
            f"Allouer à la requérante CHF 27'000 à titre de réparation du "
            f"tort moral [{atf}]."
        ],
        "risks": ["Réduction pour faute"],
        "gaps": ["Tarif cantonal des avocats non vérifié."],
        "follow_up_questions": ["Comment prouver des revenus non déclarés ?"],
    }


def without_families(added: Sequence[str], language: str) -> list[str]:
    """``added`` without the articles of the procedure families
    (:data:`lr_research.procedure.FAMILIES`), which every plan of a branch
    of law gets: what a test of one area's own supplement checks."""
    from lr_research.procedure import FAMILIES, _reference

    family = {
        _reference(act, article, "", language)
        for item in FAMILIES.values()
        for act, article in (
            *item.provisions,
            *(item.cantonal_provisions or ()),
        )
    }
    return [reference for reference in added if reference not in family]
