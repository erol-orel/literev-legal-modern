"""Fake ports and a realistic French corpus for the research engine tests.

The decisions below are test fixtures modelled on real Swiss practice on
compensation for unjustified pre-trial detention (art. 429 ss CPP). The
Federal Supreme Court benchmark is ATF 143 IV 339 consid. 3.1 (200 fr. per
day for a short unjustified detention); the other decisions, their numbers
and their wording are invented for the tests.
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


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# Case law -------------------------------------------------------------------

ATF_TEXT = """\
Arrêt du Tribunal fédéral du 24 juillet 2017, cause A. contre Ministère public.

Faits :
A. Le recourant a été placé en détention provisoire durant 22 jours avant
d'être acquitté. Il a réclamé une réparation de son tort moral.

Considérant en droit :
3.
3.1 Selon l'art. 429 al. 1 let. c CPP, le prévenu acquitté a droit à une
réparation du tort moral subi en raison d'une atteinte particulièrement grave
à sa personnalité, notamment en cas de privation de liberté. En règle
générale, un montant de 200 fr. par jour en cas de détention injustifiée de
courte durée constitue une indemnité appropriée, dans la mesure où il
n'existe pas de circonstances particulières qui pourraient fonder le
versement d'un montant inférieur ou supérieur.
3.2 Le taux journalier n'est qu'un critère qui permet de fixer, dans un
premier temps, le montant de l'indemnité ; il doit ensuite être adapté aux
circonstances du cas d'espèce. Lorsque la détention s'est prolongée, il
convient en principe de réduire le montant journalier.

Par ces motifs, le Tribunal fédéral prononce :
1. Le recours est admis.
2. Le canton versera au recourant une indemnité de 4'400 fr. à titre de
réparation du tort moral.
"""

BGER_FAULT_TEXT = """\
Arrêt du 3 mars 2021 (6B_1001/2020), Cour de droit pénal.

Considérant en droit :
2.1 Selon l'art. 430 al. 1 let. a CPP, l'autorité pénale peut réduire ou
refuser l'indemnité ou la réparation du tort moral lorsque le prévenu a
provoqué illicitement et fautivement l'ouverture de la procédure ou a rendu
plus difficile la conduite de celle-ci.
2.3 En l'espèce, la recourante a menti sur son emploi du temps et a ainsi
rendu plus difficile la conduite de l'enquête. C'est sans arbitraire que
l'autorité cantonale a réduit de moitié la réparation du tort moral, soit
50 % du montant de 200 fr. par jour retenu en première instance.

Par ces motifs : le recours est rejeté.
"""

BGER_DE_TEXT = """\
Urteil vom 12. Mai 2019 (6B_777/2018), Strafrechtliche Abteilung.

Erwägungen:
4.1 Nach Art. 429 Abs. 1 lit. c StPO hat die beschuldigte Person bei einem
Freispruch Anspruch auf Genugtuung für besonders schwere Verletzungen ihrer
persönlichen Verhältnisse, insbesondere bei Freiheitsentzug. Bei
Untersuchungshaft von kurzer Dauer erachtet das Bundesgericht eine
Genugtuung von Fr. 200.-- pro Tag als angemessen.
4.2 Bei längerer Haft ist der Tagessatz in der Regel zu senken.
"""

GE_TEXT = """\
ACPR/123/2021 — Chambre pénale de recours de la Cour de justice.

En fait :
La recourante, qui exerce la prostitution, a été détenue provisoirement
pendant 70 jours avant le classement de la procédure.

En droit :
4. La recourante réclame une indemnité pour perte de gain. Elle n'a toutefois
produit aucune pièce établissant les revenus tirés de son activité de
prostitution, ni déclaration fiscale, ni relevé bancaire. Faute de preuve du
dommage économique, sa prétention fondée sur l'art. 429 al. 1 let. b CPP doit
être rejetée.
5. S'agissant du tort moral, la Chambre fixe la réparation à 200 fr. par jour
de détention, soit 14'000 fr. pour 70 jours.

PAR CES MOTIFS, LA COUR : alloue à la recourante 14'000 fr. à titre de
réparation du tort moral ; rejette la demande d'indemnité pour perte de gain.
"""

VD_TEXT = """\
Arrêt de la Chambre des recours pénale du Tribunal cantonal vaudois.

En droit :
3. Pour une détention provisoire de plusieurs mois, la jurisprudence admet de
réduire le montant journalier de la réparation du tort moral. En l'espèce,
pour 150 jours de détention injustifiée, une indemnité de 100 fr. par jour,
soit 15'000 fr., apparaît adéquate.
"""

ECHR_TEXT = """\
CASE OF A.B. v. SWITZERLAND (Application no. 00000/19) — fixture judgment.

THE LAW
45. The Court reiterates that Article 5 § 5 of the Convention is complied
with where it is possible to apply for compensation in respect of a
deprivation of liberty effected in conditions contrary to paragraphs 1, 2,
3 or 4. The right to compensation set forth in paragraph 5 presupposes that
a violation of one of its other paragraphs has been established.
"""

TENANCY_TEXT = """\
Arrêt du Tribunal fédéral 4A_555/2020 — droit du bail.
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


def french_corpus() -> list[StoredDecision]:
    """The realistic corpus used by the end-to-end tests."""
    return [
        StoredDecision(
            _hit(
                "atf",
                "ATF_143_IV_339",
                court="Tribunal fédéral",
                level="federal",
                citation="ATF 143 IV 339",
                date="2017-07-24",
                language="fr",
                title="Indemnité pour détention injustifiée",
                summary="Réparation du tort moral pour détention provisoire "
                "injustifiée ; montant journalier.",
            ),
            ATF_TEXT,
        ),
        StoredDecision(
            _hit(
                "bundesgericht",
                "CH_BGer_6B_1001_2020",
                court="Tribunal fédéral",
                level="federal",
                citation="6B_1001/2020",
                date="2021-03-03",
                language="fr",
                title="Réduction de l'indemnité pour faute",
            ),
            BGER_FAULT_TEXT,
        ),
        StoredDecision(
            _hit(
                "bundesgericht",
                "CH_BGer_6B_777_2018",
                court="Bundesgericht",
                level="federal",
                citation="6B_777/2018",
                date="2019-05-12",
                language="de",
                title="Genugtuung für Untersuchungshaft",
            ),
            BGER_DE_TEXT,
        ),
        StoredDecision(
            _hit(
                "chambre_penale",
                "ACPR_123_2021",
                court="Chambre pénale de recours (GE)",
                level="cantonal",
                citation="ACPR/123/2021",
                date="2021-02-10",
                language="fr",
                title="Indemnisation, prostitution, perte de gain",
            ),
            GE_TEXT,
        ),
        StoredDecision(
            _hit(
                "vd_tc",
                "VD_CREP_2020_456",
                court="Tribunal cantonal (VD)",
                level="cantonal",
                citation="CREP 2020/456",
                date="2020-09-01",
                language="fr",
                title="Détention de longue durée, montant journalier réduit",
            ),
            VD_TEXT,
        ),
        StoredDecision(
            _hit(
                "echr",
                "001-000000",
                court="European Court of Human Rights",
                level="international",
                citation="A.B. v. Switzerland, no. 00000/19",
                date="2021-01-12",
                language="en",
                title="Article 5 § 5 compensation",
            ),
            ECHR_TEXT,
        ),
        StoredDecision(
            _hit(
                "bundesgericht",
                "CH_BGer_4A_555_2020",
                court="Tribunal fédéral",
                level="federal",
                citation="4A_555/2020",
                date="2020-11-30",
                language="fr",
                title="Bail, indemnité pour occupation illicite",
            ),
            TENANCY_TEXT,
        ),
    ]


class FakeCaseLaw:
    """In-memory case-law search: hits when a query word is in the text."""

    def __init__(
        self,
        decisions: list[StoredDecision],
        *,
        failing_queries: Sequence[str] = (),
        fail_all: bool = False,
        unavailable_texts: Sequence[str] = (),
        passages: bool = False,
    ) -> None:
        self.decisions = decisions
        self.failing_queries = set(failing_queries)
        self.fail_all = fail_all
        self.unavailable_texts = set(unavailable_texts)
        self.with_passages = passages
        self.calls: list[
            tuple[str, tuple[str, ...], tuple[str, ...] | None]
        ] = []
        self.fetched: list[str] = []
        self._lock = threading.Lock()

    def search(
        self,
        query: str,
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
    ) -> list[CaseLawHit]:
        with self._lock:
            self.calls.append(
                (
                    query,
                    tuple(languages),
                    tuple(sources) if sources is not None else None,
                )
            )
        if self.fail_all or query in self.failing_queries:
            raise ConnectionError("elasticsearch unavailable")
        words = [w for w in re.findall(r"\w+", _fold(query)) if len(w) >= 4]
        hits: list[CaseLawHit] = []
        for stored in self.decisions:
            hit = stored.hit
            if languages and hit.language not in languages:
                continue
            if sources is not None and hit.source not in sources:
                continue
            folded = _fold(stored.text + " " + hit.title)
            score = sum(folded.count(word) for word in words)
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


# Statutes -------------------------------------------------------------------

ART_429 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    article="429",
    heading="Prétentions",
    text=(
        "1 Si le prévenu est acquitté totalement ou en partie ou s'il "
        "bénéficie d'une ordonnance de classement, il a droit à:\n"
        "a. une indemnité pour les dépenses occasionnées par l'exercice "
        "raisonnable de ses droits de procédure;\n"
        "b. une indemnité pour le dommage économique résultant de sa "
        "participation obligatoire à la procédure pénale;\n"
        "c. une réparation du tort moral subi en raison d'une atteinte "
        "particulièrement grave à sa personnalité, notamment en cas de "
        "privation de liberté.\n"
        "2 L'autorité pénale examine d'office les prétentions du prévenu. "
        "Elle peut enjoindre à celui-ci de les chiffrer et de les justifier."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
    paragraphs=(
        StatuteParagraph(
            "1",
            "Si le prévenu est acquitté…",
            (
                ("a", "dépenses"),
                ("b", "dommage économique"),
                ("c", "tort moral"),
            ),
        ),
        StatuteParagraph("2", "L'autorité pénale examine d'office…"),
    ),
)
ART_430 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    article="430",
    heading="Réduction ou refus de l'indemnité ou de la réparation du tort "
    "moral",
    text=(
        "1 L'autorité pénale peut réduire ou refuser l'indemnité ou la "
        "réparation du tort moral dans les cas suivants:\n"
        "a. le prévenu a provoqué illicitement et fautivement l'ouverture de "
        "la procédure ou a rendu plus difficile la conduite de celle-ci;\n"
        "b. la partie plaignante est astreinte à indemniser le prévenu;\n"
        "c. les dépenses du prévenu sont insignifiantes."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_430",
    paragraphs=(
        StatuteParagraph(
            "1",
            "L'autorité pénale peut réduire…",
            (("a", "faute"), ("b", "partie plaignante"), ("c", "dépenses")),
        ),
    ),
)
ART_431 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    article="431",
    heading="Mesures de contrainte illicites",
    text=(
        "1 Si le prévenu a, de manière illicite, fait l'objet de mesures de "
        "contrainte, l'autorité pénale lui alloue une juste indemnité et "
        "réparation du tort moral.\n"
        "2 En cas de détention provisoire et de détention pour des motifs de "
        "sûreté, le prévenu a droit à une indemnité ou à une réparation du "
        "tort moral lorsque la détention a excédé la durée autorisée et que "
        "la privation de liberté excessive ne peut être imputée sur les "
        "sanctions prononcées à raison d'autres infractions."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_431",
)
ART_396 = StatuteArticle(
    sr="312.0",
    act_abbr="CPP",
    act_title="Code de procédure pénale suisse",
    lang="fr",
    article="396",
    heading="Forme et délai",
    text=(
        "1 Le recours contre les décisions notifiées par écrit ou oralement "
        "est motivé et adressé par écrit, dans le délai de dix jours, à "
        "l'autorité de recours."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_396",
)
ART_51 = StatuteArticle(
    sr="311.0",
    act_abbr="CP",
    act_title="Code pénal suisse",
    lang="fr",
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
    article="5",
    heading="Droit à la liberté et à la sûreté",
    text=(
        "5. Toute personne victime d'une arrestation ou d'une détention dans "
        "des conditions contraires aux dispositions de cet article a droit à "
        "réparation."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/1974/2151_2151_2151/fr#art_5",
    paragraphs=tuple(
        StatuteParagraph(str(n), f"paragraphe {n}") for n in range(1, 6)
    ),
)

ACT_ALIASES = {
    "CPP": "CPP",
    "StPO": "CPP",
    "CP": "CP",
    "StGB": "CP",
    "CEDH": "CEDH",
    "EMRK": "CEDH",
}


class FakeStatutes:
    """In-memory statute index (French only) with alias lookup."""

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

    def get(
        self, act: str, article: str, *, lang: str
    ) -> StatuteArticle | None:
        self.get_calls.append((act, article, lang))
        if self.fail:
            raise ConnectionError("statute index unavailable")
        canonical = ACT_ALIASES.get(act)
        matches = [
            stored
            for stored in self.articles
            if ACT_ALIASES.get(stored.act_abbr) == canonical
            and stored.article == article
        ]
        # Like lr_fedlex: the requested language first, then any other.
        matches.sort(key=lambda stored: stored.lang != lang)
        return matches[0] if matches else None

    def search(
        self, query: str, *, lang: str, size: int = 10
    ) -> list[StatuteArticle]:
        self.search_calls.append((query, lang))
        if self.fail:
            raise ConnectionError("statute index unavailable")
        words = [w for w in re.findall(r"\w+", _fold(query)) if len(w) >= 5]
        scored = []
        for stored in self.articles:
            if stored.lang != lang:
                continue
            score = sum(_fold(stored.text).count(word) for word in words)
            if score:
                scored.append((score, stored))
        scored.sort(key=lambda pair: -pair[0])
        return [stored for _, stored in scored[:size]]


# LLM ------------------------------------------------------------------------


Responder = Callable[[str, str], dict[str, Any]]


@dataclass(slots=True)
class FakeLLM:
    """Chat model that answers by stage, recognised from the system prompt.

    Each stage maps to a responder ``(system, user) -> dict``; a responder may
    raise to simulate failures. Calls are recorded as ``(stage, system,
    user)``.
    """

    planning: Responder
    reading: Responder
    writing: Responder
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
        "title": "Indemnisation pour 4,5 mois de détention provisoire",
        "facts": "Une personne exerçant la prostitution a subi 4,5 mois de "
        "détention provisoire.",
        "assumptions": ["La procédure s'est terminée par un classement."],
        "missing_facts": [
            "Issue de la procédure (acquittement, classement, condamnation)",
            "Revenus de la cliente et moyens de les prouver",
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
                        "indemnité détention provisoire injustifiée tort moral",
                        "montant journalier tort moral détention",
                    ],
                    "de": ["Genugtuung Untersuchungshaft Tagessatz"],
                    "it": ["riparazione torto morale carcerazione"],
                    "en": ["compensation Article 5 § 5 detention"],
                },
                "adverse_queries": {
                    "fr": ["réduction indemnité faute prévenu 430 CPP"],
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
                    "fr": ["perte de gain prostitution revenus non déclarés"],
                },
                "adverse_queries": {
                    "fr": ["preuve dommage économique rejetée"],
                },
            },
            {
                "question": "Réduction ou refus de l'indemnité",
                "legal_bases": [
                    {
                        "reference": "art. 430 al. 1 let. a CPP",
                        "why": "Faute du prévenu.",
                    },
                    {
                        "reference": "art. 396 al. 1 CPP",
                        "why": "Délai de recours.",
                    },
                ],
                "queries": {"fr": ["réduction refus indemnité faute"]},
            },
        ],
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


READINGS: dict[str, dict[str, Any]] = {
    "ATF 143 IV 339": {
        "relevance_level": "high",
        "stance": "favourable",
        "issues": ["I1"],
        "holding": "Un montant de 200 fr. par jour constitue en règle "
        "générale une indemnité appropriée pour une détention injustifiée de "
        "courte durée.",
        "relevance": "Fixe le taux journalier de référence (I1).",
        "pinpoint": "consid. 3.1",
        "quote": "En règle générale, un montant de 200 fr. par jour en cas de "
        "détention injustifiée de courte durée constitue une indemnité "
        "appropriée",
        "amounts": [
            {
                "amount": 200,
                "currency": "CHF",
                "unit": "per_day",
                "context": "tort moral pour détention injustifiée de courte "
                "durée",
            }
        ],
    },
    "6B_1001/2020": {
        "relevance_level": "high",
        "stance": "adverse",
        "issues": ["I3"],
        "holding": "La réparation peut être réduite de moitié lorsque la "
        "prévenue a rendu plus difficile la conduite de la procédure.",
        "relevance": "Motif de réduction invoqué par l'État (I3).",
        "pinpoint": "consid. 2.3",
        "quote": "C'est sans arbitraire que l'autorité cantonale a réduit de "
        "moitié la réparation du tort moral",
        "amounts": [
            {
                "amount": 50,
                "currency": "",
                "unit": "percent",
                "context": "réduction du tort moral pour faute",
            }
        ],
    },
    "6B_777/2018": {
        "relevance_level": "medium",
        "stance": "favourable",
        "issues": ["I1"],
        "holding": "Genugtuung de Fr. 200.-- par jour pour une détention "
        "de courte durée.",
        "relevance": "Confirme le taux de référence en allemand (I1).",
        "pinpoint": "E. 4.1",
        "quote": "Bei Untersuchungshaft von kurzer Dauer erachtet das "
        "Bundesgericht eine Genugtuung von Fr. 200.-- pro Tag als angemessen.",
        "amounts": [
            {
                "amount": 200,
                "currency": "CHF",
                "unit": "per_day",
                "context": "Genugtuung, détention de courte durée",
            }
        ],
    },
    "ACPR/123/2021": {
        "relevance_level": "high",
        "stance": "mixed",
        "issues": ["I1", "I2"],
        "holding": "Tort moral de 200 fr. par jour alloué ; perte de gain "
        "d'une prostituée rejetée faute de preuve des revenus.",
        "relevance": "Cas très proche : preuve des revenus de la "
        "prostitution (I2).",
        "pinpoint": "consid. 4",
        "quote": "Elle n'a toutefois produit aucune pièce établissant les "
        "revenus tirés de son activité de prostitution",
        "amounts": [
            {
                "amount": 14000,
                "currency": "CHF",
                "unit": "total",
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
    "CREP 2020/456": {
        "relevance_level": "medium",
        "stance": "adverse",
        "issues": ["I1"],
        "holding": "Pour 150 jours de détention, 100 fr. par jour.",
        "relevance": "Taux réduit pour une détention de plusieurs mois (I1).",
        "pinpoint": "consid. 9.9",
        "quote": "Le Tribunal cantonal a toujours accordé mille francs par "
        "jour à toute personne détenue",
        "amounts": [
            {
                "amount": 100,
                "currency": "CHF",
                "unit": "per_day",
                "context": "tort moral pour une détention de longue durée",
            }
        ],
    },
    "A.B. v. Switzerland": {
        "relevance_level": "low",
        "stance": "neutral",
        "issues": ["I1"],
        "holding": "L'art. 5 § 5 CEDH suppose une violation d'un autre "
        "paragraphe de l'art. 5.",
        "relevance": "Portée limitée du droit conventionnel (I1).",
        "pinpoint": "§ 45",
        "quote": "The right to compensation set forth in paragraph 5 "
        "presupposes that a violation of one of its other paragraphs has "
        "been established.",
        "amounts": [],
    },
    "4A_555/2020": {
        "relevance_level": "none",
        "stance": "neutral",
        "issues": [],
        "holding": "Droit du bail, sans rapport.",
        "relevance": "",
        "pinpoint": "",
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
    fault = id_for(user, "6B_1001/2020")
    geneva = id_for(user, "ACPR/123/2021")
    art429 = id_for(user, "Art. 429 al. 1 CPP")
    art430 = id_for(user, "Art. 430 al. 1 let. a CPP")
    art396 = id_for(user, "Art. 396 al. 1 CPP")
    return {
        "title": "Indemnisation pour 4,5 mois de détention provisoire",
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
        "facts": {
            "summary": "Détention provisoire de 4,5 mois.",
            "assumptions": ["Classement de la procédure."],
            "missing_facts": ["Revenus effectifs de la cliente."],
        },
        "issues": [
            {
                "id": "I1",
                "question": "Droit au tort moral",
                "analysis": (
                    f"Selon l'ATF 143 IV 339 consid. 3.1 [{atf}], « En règle "
                    f"générale, un montant de 200 fr. par jour en cas de "
                    f"détention injustifiée de courte durée constitue une "
                    f"indemnité appropriée » [{atf}]. Pour 4,5 mois, soit "
                    f"135 jours, l'estimation est de 135 \u00d7 200 = CHF 27'000 "
                    f"[{atf}]. Le Tribunal fédéral a jugé que « les "
                    f"personnes détenues à tort reçoivent toujours mille "
                    f"francs par jour sans autre examen » [{atf}]."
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
                    f"identique faute de pièces [{geneva}]."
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
            "items": [
                {
                    "label": "Tort moral",
                    "value": "CHF 200 par jour",
                    "citations": [atf],
                },
                {
                    "label": "Tort moral (montant non sourcé)",
                    "value": "CHF 750 par jour",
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
                "deadline": "10 jours (pas de féries en procédure pénale)",
                "citations": [art396],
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
        "risks": ["Réduction pour faute"],
        "follow_up_questions": ["Comment prouver des revenus non déclarés ?"],
    }
