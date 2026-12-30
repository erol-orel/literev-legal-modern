"""Verifying stage: deterministic checks on the written memo.

Everything the model wrote — the memo's fields and the reader's holdings —
goes through the same checks, and what cannot be traced to a retrieved
source is removed or flagged, never passed through silently:

* Citation markers are normalized (``[S1-S3]``, ``(S2)``, ``[S1, consid.
  3.2]``, links) and every id must name a retrieved source.
* Decisions and articles cited in prose (``ATF 143 IV 339 consid. 3.1``,
  ``6B_1234/2020``, ``art. 429 al. 1 let. c CPP``, ECtHR names and
  application numbers) must match a retrieved decision or statute; a
  sentence citing anything else is removed. A marker placed right after a
  prose citation must be that citation's marker, and a prose pinpoint must
  be a considérant the decision really has.
* Quotations (French, German and English quotation marks, straight and
  single quotes) must be found in the sources cited in their sentence;
  the verified source wording replaces the copy,
  and a sentence with an unfound quotation is removed.
* Issues without a decision state it, and sentences that rely on case law
  or courts there are removed; the memo says so when no decision was found.
* Assertions without any citation are listed; time limits must cite the
  statute whose text contains the figure; CHF/EUR amounts and day counts must
  be grounded in the question or the retrieved sources. An ungrounded figure
  is reported in the warnings and counted, not marked in the prose.
* A sentence that cites only practice (decisions of administrative
  authorities and private tribunals) and names no court does not call it
  case law: « jurisprudence » becomes « pratique administrative ».
* The content rules of :mod:`lr_research.content_rules` (the calculation
  checked and recomputed, one stance per decision, deadlines with their
  trigger, the confidence, no issue ids) run last; ``verification`` counts
  what was removed and what was left unverified.
"""

from __future__ import annotations

import re

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from lr_contracts.research import PRACTICE_LEVELS, StatuteArticle

from .case_law import canton_of
from .chaining import read_keys
from .citations import (
    PINPOINT_ITEM,
    PINPOINT_SEPARATOR,
    DecisionCitation,
    applicant_of,
    find_decision_citations,
    keys_in_text,
    name_words,
    names_match,
)
from .content_rules import (
    CLIENT_RE,
    NEGATION_RE,
    AwardedMultiple,
    CalculationSources,
    DailyRate,
    base_multiples,
    check_calculation,
    complete_triggers,
    is_base_rate,
    one_stance,
    per_day_rates,
    per_day_values,
    rejected_rates,
    scrub_issue_ids,
    settle_confidence,
    specific_rate,
    states_length_reduction,
)
from .dates import date_day_spans, month_fractions
from .i18n import t
from .markers import (
    DROPPED,
    MARKER_RE,
    MarkerReport,
    marker_ids,
    normalize_markers,
    tidy_removed,
)
from .model import ReadDecision
from .numerals import NUMBER_WORDS
from .pinpoints import (
    CheckedPinpoint,
    check_pinpoint,
    considerant_of_sums,
    may_be_missing,
    split_pinpoint,
)
from .quantum import (
    RATE_TOLERANCE,
    basis_key,
    is_award,
    without_calculation_steps,
)
from .references import (
    ArticleReference,
    FoundReference,
    find_references,
    same_act,
    same_article,
    same_cantonal_act,
    same_reference_act,
)
from .statutes import check_subdivision
from .text import (
    MIN_SEGMENT_WORDS,
    NUMBER_PATTERN,
    QUOTE_MIN_SCORE,
    Duration,
    apply_edits,
    best_quote_match,
    contains_normalized,
    currency_of,
    day_values,
    durations_by_unit,
    durations_in_days,
    extract_numbers,
    find_days,
    find_durations,
    find_money,
    fold,
    format_number,
    money_values,
    normalize,
    number_values,
    number_word_values,
    pinpoint_found,
    sentence_spans,
)

_VALID_ID_RE = re.compile(r"^[LS]\d{1,4}$")
_ADJACENT_MARKER_RE = re.compile(r"\s*,?\s*\[([LS]\d{1,4})\]")
_CITED_IN_RE = re.compile(
    r"\s*,?\s*(?:\(?\s*)?(?:cit[ée]e?s?|cited|zitiert|citat[oaie])\s+"
    r"(?:in|dans|par|by|im|in\s+der|nel(?:la)?|da)?\s*\[(S\d{1,4})\]",
    re.IGNORECASE,
)
# A pinpoint written without its decision's reference, and the marker of the
# decision it may follow; within a few characters of another citation, it is
# that citation's (« ATF 143 IV 339 p. 342 consid. 3.1 »).
_LOOSE_PINPOINT_RE = re.compile(
    r"(?<![\w.])(?P<pin>(?:[Cc]onsid(?:érants?)?\.?|[Cc]ons\.|E\.|Erw\.)\s*"
    rf"{PINPOINT_ITEM}(?:{PINPOINT_SEPARATOR}{PINPOINT_ITEM})*)"
)
_MARKER_BEFORE_RE = re.compile(r"\[(S\d{1,4})\]\s*,?\s*\(?\s*$")
_NEAR_CITATION = 30
_MARKDOWN_RE = re.compile(r"[*_`]+")
MIN_STATEMENT_WORDS = 6

_CASE_LAW_RE = re.compile(
    r"\b(?:tribunal\s+f[ée]d[ée]ral|TF|bundesgericht\w*|BGer|tribunale\s+"
    r"federale|federal\s+supreme\s+court|jurisprudence|rechtsprechung|"
    r"giurisprudenza|case[- ]law|cour\s+europ[ée]enne|cour\s?EDH|EGMR|"
    r"ECtHR|corte\s+europea|tribunal\s+cantonal|obergericht|"
    r"kantonsgericht|tribunale\s+cantonale|chambre\s+p[ée]nale|"
    r"cour\s+de\s+justice|cour\s+d'appel)\b",
    re.IGNORECASE,
)
# What only case law can back: a sentence saying what the courts hold.
# Naming a court as a forum (« recours à la Chambre pénale de recours dans
# les 10 jours ») is procedure, which the statutes back.
_CASE_LAW_CLAIM_RE = re.compile(
    r"\b(?:jurisprudence|rechtsprechung|giurisprudenza|case[- ]law|"
    r"praxis|pratique\s+(?:constante|judiciaire|des\s+tribunaux)|prassi|"
    r"ATF|BGE|DTF|selon\s+le\s+TF|nach\s+(?:der\s+)?bundesgericht\w*|"
    r"admet\s+que|hält\s+fest|a\s+jugé|hat\s+entschieden|"
    r"ha\s+stabilito|has\s+held)\b",
    re.IGNORECASE,
)
# A court said to decide something (« le Tribunal fédéral alloue 200 fr.
# par jour », « die Gerichte gewähren in der Regel CHF 200 pro Tag », « i
# tribunali riconoscono di regola »), or a rule ascribed to a court
# (« selon les tribunaux »): what the courts hold, which only a decision
# backs. A court that does what a statute lets it do (« le juge fixe
# librement l'indemnité (art. 337c al. 3 CO) », « le tribunal fixe les
# dépens selon le tarif cantonal ») states a rule, and one that ruled in
# the client's case (« le Tribunal de police vous a alloué CHF 5'000 ») a
# fact: see :func:`court_holds`. A court granting a time limit (« le
# tribunal accorde un délai ») or deciding an appeal (« la Chambre admet
# le recours ») is procedure.
_COURT_WORD = (
    r"(?:tribuna\w*|\w*gericht\w*|cour|cours|corte|corti|courts?|TF|BGer"
    r"|chambre\s+p[ée]nale\w*|juges?|richter\w*|giudic[ei]|judges?"
    r"|juridictions?|instances|instanz\w*|istanz[ae]|pretor[ei])"
)
_HOLDING_VERB = (
    r"(?:allou\w*|accord\w*|octro\w*|retien\w*|retenu\w*|admet\w*|admis\w*"
    r"|consid[èe]r\w*|estim\w*|jugé|juge\s+que|reconna[iî]\w*|reconnu\w*"
    r"|confirm\w*|tient\s+compte|r[ée]dui\w*|fix\w*|appliqu\w*"
    r"|sprich\w*|sprach\w*|sprechen|zugesprochen|gewähr\w*|anerkenn\w*"
    r"|anerkannt\w*|erkenn\w*|erkannt\w*|hält|hielt\w*|bejah\w*|verneint\w*"
    r"|bemisst|bemass\w*|bemessen|bestätig\w*|reduzier\w*|kürz\w*"
    r"|gekürzt|setzt\w*|setzen|festgesetzt|entschied\w*|entscheid(?:et|en)"
    r"|halten|vernein\w*|erachte\w*|billig\w*|veranschlag\w*"
    # Separable verbs: « legen … fest », « gehen … von … aus ».
    r"|leg(?:t|en)(?=[^.;:]*\bfest\b)|geh(?:t|en)(?=[^.;:]*\baus\b)"
    r"|riconosc\w*|riconobbe|riduc\w*|ridott\w*|riduss\w*|fiss\w*"
    # The verb, not the noun (« l'applicazione »).
    r"|applic(?:a|ano|ava|avano|at[oaie]|ò)|conced\w*|concess\w*"
    r"|ritien\w*|ritenut\w*|consider\w*|ammett\w*|ammess\w*|conferm\w*"
    r"|dimezz\w*|stabilisc\w*|stabilit[oaie]|assegn\w*|calcol\w*"
    r"|attribuisc\w*|liquid\w*|quantific\w*|awards?"
    r"|awarded|grants?|granted|holds|held|considers|finds|found"
    r"|recogni[sz]\w*|reduc\w*|appl(?:y|ies|ied))"
)
# What follows the verb when the court does not hold anything: a time
# limit it grants, the appeal or the case it decides, the law it applies.
_NOT_A_HOLDING = (
    r"(?!\s+(?:\S+\s+){0,2}?(?:d[ée]lais?|prolongation|frist(?:en)?|nachfrist"
    r"|fristerstreckung|termin[ei]|proroga|time)\b)"
    r"(?!\s+(?:(?:d['\N{RIGHT SINGLE QUOTATION MARK}](?:office|ufficio)"
    r"|librement|liberamente|frei|von\s+amtes\s+wegen|ex\s+officio)\s+)?"
    r"(?:(?:le|la|les|l'|un|une|das|die|den|der|il|lo|the|a|an)\s*)?"
    r"(?:recours|demande|requ[êe]te|cause|affaire|droit|dossier|appel"
    r"|beschwerde|berufung|klage|gesuch|sache|recht|ricorso|appello"
    r"|istanza|causa|diritto|appeal|case|law)\b)"
)
_COURT_VERB_RE = re.compile(
    rf"\b(?P<court>{_COURT_WORD})\b[^.;:!?]{{0,40}}?"
    rf"\b(?P<verb>{_HOLDING_VERB})\b{_NOT_A_HOLDING}",
    re.IGNORECASE,
)
_VERB_COURT_RE = re.compile(
    rf"\b(?P<verb>{_HOLDING_VERB})\b{_NOT_A_HOLDING}\s+(?:(?:le|la|les|l'"
    rf"|das|der|die|il|lo|the)\s*)?(?:\w+\s+)?(?P<court>{_COURT_WORD})\b",
    re.IGNORECASE,
)
# The courts whose holdings are case law as such: the Federal Court, the
# European Court, the courts in general (« les tribunaux », « die
# Gerichte », « i giudici »).
_CASE_LAW_COURT_RE = re.compile(
    r"(?:tribunal\s+f[ée]d[ée]ral|TF\b|bundesgericht|BGer\b|tribunale"
    r"\s+federale|federal\s+supreme\s+court|cour\s+europ[ée]enne|cour\s?EDH"
    r"|EGMR|ECtHR|corte\s+europea|tribunaux|juridictions|instances|juges"
    r"|cours\b|gerichte\b|instanzen|tribunali|giudici|corti|istanze|courts"
    r"|judges)",
    re.IGNORECASE,
)
# A condition the court stands in: « si le Tribunal fédéral admet le
# recours », « wenn das Bundesgericht … gutheisst ».
_CONDITION_RE = re.compile(
    r"(?:\b(?:si|wenn|falls|sofern|soweit|se|qualora|ove|if|when|lorsque"
    r"|quand)\b|\b(?:s|lorsqu)['\N{RIGHT SINGLE QUOTATION MARK}])[^,;:]*$",
    re.IGNORECASE,
)
# A court that may or must do something (« le juge peut l'estimer
# équitablement ») is the statute's power, not a holding.
_MODAL_RE = re.compile(
    r"\b(?:peut|peuvent|pourrait|doit|doivent|kann|können|könnte|muss"
    r"|müssen|darf|dürfen|soll|sollen|può|possono|deve|devono|may|can"
    r"|could|must|shall|should)\b",
    re.IGNORECASE,
)
# What the courts usually do: a practice, not a rule.
_HABIT_RE = re.compile(
    r"\b(?:habituellement|en\s+r[èe]gle\s+g[ée]n[ée]rale|g[ée]n[ée]ralement"
    r"|r[ée]guli[èe]rement|syst[ée]matiquement|constamment|couramment"
    r"|ordinairement|d'ordinaire|usuellement|in\s+der\s+regel"
    r"|regelm[äa](?:ss|ß)ig\w*|praxisgem[äa](?:ss|ß)|in\s+der\s+praxis"
    r"|[üu]blicherweise|gew[öo]hnlich|wiederholt|di\s+regola|di\s+norma"
    r"|in\s+genere|generalmente|regolarmente|solitamente|abitualmente"
    r"|costantemente|usually|generally|regularly|as\s+a\s+rule|routinely"
    r"|consistently|typically)\b",
    re.IGNORECASE,
)
# A standard only a court's practice sets: a daily rate, a share.
_STANDARD_RE = re.compile(
    r"\b(?:par\s+jour|pro\s+tag|al\s+giorno|per\s+day|journali\w*"
    r"|giornalier\w*|daily|tagess[äa]tz\w*|moiti[ée]|un\s+tiers|deux\s+tiers"
    r"|un\s+quart|h[äa]lfte|drittel\w*|viertel\w*|met[àa]|un\s+terzo"
    r"|due\s+terzi|half|one\s+third|two\s+thirds)\b",
    re.IGNORECASE,
)
# A rate or a percentage, unless the sentence is about interest (« au
# taux de 5 % », art. 104 CO).
_RATE_RE = re.compile(
    r"\b(?:taux|ansatz\w*|ans[äa]tze|tass[oi]|rates?)\b"
    r"|\d\s*(?:%|pour\s*cent|prozent|per\s*cento|percent)",
    re.IGNORECASE,
)
_INTEREST_RE = re.compile(
    r"\b(?:int[ée]r[êe]ts?|\w*zins\w*|interess[ei]|interest)\b", re.IGNORECASE
)
# A ruling told in the past: one event, not a practice.
_PAST_RE = re.compile(
    r"\b(?:a|ont|avait|avaient|eut|hat|haben|hatte|hatten|ha|hanno"
    r"|aveva|avevano|has|had)\b",
    re.IGNORECASE,
)
_SIMPLE_PAST_RE = re.compile(
    r"(?:sprach|bemass|hielt|erkannte|entschied|gew[äa]hrte|k[üu]rzte"
    r"|setzte|reduzierte|best[äa]tigte|anerkannte|riconobbe|accord[òo]"
    r"|concesse|fiss[òo]|ridusse|conferm[òo]|awarded|granted|reduced|held"
    r"|found)\w*",
    re.IGNORECASE,
)
_ASCRIBED_RE = re.compile(
    r"\b(?:selon|d'après|d\N{RIGHT SINGLE QUOTATION MARK}après|nach|gemäss"
    r"|gemäß|laut|secondo|according\s+to)\s+(?:(?:le|la|les|l'|dem|der"
    r"|den|die|il|lo|i|gli|the)\s*)?(?:\w+\s+){0,2}?(?:tribuna\w*|cours?"
    r"|\w*gericht\w*|corte|corti|courts?|TF|BGer|juges?|richter\w*"
    r"|giudic[ei]|judges?|juridictions?|instanz\w*)\b"
    # « comme l'admet le Tribunal fédéral », « wie das Bundesgericht
    # festhält », « comme le fait régulièrement le Tribunal fédéral »: a
    # rule ascribed to a court.
    r"|\b(?:comme|ainsi\s+que|wie|come)\s+"
    rf"(?:l['\N{{RIGHT SINGLE QUOTATION MARK}}]\s*{_HOLDING_VERB}\s+"
    rf"|{_HOLDING_VERB}\s+|(?:le|lo)\s+(?:fait|font|fa|fanno)\s+(?:\w+\s+)?)?"
    rf"(?:le|la|les|l'|das|der|die|il|lo|i)\s*(?:\w+\s+)?{_COURT_WORD}\b",
    re.IGNORECASE,
)
_PROCEDURE_RE = re.compile(
    r"\b(?:recours|appel|d[ée]clar\w*|annonce\w*|saisi\w*|d[ée]pos\w*|"
    r"requ[eê]te|demande|\w*beschwerde\w*|berufung|klage|einsprache|gesuch|"
    r"einreich\w*|anmeld\w*|ricors\w*|appello|istanza|reclamo|appeal|"
    r"file|filing|lodge|comp[ée]ten\w*|zust[äa]ndig\w*|competen\w*"
    r"|jurisdiction|recevab\w*|zul[äa]ssig\w*|ricevibil\w*|admissib\w*"
    r"|\w+frist(?!los)\w*)\b",
    re.IGNORECASE,
)
_DEADLINE_RE = re.compile(
    r"\b(?:d[ée]lais?|\w*frist(?:en)?|termin[ei]|time[- ]limits?|deadlines?|"
    r"innert|binnen|entro|au\s+plus\s+tard|sp[äa]testens)\b"
    # « dans les dix jours », "within 30 days"; not « dans les affaires
    # comparables, 137 jours … », "within the meaning of".
    rf"|\b(?:dans\s+les|within)\s+(?:\d|(?:an?|one|{NUMBER_WORDS})\b)",
    re.IGNORECASE,
)
# The acts of procedure (canonical abbreviations, a cantonal suffix such as
# « LPA-GE » aside): a sentence citing one of their articles about a court
# is procedure, unless it says what the court holds.
PROCEDURAL_ACTS = frozenset(
    {
        "CPP",
        "CPC",
        "LTF",
        "PA",
        "PCF",
        "LTAF",
        "LOAP",
        "DPA",
        "PPMin",
        "LPA",
        "LOJ",
        "LJ",
        "LPJA",
        "LJPA",
        "LPAdm",
        "CPA",
        "VRG",
        "VRPG",
        "VRP",
        "GOG",
    }
)
# « § 22 VRG »: a cantonal procedure act cited by paragraph.
_PARAGRAPH_ACT_RE = re.compile(
    r"§\s*\d+\w*[^.;§]{0,25}?\b(?:VRG|VRPG|VRP|GOG|ZPO|StPO|VwVG)\b"
)
_QUOTATION_RES = (
    re.compile(r"«\s*([^«»\n]{15,}?)\s*»"),
    re.compile(r"„\s*([^„“”\n]{15,}?)\s*[“”]"),
    re.compile(r"“\s*([^“”\n]{15,}?)\s*”"),
    re.compile(
        r"\N{SINGLE LEFT-POINTING ANGLE QUOTATION MARK}\s*([^\n]{15,}?)\s*"
        r"\N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}"
    ),
    re.compile(
        r"\N{LEFT SINGLE QUOTATION MARK}([^\n\N{LEFT SINGLE QUOTATION MARK}"
        r"]{15,}?)\N{RIGHT SINGLE QUOTATION MARK}(?!\w)"
    ),
    re.compile(r'"([^"\n]{15,}?)"'),
)
# The words calling decisions case law, in the memo languages; the title of
# the JAAC (« Jurisprudence des autorités administratives de la
# Confédération ») is a publication's name and stays.
_CASE_LAW_WORD_RE = re.compile(
    r"\b(?:jurisprudence|rechtsprechung|giurisprudenza|case[- ]law)\b"
    r"(?!\s+(?:des|delle)\s+autorit)",
    re.IGNORECASE,
)
_CASE_LAW_WORD_LANGUAGE = {
    "jurisprudence": "fr",
    "rechtsprechung": "de",
    "giurisprudenza": "it",
    "case law": "en",
    "case-law": "en",
}
_PRACTICE_TERMS: dict[str, dict[str, str]] = {
    "administrative": {
        "fr": "pratique administrative",
        "de": "Verwaltungspraxis",
        "it": "prassi amministrativa",
        "en": "administrative practice",
    },
    "arbitration": {
        "fr": "pratique arbitrale",
        "de": "Schiedspraxis",
        "it": "prassi arbitrale",
        "en": "arbitral practice",
    },
}
# A sentence naming a court may rightly speak of its case law, even when the
# decision it cites is practice (an authority applying that case law).
_COURT_NAME_RE = re.compile(
    r"\b(?:tribunal\w*|\w*gericht\w*|cour|corte|courts?|TF|BGer|ATF|BGE|"
    r"DTF|CourEDH|EGMR|ECtHR)\b",
    re.IGNORECASE,
)
_GENERIC_CONVENTIONS = {"convention", "konvention", "convenzione"}
_GENERIC_CONSTITUTIONS = {"constitution", "verfassung", "costituzione"}


# Sources ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DecisionSource:
    """A retrieved decision as the checks see it.

    ``text`` is the decision's own text (full text, or the excerpts read
    when the full text was unavailable) — never the database summary.
    ``read`` is false for a decision the reading stage could not read: its
    marker names it, but backs no claim (only its summary was available).
    ``published`` is the ATF alone when ``text`` also holds the full
    judgment, whose reference is ``docket``.
    """

    id: str
    keys: frozenset[str]
    text: str
    haystack: str
    level: str
    days: frozenset[float] = frozenset()
    canton: str = ""
    read: bool = True
    published: str = ""
    docket: str = ""

    @property
    def texts(self) -> list[str]:
        """The decision's texts apart: the ATF, then the full judgment."""
        if not self.published:
            return [self.text]
        return [self.published, self.text[len(self.published) :]]

    @property
    def federal(self) -> bool:
        """Whether the decision's text is federal: a federal court or
        authority (``canton`` ``CH``, or a federal level without one)."""
        canton = self.canton or ("CH" if self.level == "federal" else "")
        return canton == "CH"


@dataclass(frozen=True, slots=True)
class StatuteSource:
    """A retrieved statute article."""

    id: str
    article: StatuteArticle


# Cantonal courts number their rulings per chamber and year: « AARP/434/2014 »
# written for the ACPR/434/2014 given (two Geneva criminal chambers), or
# « ZK 2026 12 » for the BK 2026 12 given, is a wrong chamber prefix, not
# another decision. Any canton's letter prefixes.
_CANTONAL_KEY_RE = re.compile(
    r"cant:(?P<pre>[A-Z]{2,6})(?P<year>\d{4})(?P<num>\d+)$"
)


class SourceIndex:
    """The retrieved sources, for matching what the memo cites.

    ``canton`` is the forum of the research (``GE``), in whose law the
    memo's prose is read: there « art. 62 LPA » is the Geneva act.
    """

    def __init__(
        self,
        decisions: list[DecisionSource],
        statutes: list[StatuteSource],
        canton: str = "",
    ) -> None:
        self.decisions = {source.id: source for source in decisions}
        self.statutes = {source.id: source for source in statutes}
        self.canton = canton
        self._cited_keys: dict[str, set[str]] = {}

    @property
    def known(self) -> set[str]:
        """Ids of every retrieved source."""
        return set(self.decisions) | set(self.statutes)

    @property
    def unread(self) -> frozenset[str]:
        """Ids of the decisions the reading stage could not read: cited,
        they back no claim."""
        return frozenset(
            source.id for source in self.decisions.values() if not source.read
        )

    def text(self, source_id: str) -> str:
        """The text of a source (decision text or article text)."""
        if source_id in self.decisions:
            return self.decisions[source_id].text
        if source_id in self.statutes:
            return self.statutes[source_id].article.text
        return ""

    def federal(self, source_id: str) -> bool:
        """Whether a source's text is federal (a statute article is)."""
        decision = self.decisions.get(source_id)
        return decision.federal if decision is not None else True

    def canton_of(self, source_id: str | None) -> str:
        """The canton a text is read in: a cantonal decision's own, else
        the forum's (for the memo and a federal decision's reading)."""
        decision = self.decisions.get(source_id or "")
        if decision is not None and decision.canton not in ("", "CH"):
            return decision.canton
        return self.canton

    def texts(self) -> list[str]:
        """Every source text."""
        return [self.text(source_id) for source_id in sorted(self.known)]

    def match_decision(self, citation: DecisionCitation) -> str | None:
        """Id of the retrieved decision a prose citation designates."""
        for source in self.decisions.values():
            if citation.key in source.keys:
                return source.id
        applicant = applicant_of(citation.key)
        if applicant:
            for source in self.decisions.values():
                if source.level == "international" and names_match(
                    applicant, source.haystack
                ):
                    return source.id
        return None

    def match_sibling_chamber(
        self, citation: DecisionCitation
    ) -> tuple[str, str] | None:
        """The given cantonal ruling a citation names with the wrong chamber.

        A cantonal citation (letter prefix, year, number) that matches no
        retrieved decision designates the one retrieved cantonal ruling
        with another letter prefix and the same number and year, when
        there is exactly one.

        Returns
        -------
        tuple[str, str] | None
            ``(source id, right prefix)``, or ``None``.
        """
        cited = _CANTONAL_KEY_RE.match(citation.key)
        if not cited:
            return None
        found: set[tuple[str, str]] = set()
        for source in self.decisions.values():
            for key in source.keys:
                other = _CANTONAL_KEY_RE.match(key)
                if (
                    other
                    and other["pre"] != cited["pre"]
                    and other["year"] == cited["year"]
                    and other["num"] == cited["num"]
                ):
                    found.add((source.id, other["pre"]))
        return found.pop() if len(found) == 1 else None

    def match_statute(
        self, reference: ArticleReference
    ) -> tuple[str | None, bool]:
        """Id of the retrieved article a reference designates.

        Returns ``(id, subdivision_exists)``; ``(None, False)`` when the
        article was not retrieved. Federal articles are tried first: an
        abbreviation left unresolved matches a cantonal article only when
        no federal one does.
        """
        ordered = sorted(
            self.statutes.values(),
            key=lambda source: bool(source.article.canton),
        )
        for source in ordered:
            article = source.article
            if not same_article(article.article, reference.article):
                continue
            if not _same_act(reference, article):
                continue
            _, _, dropped = check_subdivision(
                article, reference.paragraph, reference.letter, reference.item
            )
            return source.id, not dropped
        return None, False

    def cites_in_text(
        self, source_id: str, citation: DecisionCitation
    ) -> bool:
        """Whether decision ``source_id``'s own text cites ``citation``."""
        if source_id not in self._cited_keys:
            self._cited_keys[source_id] = keys_in_text(self.text(source_id))
        return citation.key in self._cited_keys[source_id]


def _same_act(reference: ArticleReference, article: StatuteArticle) -> bool:
    if article.canton or reference.canton:
        if reference.canton:
            return (
                reference.canton == article.canton
                and reference.sr == article.sr
            )
        # « art. 62 LPA » read where the canton was not known.
        return not reference.sr and same_cantonal_act(
            reference.written_act or reference.act,
            article.act_abbr,
            article.canton,
        )
    act = reference.act
    if same_act(act, article.sr or article.act_abbr) or same_act(
        act, article.act_abbr
    ):
        return True
    generic = fold(act).strip().lower()
    if generic in _GENERIC_CONVENTIONS:
        return article.sr.startswith("0.")
    if generic in _GENERIC_CONSTITUTIONS:
        return article.sr == "101"
    return False


def _statute_support(
    found: FoundReference, index: SourceIndex, own_id: str | None
) -> tuple[list[str], bool]:
    """The retrieved articles a citation names, and whether it names one
    that is neither retrieved nor cited by the reader's own decision."""
    matched: list[str] = []
    unsupported = False
    for reference in found.references:
        source_id, exists = index.match_statute(reference)
        if source_id is not None and exists:
            matched.append(source_id)
        elif reference.implied:
            # "art. 429 à 431 CPP": art. 430 need not be retrieved.
            continue
        elif own_id is None or not _reference_in(
            reference,
            index.text(own_id),
            federal=index.federal(own_id),
            canton=index.canton_of(own_id),
        ):
            unsupported = True
    return matched, unsupported


def _reference_in(
    reference: ArticleReference, text: str, *, federal: bool, canton: str = ""
) -> bool:
    """Whether ``text`` cites the article of ``reference``; a text that is
    not federal keeps a generated abbreviation as its own canton's act, and
    a Geneva text reads a bare abbreviation as Geneva's."""
    for found in find_references(text, federal=federal, canton=canton):
        for cited in found.references:
            if same_article(
                cited.article, reference.article
            ) and same_reference_act(cited, reference):
                return True
    return False


# Memo traversal ----------------------------------------------------------------


@dataclass(slots=True)
class _Unit:
    """One citable unit of the memo: text fields plus a citations list."""

    container: dict[str, Any]
    fields: tuple[str, ...]
    has_citations: bool


def _unit(
    container: dict[str, Any], names: tuple[str, ...], has_citations: bool
) -> _Unit:
    """A unit over the text fields ``container`` has (a memo written
    before a field existed simply lacks it)."""
    present = tuple(name for name in names if name in container)
    return _Unit(container, present, has_citations)


STEP_TEXTS = ("action", "deadline", "trigger", "authority")


def _units(memo: dict[str, Any]) -> Iterator[_Unit]:
    yield _Unit(memo, ("title", "short_answer"), False)
    yield _Unit(memo["facts"], ("summary",), False)
    for step in memo.get("next_steps", []):
        yield _unit(step, STEP_TEXTS, True)
    for issue in memo["issues"]:
        yield _Unit(issue, ("question", "analysis", "conclusion"), True)
    yield _Unit(memo["amounts"], ("summary",), False)
    calculation = memo["amounts"].get("calculation")
    if calculation:
        yield _unit(calculation, ("text", "interest"), True)
    for item in memo["amounts"]["items"]:
        yield _Unit(item, ("label", "value"), True)
    for side in ("for", "against"):
        for argument in memo["arguments"][side]:
            yield _Unit(argument, ("text",), True)
    for step in memo["procedure"]:
        yield _unit(
            step, ("step", "details", "deadline", "trigger", "authority"), True
        )
    assessment = memo.get("assessment")
    if assessment:
        for scenario in assessment["scenarios"]:
            yield _Unit(
                scenario, ("condition", "outcome", "amount_range"), True
            )
        yield _Unit(assessment["chances"], ("reason",), False)
        if assessment.get("confidence"):
            yield _unit(assessment["confidence"], ("reason",), False)
        yield _Unit(assessment["next_action"], ("action", "deadline"), True)
    if memo.get("draft"):
        yield _Unit(memo["draft"], ("title",), False)


def _string_lists(memo: dict[str, Any]) -> Iterator[list[str]]:
    yield memo["facts"]["assumptions"]
    yield memo["facts"]["missing_facts"]
    for theme in memo.get("to_complete", []):
        yield theme["questions"]
        yield theme["documents"]
    for key in (
        "checklist",
        "evidence",
        "client_questions",
        "pleading_outline",
    ):
        if key in memo["court_preparation"]:
            yield memo["court_preparation"][key]
    yield memo["risks"]
    if "conclusions" in memo:
        yield memo["conclusions"]
    yield memo["follow_up_questions"]
    if memo.get("draft"):
        yield memo["draft"]["outline"]
    if "gaps" in memo:
        yield memo["gaps"]


@dataclass(slots=True)
class _Field:
    """A writable text field: ``container[key]`` (dict key or list index)."""

    container: Any
    key: Any
    unit: _Unit | None = None

    def get(self) -> str:
        value = self.container[self.key]
        return value if isinstance(value, str) else ""

    def set(self, value: str) -> None:
        self.container[self.key] = value


def _fields(memo: dict[str, Any]) -> Iterator[_Field]:
    """Every model-written text field of the memo."""
    for unit in _units(memo):
        for name in unit.fields:
            yield _Field(unit.container, name, unit)
    for entries in _string_lists(memo):
        for index in range(len(entries)):
            yield _Field(entries, index)


def _reader_fields(decision: dict[str, Any]) -> Iterator[_Field]:
    """The texts the reader wrote about one decision."""
    yield _Field(decision, "holding")
    yield _Field(decision, "relevance")
    if "facts" in decision:
        yield _Field(decision, "facts")
    for point in decision.get("points", []):
        yield _Field(point, "rule")


def _drop_empty_entries(memo: dict[str, Any]) -> None:
    for entries in _string_lists(memo):
        entries[:] = [entry for entry in entries if entry.strip()]
    for side in ("for", "against"):
        memo["arguments"][side] = [
            a for a in memo["arguments"][side] if a["text"].strip()
        ]
    if "to_complete" in memo:
        memo["to_complete"] = [
            theme
            for theme in memo["to_complete"]
            if theme["questions"] or theme["documents"]
        ]
    memo["amounts"]["items"] = [
        item
        for item in memo["amounts"]["items"]
        if item["label"].strip() or item["value"].strip()
    ]
    memo["procedure"] = [
        step
        for step in memo["procedure"]
        if any(
            step.get(k, "").strip() for k in ("step", "details", "deadline")
        )
    ]
    if "next_steps" in memo:
        memo["next_steps"] = [
            step for step in memo["next_steps"] if step["action"].strip()
        ]
    if memo.get("assessment"):
        memo["assessment"]["scenarios"] = [
            scenario
            for scenario in memo["assessment"]["scenarios"]
            if scenario["condition"].strip() or scenario["outcome"].strip()
        ]


# Checks ------------------------------------------------------------------------


@dataclass(slots=True)
class _Log:
    """Warnings of the verifying stage, deduplicated, in order.

    ``removals`` counts every removal logged (a key of ``REMOVED_KEYS``),
    also when its message repeats an earlier one: two sentences removed
    for the same unknown decision are one warning and two removals.
    """

    language: str
    warnings: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    removals: int = 0

    def add(self, key: str, **values: object) -> None:
        message = t(key, self.language, **values)
        if key in REMOVED_KEYS:
            self.removals += 1
        if message not in self.warnings:
            self.warnings.append(message)
            self.counts[key] = self.counts.get(key, 0) + 1

    def count(self, keys: tuple[str, ...]) -> int:
        """How many distinct warnings of ``keys`` were logged."""
        return sum(self.counts.get(key, 0) for key in keys)


# What ``verification.removed`` and ``verification.unverified`` count.
REMOVED_KEYS = (
    "warn.citation_dropped",
    "warn.pinpoint_dropped",
    "warn.unsupported_removed",
    "warn.citation_removed",
    "warn.quotation_removed",
    "warn.case_law_from_memory",
)
UNVERIFIED_KEYS = (
    "warn.number_unsourced",
    "warn.deadline_unsourced",
    "warn.deadline_figure",
    "warn.calculation_undetermined",
    "warn.calculation_figure_kept",
    "warn.rate_mismatch",
)


def _excerpt(text: str, limit: int = 140) -> str:
    text = _MARKDOWN_RE.sub("", re.sub(r"\s+", " ", text)).strip()
    # A removed marker leaves "mois ." behind: close the gap.
    text = re.sub(r" +([.,])(?=\s|$)", r"\1", text)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _span_at(spans: list[tuple[int, int]], position: int) -> tuple[int, int]:
    for start, end in spans:
        if start <= position < end:
            return start, end
    for start, end in spans:
        if position < start:
            return start, end
    return spans[-1] if spans else (0, 0)


def find_quotations(text: str) -> list[tuple[int, int, str]]:
    """Quoted passages of 15 characters or more: ``(start, end, content)``."""
    found: list[tuple[int, int, str]] = []
    for pattern in _QUOTATION_RES:
        for match in pattern.finditer(text or ""):
            start, end = match.start(), match.end()
            if any(start < e and s < end for s, e, _ in found):
                continue
            found.append((match.start(1), match.end(1), match.group(1)))
    return sorted(found)


def quotation_found(content: str, texts: list[str]) -> tuple[bool, str]:
    """Whether a quoted passage is in ``texts``; with the source wording."""
    if len(content.split()) < MIN_SEGMENT_WORDS:
        return any(
            contains_normalized(content, text) for text in texts
        ), content
    match = best_quote_match(content, texts)
    if match.score >= QUOTE_MIN_SCORE:
        return True, match.text
    return False, ""


def _parenthesis_open(text: str, position: int) -> bool:
    """Whether ``position`` of ``text`` stands between parentheses."""
    before = text[text.rfind("\n", 0, position) + 1 : position]
    return before.count("(") > before.count(")")


def _checked_pinpoint(
    text: str, start: int, end: int, source: DecisionSource, language: str
) -> CheckedPinpoint:
    """The pinpoint written at ``start:end`` against its decision; one whose
    docket already follows it stands as it is."""
    pinpoint = text[start:end]
    named = source.docket and source.docket in text[end : end + 60]
    return check_pinpoint(
        pinpoint,
        source.text,
        published="" if named else source.published,
        docket=source.docket,
        note=t("pinpoint.unpublished", language),
        language=language,
        in_parenthesis=_parenthesis_open(text, start),
    )


def _pinpoint_edits(
    text: str,
    citation: DecisionCitation,
    source: DecisionSource,
    clause: str,
    log: _Log,
) -> list[tuple[int, int, str]]:
    """The edits a citation's pinpoint needs: the numbers the decision does
    not have go, a considérant left out of the ATF says so, and one that has
    no figure of ``clause`` gives way to the one that has its sums."""
    checked = _checked_pinpoint(
        text, citation.pin_start, citation.pin_end, source, log.language
    )
    if checked.dropped:
        prefix, _ = split_pinpoint(citation.pinpoint)
        log.add(
            "warn.pinpoint_dropped",
            pinpoint=prefix + ", ".join(checked.dropped),
            decision=citation.label,
        )
    if not checked.text:
        return [(citation.pin_cut, citation.pin_end, "")]
    right = (
        considerant_of_sums(clause, citation.pinpoint, source.texts)
        if source.level != "international"
        else ""
    )
    if right:
        prefix, _ = split_pinpoint(citation.pinpoint)
        log.add(
            "warn.pinpoint_moved",
            pinpoint=citation.pinpoint,
            decision=citation.label,
            right=prefix + right,
        )
        checked = check_pinpoint(
            prefix + right,
            source.text,
            published=source.published,
            docket=source.docket,
            note=t("pinpoint.unpublished", log.language),
            language=log.language,
            in_parenthesis=_parenthesis_open(text, citation.start),
        )
    if checked.text == citation.pinpoint:
        return []
    return [(citation.pin_start, citation.pin_end, checked.text)]


def _loose_pinpoint_edits(
    text: str,
    citations: list[DecisionCitation],
    index: SourceIndex,
    own_id: str | None,
    log: _Log,
    *,
    pinpointed: bool,
) -> list[tuple[int, int, str]]:
    """The edits of the pinpoints written without their decision's
    reference: « [S1], consid. 3.2 », and in the reader's texts « (consid.
    3.2) », a considérant of the decision they describe. One the decision
    does not have goes when it stands alone between parentheses or after its
    marker, unless the text may leave it out."""
    edits: list[tuple[int, int, str]] = []
    for match in _LOOSE_PINPOINT_RE.finditer(text):
        start, end = match.span("pin")
        if any(c.start <= start and end <= c.stop for c in citations) or any(
            0 <= start - c.stop < _NEAR_CITATION for c in citations
        ):
            continue
        marker = _MARKER_BEFORE_RE.search(text, 0, start)
        source_id = marker.group(1) if marker else own_id
        source = index.decisions.get(source_id or "")
        if source is None:
            continue
        checked = _checked_pinpoint(text, start, end, source, log.language)
        if checked.text:
            if checked.text != text[start:end] and not pinpointed:
                edits.append((start, end, checked.text))
            continue
        if may_be_missing(match.group("pin"), source.text):
            continue
        alone = text[:start].endswith("(") and text[end:].startswith(")")
        if alone:
            start, end = len(text[: start - 1].rstrip()), end + 1
        elif marker:
            start = marker.end(1) + 1
        else:
            continue
        edits.append((start, end, ""))
        log.add(
            "warn.pinpoint_dropped",
            pinpoint=match.group("pin"),
            decision=source.id,
        )
    return edits


def check_text(
    text: str,
    index: SourceIndex,
    log: _Log,
    *,
    own_id: str | None = None,
    pinpointed: bool = False,
) -> str:
    """Remove or repair what ``text`` cites without support.

    Parameters
    ----------
    text
        Model-written Markdown, markers already normalized.
    index
        The retrieved sources.
    log
        Collects the warnings.
    own_id
        For a reader field (holding, relevance), the decision it describes:
        citations and quotations found in that decision's own text are
        allowed, and quotations are checked against it.
    pinpointed
        Whether the text stands beside its own pinpoint (a rule of
        practice), which already says when its considérant is unpublished.

    Returns
    -------
    str
        The checked text.
    """
    if not text.strip():
        return text
    spans = sentence_spans(text)
    removed: set[tuple[int, int]] = set()
    edits: list[tuple[int, int, str]] = []

    # A sentence whose only citations named unknown sources goes: its claim
    # was attributed to a source that does not exist.
    for start, end in spans:
        sentence = text[start:end]
        if DROPPED in sentence and not MARKER_RE.search(sentence):
            removed.add((start, end))
            log.add(
                "warn.unsupported_removed",
                excerpt=_excerpt(sentence.replace(DROPPED, "")),
            )

    def remove(position: int, key: str, **values: object) -> None:
        span = _span_at(spans, position)
        if span not in removed:
            removed.add(span)
        log.add(key, **values)

    def retarget(start: int, right: str, label: str) -> None:
        match = _ADJACENT_MARKER_RE.match(text, start)
        # « art. 318 et 429 al. 2 CPP [L22] [L6] »: a group of markers after
        # a citation names each of its sources; the citation's source in
        # the group is no wrong marker.
        group = []
        following = match
        while following:
            group.append(following.group(1))
            following = _ADJACENT_MARKER_RE.match(text, following.end())
        if right in group:
            return
        if match and match.group(1)[0] == right[0] and match.group(1) != right:
            edits.append((match.start(1), match.end(1), right))
            log.add(
                "warn.marker_corrected",
                citation=label,
                right=right,
                wrong=match.group(1),
            )

    # The sources each sentence names in prose (« dans l'ATF 143 IV 339 »,
    # « art. 49 CO »): a quotation in it must come from one of them.
    named: dict[tuple[int, int], list[str]] = {}

    def name(position: int, source_id: str) -> None:
        named.setdefault(_span_at(spans, position), []).append(source_id)

    citations = find_decision_citations(text)
    for citation in citations:
        found = index.match_decision(citation)
        if found is None:
            if own_id is not None and index.cites_in_text(own_id, citation):
                continue
            # "ATF 146 IV 231 consid. 2.3.2, cité in [S1]": allowed when S1's
            # own text cites that decision.
            relay = _CITED_IN_RE.match(text, citation.stop)
            if relay and index.cites_in_text(relay.group(1), citation):
                continue
            # « AARP/434/2014 » for the ACPR/434/2014 given: the prefix is
            # corrected, unless its sentence's decision markers name only
            # other decisions.
            sibling = index.match_sibling_chamber(citation)
            wrong = _CANTONAL_KEY_RE.match(citation.key)
            start, end = _span_at(spans, citation.start)
            markers = [
                source_id
                for source_id in marker_ids(text[start:end])
                if source_id in index.decisions
            ]
            if (
                sibling is None
                or wrong is None
                or (markers and sibling[0] not in markers)
            ):
                remove(
                    citation.start,
                    "warn.citation_removed",
                    citation=citation.label,
                )
                continue
            found, prefix = sibling
            cut = citation.start + len(wrong["pre"])
            edits.append((citation.start, cut, prefix))
            log.add(
                "warn.citation_corrected",
                citation=citation.label,
                right=prefix + text[cut : citation.end],
            )
        name(citation.start, found)
        if citation.pinpoint:
            _, sentence_end = _span_at(spans, citation.start)
            following = [
                c.start for c in citations if c.start >= citation.stop
            ]
            clause = text[
                citation.stop : min([sentence_end, *following])
            ].split(";")[0]
            edits += _pinpoint_edits(
                text, citation, index.decisions[found], clause, log
            )
        retarget(citation.stop, found, citation.label)

    edits += _loose_pinpoint_edits(
        text, citations, index, own_id, log, pinpointed=pinpointed
    )

    for found_ref in find_references(text, canton=index.canton_of(own_id)):
        matched, unsupported = _statute_support(found_ref, index, own_id)
        if unsupported:
            remove(
                found_ref.start,
                "warn.citation_removed",
                citation=found_ref.text,
            )
        else:
            for source_id in matched:
                name(found_ref.start, source_id)
            if len(set(matched)) == 1:
                retarget(found_ref.end, matched[0], found_ref.text)

    for start, end, content in find_quotations(text):
        span = _span_at(spans, start)
        if span in removed:
            continue
        if own_id is not None:
            texts = [index.text(own_id)]
        else:
            # The sources the sentence cites by marker or names in prose;
            # every source only when it cites none. A statute named alone
            # leaves the quotation's source unsaid (« le Tribunal fédéral
            # juge, sur l'art. 49 CO, que « … » »).
            cited = [
                i
                for i in marker_ids(text[span[0] : span[1]])
                if i in index.known
            ]
            in_prose = named.get(span, [])
            if cited or any(i in index.decisions for i in in_prose):
                cited += [i for i in in_prose if i not in cited]
            texts = [index.text(i) for i in cited] or index.texts()
        ok, wording = quotation_found(content, texts)
        if not ok:
            remove(start, "warn.quotation_removed", excerpt=_excerpt(content))
        elif wording and wording != content.strip():
            edits.append((start, end, wording))

    all_edits = [(s, e, "") for s, e in removed] + [
        edit for edit in edits if not any(s <= edit[0] < e for s, e in removed)
    ]
    return tidy_removed(apply_edits(text, all_edits), DROPPED)


# The numbers of a subdivision or pinpoint: « al. 3 », « Abs. 2 »,
# « let. c », « Ziff. 3 », « cpv. 1 », « consid. 2.1 », « E. 4 », « § 45 ».
_SUBDIVISION_NUMBER_RE = re.compile(
    r"(?:\b(?:art|artt|al|abs|let|lit|lett|ch|ziff|cpv|consid|cons|erw"
    r"|para|nr|no|e|rz|n)\.|\b(?:rz|n|nn)\b|§)\s*\d+[a-z]?(?:\.\d+)*",
    re.IGNORECASE,
)


def without_citations(text: str) -> str:
    """``text`` with its statute and decision citations blanked, so the
    numbers they hold are not read as figures."""
    chars = list(text)
    spans = [(found.start, found.end) for found in find_references(text)]
    spans += [(c.start, c.stop) for c in find_decision_citations(text)]
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return _SUBDIVISION_NUMBER_RE.sub(" ", "".join(chars))


def court_holds(
    sentence: str, statute_sums: frozenset[float] = frozenset()
) -> bool:
    """Whether ``sentence`` says what the courts hold.

    A court (« le Tribunal fédéral », « les tribunaux », « die Gerichte »,
    « le juge ») must be the subject of a holding verb, outside a condition
    (« si le Tribunal fédéral admet … ») and not deciding the appeal or
    granting a time limit. It holds something when it does so as a habit
    (« en règle générale », « in der Regel », « di regola »), sets a
    standard or a sum (a daily rate, a share, a percentage, a sum of money
    no statute writes: ``statute_sums``), or is the Federal Court, the
    European Court or the courts in general. A court that may or must do
    something (« le juge peut l'estimer ») states the statute's power,
    unless the sentence says it does so as a habit. A ruling in the
    client's case (« le Tribunal de police vous a alloué CHF 5'000 », « das
    Arbeitsgericht hat Ihrem Mandanten … zugesprochen »), or a ruling told
    in the past by a court below the courts of case law, is a fact.

    Parameters
    ----------
    sentence : str
        One sentence of the memo.
    statute_sums : frozenset[float]
        The sums of money the memo's statutes write: a court applying one
        (« jusqu'à 30 000 francs », art. 243 CPC) states a rule.

    Returns
    -------
    bool
        Whether only a decision can back the sentence.
    """
    habit = bool(_HABIT_RE.search(sentence))
    figure = _holds_a_figure(sentence, statute_sums)
    for match in (
        *_COURT_VERB_RE.finditer(sentence),
        *_VERB_COURT_RE.finditer(sentence),
    ):
        court = match.start("court")
        first = min(court, match.start("verb"))
        if _CONDITION_RE.search(sentence, 0, first):
            continue
        if _MODAL_RE.search(match.group(0)) and not habit:
            continue
        # The client in the ruling: near the verb, or anywhere in the
        # clause of a ruling told in the past (« a confirmé en 2024
        # l'indemnité de CHF 6'000 allouée à votre mandante »).
        past = _past(sentence, match)
        stop = min(len(sentence), match.end("verb") + 30)
        if past:
            stop = next(
                (
                    found.start()
                    for found in re.finditer(r"[;:]", sentence)
                    if found.start() > match.end("verb")
                ),
                len(sentence),
            )
        if CLIENT_RE.search(sentence, first, stop) and not habit:
            continue
        case_law = bool(_CASE_LAW_COURT_RE.match(sentence, court)) or (
            match.group("court").lower() == "richter"
            and sentence[:court].rstrip().lower().endswith("die")
        )
        if past and not (
            habit or case_law or _CASE_LAW_RE.match(sentence, court)
        ):
            continue
        if habit or figure or case_law:
            return True
    return False


def _holds_a_figure(sentence: str, statute_sums: frozenset[float]) -> bool:
    """Whether ``sentence`` states a standard or a sum only a court's
    practice sets (see :func:`court_holds`)."""
    if _STANDARD_RE.search(sentence):
        return True
    if not _INTEREST_RE.search(sentence) and _RATE_RE.search(sentence):
        return True
    return any(
        value > 0 and all(abs(value - known) > 0.5 for known in statute_sums)
        for figure in find_money(sentence)
        for end in figure.values
        for value in end
    )


def _past(sentence: str, match: re.Match[str]) -> bool:
    """Whether the court's ruling in ``match`` is told in the past (« a
    alloué », « hat … zugesprochen », « sprach … zu »)."""
    verb = match.start("verb")
    before = (
        sentence[match.end("court") : verb]
        if match.start("court") < verb
        else sentence[max(0, verb - 15) : verb]
    )
    return bool(
        _PAST_RE.search(before) or _SIMPLE_PAST_RE.fullmatch(match["verb"])
    )


def cites_procedure(sentence: str) -> bool:
    """Whether ``sentence`` cites an article of an act of procedure (CPP,
    CPC, LTF, PA, a cantonal LPA, LOJ or VRG…)."""
    if _PARAGRAPH_ACT_RE.search(sentence):
        return True
    return any(
        reference.act.split("-")[0] in PROCEDURAL_ACTS
        for found in find_references(sentence)
        for reference in found.references
    )


def remove_case_law_sentences(
    text: str,
    log: _Log,
    *,
    statute_backed: bool = False,
    statute_sums: frozenset[float] = frozenset(),
    unread: frozenset[str] = frozenset(),
    only_unread: bool = False,
) -> str:
    """Drop sentences that rely on courts or case law (none was found).

    A sentence that says what the courts hold — « jurisprudence » or
    « ATF », a court holding a practice, a standard or an amount (« le
    Tribunal fédéral alloue 200 fr. par jour », « les tribunaux allouent
    généralement … », :func:`court_holds`; ``statute_sums`` are the sums
    the memo's statutes write), a rule ascribed to a court (« selon les
    tribunaux ») — stays only with a decision's marker (``[S#]``; a
    statute's ``[L#]`` alone does not back it). A court doing what a
    statute lets it do (« le juge fixe librement l'indemnité ») and a
    ruling in the client's case are no holdings. Any other sentence naming
    a court stays with a citation marker, when it names the client (« Das
    Obergericht reduzierte die Genugtuung Ihres Klienten »: a fact of the
    case), when it cites an article of an act of procedure (« le Tribunal
    cantonal est compétent, art. 429 al. 2 CPP »), or when a statute backs
    it — cited in the sentence, or in the citations of its unit
    (``statute_backed``) — and it speaks of procedure, competence or time
    limits.

    The marker of a decision in ``unread`` (one the reading stage could not
    read: only its database summary was available) backs nothing: a
    sentence citing only such decisions is read as citing none. With
    ``only_unread``, only the sentences citing such a decision are
    checked.
    """
    spans = sentence_spans(text)

    def doomed(sentence: str) -> bool:
        all_ids = MARKER_RE.findall(sentence)
        if only_unread and not any(i in unread for i in all_ids):
            return False
        holds = bool(
            _CASE_LAW_CLAIM_RE.search(sentence)
            or _ASCRIBED_RE.search(sentence)
        ) or court_holds(sentence, statute_sums)
        ids = [i for i in all_ids if i not in unread]
        if holds:
            return not any(i.startswith("S") for i in ids)
        if not _CASE_LAW_RE.search(sentence) or ids:
            return False
        # A ruling in the client's case is a fact of the case.
        if cites_procedure(sentence) or CLIENT_RE.search(sentence):
            return False
        backed = statute_backed or bool(find_references(sentence))
        return not (
            backed
            and (
                _PROCEDURE_RE.search(sentence) or _DEADLINE_RE.search(sentence)
            )
        )

    doomed_spans = [
        (start, end) for start, end in spans if doomed(text[start:end])
    ]
    for start, end in doomed_spans:
        log.add("warn.case_law_from_memory", excerpt=_excerpt(text[start:end]))
    return apply_edits(text, [(s, e, "") for s, e in doomed_spans])


def _checked_reader_text(
    item: _Field, index: SourceIndex, log: _Log, decision: dict[str, Any]
) -> str:
    """A text the reader wrote about ``decision``, checked."""
    return check_text(
        item.get(),
        index,
        log,
        own_id=decision["id"],
        pinpointed=item.key == "rule",
    )


def relabel_practice(text: str, index: SourceIndex, log: _Log) -> str:
    """Call practice what ``text`` calls case law when only practice backs it.

    In a sentence whose cited decisions are all practice (levels
    :data:`~lr_contracts.research.PRACTICE_LEVELS`: the Federal Council,
    administrative authorities, private tribunals) and that names no court,
    « jurisprudence », « Rechtsprechung », « giurisprudenza » and « case
    law » become « pratique administrative », « Verwaltungspraxis »,
    « prassi amministrativa » and « administrative practice » (« pratique
    arbitrale »… for an arbitral tribunal), each in the language of the
    word it replaces.
    """
    edits: list[tuple[int, int, str]] = []
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        cited = [i for i in marker_ids(sentence) if i in index.decisions]
        levels = [index.decisions[i].level for i in cited]
        if (
            not levels
            or any(level not in PRACTICE_LEVELS for level in levels)
            or _COURT_NAME_RE.search(sentence)
        ):
            continue
        terms = _PRACTICE_TERMS[levels[0]]
        for match in _CASE_LAW_WORD_RE.finditer(sentence):
            word = match.group(0)
            term = terms[_CASE_LAW_WORD_LANGUAGE[word.lower()]]
            if word[0].isupper():
                term = term[0].upper() + term[1:]
            edits.append((start + match.start(), start + match.end(), term))
    if edits:
        log.add("warn.practice_relabelled", count=len(edits))
    return apply_edits(text, edits)


def ensure_statement(text: str, statement: str) -> str:
    """Prefix ``text`` with ``statement`` unless it already contains it."""
    if normalize(statement) in normalize(text):
        return text
    return f"{statement}\n\n{text}".strip()


def _plain(sentence: str) -> str:
    return _MARKDOWN_RE.sub("", sentence).strip()


def plain_sentence(sentence: str) -> str:
    """``sentence`` without Markdown, as :func:`unsupported_statements`
    lists it."""
    return _plain(sentence)


# Advice to the lawyer states no rule: « Il faut obtenir le détail des
# frais », « Il est prudent de déposer un mémoire ventilé », « Pour le tort
# moral, documenter les conditions », « Relever immédiatement l'échéance »,
# « Les examiner avec la cliente ». A condition (« il faut que la détention
# soit illicite ») is a rule.
_ADVICE_VERBS = (
    # fr: the infinitive a memo's advice opens with.
    "examiner documenter v[ée]rifier r[ée]unir rassembler recueillir "
    "collecter obtenir demander solliciter r[ée]clamer produire joindre "
    "annexer conserver garder noter relever surveiller suivre calculer "
    "chiffrer motiver justifier prouver formuler r[ée]diger pr[ée]parer "
    "contr[ôo]ler consulter contacter informer discuter [ée]valuer "
    "anticiper pr[ée]server clarifier identifier lister pr[ée]voir "
    "planifier envisager privil[ée]gier [ée]viter veiller faire prendre "
    "transmettre soumettre [ée]tablir fournir d[ée]poser compl[ée]ter "
    "d[ée]tailler ventiler rechercher interroger recenser reconstituer "
    "constituer pr[ée]senter distinguer "
    # en
    "examine document verify gather collect obtain request keep note "
    "prepare check consider record establish"
).split()
# Italian infinitives, with the pronoun they may carry (« esaminarli »).
_ADVICE_VERBS_IT = (
    "esaminar documentar verificar raccoglier ottener chieder produrr "
    "conservar preparar controllar valutar formular annotar calcolar "
    "stabilir fornir depositar"
).split()
_ADVICE_RE = re.compile(
    r"^(?:[^,;:]{0,60},\s*)?(?:"
    r"il\s+(?:faut(?!\s+qu)|convient(?!\s+qu)|est\s+(?:\w+\s+)?"
    r"(?:prudent|recommand[ée]|conseill[ée]|utile|indiqu[ée]|pr[ée]f[ée]rable"
    r"|opportun))\b|nous\s+recommandons\b|il\s+ne\s+faut\s+(?:\w+\s+)?pas\b"
    r"|es\s+(?:empfiehlt\s+sich|ist\s+(?:\w+\s+)?(?:ratsam|angezeigt"
    r"|empfehlenswert|sinnvoll))\b|wir\s+empfehlen\b"
    r"|(?:occorre|conviene|bisogna|si\s+raccomanda)\b(?!\s+che)"
    r"|[èe]\s+(?:\w+\s+)?(?:opportuno|consigliabile|prudente|raccomandato"
    r"|utile)\b"
    r"|it\s+is\s+(?:\w+\s+)?(?:advisable|prudent|recommended|useful)\b"
    r"|we\s+recommend\b"
    r"|(?:(?:les|le|la|l['\N{RIGHT SINGLE QUOTATION MARK}]|leur|lui|en|y"
    r"|s['\N{RIGHT SINGLE QUOTATION MARK}]|se)\s*)?"
    rf"(?:{'|'.join(_ADVICE_VERBS)})\b"
    rf"|(?:{'|'.join(_ADVICE_VERBS_IT)})(?:e|l[aeio]|ne|gli)\b)",
    re.IGNORECASE,
)
# Advice put as what someone should do (research 61): « La cliente devrait
# reconstituer ses recettes… ». Only verbs of gathering and checking: « La
# cliente devrait obtenir une indemnité » states the law.
_SHOULD_VERBS = (
    "reconstituer r[ée]unir rassembler recueillir collecter documenter "
    "v[ée]rifier examiner contr[ôo]ler produire conserver garder pr[ée]parer "
    "chiffrer consulter demander solliciter fournir noter relever lister "
    "identifier"
).split()
_SHOULD_RE = re.compile(
    r"\b(?:devrai(?:t|ent)|dovrebbero|dovrebbe|should)\s+(?:d['\N{RIGHT SINGLE QUOTATION MARK}]abord\s+"
    r"|encore\s+|donc\s+|first\s+|also\s+|anche\s+)?"
    rf"(?:{'|'.join(_SHOULD_VERBS)}"
    r"|gather|collect|document|verify|check|examine|prepare|keep"
    r"|raccoglier\w*|documentar\w*|verificar\w*|esaminar\w*|conservar\w*)\b",
    re.IGNORECASE,
)
# What the client or the reader « peut » gather is advice (research 62:
# « La cliente peut réunir relevés et agendas », « Sie können die Belege
# sammeln »). With any other subject it is a right the law gives: « La
# partie plaignante peut documenter son dommage par tout moyen de preuve »,
# « Le lésé peut réunir ses prétentions civiles et pénales dans une seule
# demande » state the law. Only verbs of gathering papers (not
# « conserver »: « La cliente peut conserver l'indemnité »; not
# « demander »: « La cliente peut demander une indemnité »).
_MAY_VERBS = (
    "reconstituer r[ée]unir rassembler recueillir collecter documenter lister"
).split()
_READER_SUBJECT = (
    r"(?:(?:la|le|l['\N{RIGHT SINGLE QUOTATION MARK}]|notre|votre|il|lo|the|our|your|die|der|unsere?"
    r"|ihre?)\s*)?(?:client(?:e|es|s)?|clienti|mandant(?:e|es|s|in|en)?"
    r"|klient(?:in|en)?|assistit[oa])|vous|you|(?-i:Sie)"
)
_MAY_RE = re.compile(
    rf"^(?:[^,;:]{{0,60}},\s*)?(?:{_READER_SUBJECT})\s+(?:peu(?:t|vent)|pouvez"
    r"|pourr\w*|pu[oò]|possono|potete|can|may|could|kann|k[öo]nn(?:en|te|ten))"
    r"\s+(?:d['\N{RIGHT SINGLE QUOTATION MARK}]abord\s+|encore\s+|aussi\s+|d[ée]j[àa]\s+|also\s+"
    r"|already\s+|anche\s+|gi[àa]\s+)?"
    rf"(?:(?:{'|'.join(_MAY_VERBS)}|gather|collect|document|raccoglier\w*"
    r"|documentar\w*)\b|(?:\S+\s+){0,8}?(?:sammeln|zusammentragen"
    r"|zusammenstellen|dokumentieren)\b)",
    re.IGNORECASE,
)
# What remains to check (research 61): « Une compensation doit être
# examinée poste par poste », « Les revenus perdus doivent être
# documentés » (research 64), « Die Kosten sind zu prüfen ». It asserts
# nothing about the authority or the time limit it names (« La voie et
# l'autorité exactes doivent être contrôlées sur la décision reçue »), but
# for what an authority must examine (« Les prétentions doivent être
# examinées d'office »: :data:`_BY_AUTHORITY_RE`). « Le dommage doit être
# établi » states the law.
_TO_CHECK_RE = re.compile(
    r"\b(?:doi(?:t|vent)|devront|devra|deve|devono|must|should)\s+(?:encore\s+|donc\s+"
    r"|still\s+|ancora\s+)?(?:[êe]tre|essere|be)\s+(?:\w+\s+)?"
    r"(?:examin|v[ée]rifi|contr[ôo]l|confirm|clarifi|document|esaminat"
    r"|verificat|controllat|chiarit|documentat|checked|verified|examined"
    r"|confirmed|clarified|documented)\w*"
    r"|\b(?:ist|sind|bleibt|bleiben)\s+(?:\w+\s+){0,6}?(?:zu\s+pr[üu]fen"
    r"|abzukl[äa]ren|zu\s+kl[äa]ren|zu\s+[üu]berpr[üu]fen|zu\s+verifizieren"
    r"|zu\s+dokumentieren)\b"
    r"|\bvanno\s+(?:\w+\s+)?(?:verificat|esaminat|controllat|documentat)\w*"
    r"|\bva\s+(?:\w+\s+)?(?:verificat|esaminat|controllat|documentat)\w*",
    re.IGNORECASE,
)
# What an authority must do states the law: « examinées d'office »,
# « vérifiées par l'autorité », « von Amtes wegen zu prüfen ».
_BY_AUTHORITY_RE = re.compile(
    r"\bd['\N{RIGHT SINGLE QUOTATION MARK}]office\b|\bvon\s+amtes\s+wegen\b|\bd['\N{RIGHT SINGLE QUOTATION MARK}]ufficio\b"
    r"|\bex\s+officio\b|\bof\s+its\s+own\s+motion\b"
    r"|\b(?:par|by|durch|da)\s+(?:l['\N{RIGHT SINGLE QUOTATION MARK}]|le\s+|la\s+|les\s+|the\s+|das\s+|die\s+"
    r"|den\s+|il\s+|la\s+|lo\s+)?"
    rf"(?:{_COURT_WORD}|autorit\w*|minist[èe]re\s+public|procureur\w*"
    r"|beh[öo]rde\w*|staatsanwalt\w*|ministero\s+pubblico|procurator\w*"
    r"|authorit\w*|prosecut\w*)\b",
    re.IGNORECASE,
)
# Court-appointed counsel (« défense d'office », « difensore d'ufficio »,
# research 61) names a lawyer, not something an authority does.
_APPOINTED_COUNSEL_RE = re.compile(
    r"\b(?:d[ée]fen(?:se|seur|seure)|avocate?|conseil|difes[ao]|difensore"
    r"|avvocat[oa]|patrocinatore)\s+(?:(?:commise?|d[ée]sign[ée]e?|nomm[ée]e?"
    r"|designat[oa]|nominat[oa])\s+)?d['\N{RIGHT SINGLE QUOTATION MARK}](?:office|ufficio)\b",
    re.IGNORECASE,
)
# A pointer to another part of the memo (« Les délais et leurs points de
# départ sont détaillés ci-dessous », research 68; « Les détails de
# computation et les féries sont exposés dans la procédure », research 62):
# it states nothing.
_CROSS_REFERENCE_RE = re.compile(
    r"\b(?:sont|est|seront|sera|figurent|figure)\s+(?:\w+\s+)?"
    r"(?:d[ée]taill|expos|pr[ée]sent|indiqu|d[ée]crit|r[ée]capitul|trait|repris"
    r"|list)\w*\s+(?:ci-dessous|ci-apr[èe]s|ci-dessus|plus\s+(?:bas|haut|loin)"
    r"|dans\s+(?:la|les|le)\s+(?:section|partie|rubrique|proc[ée]dure|tableau"
    r"|chapitre|calcul|suite|[ée]tapes?)\w*)"
    r"|\b(?:sind|ist|werden|wird)\s+(?:\w+\s+){0,3}?(?:unten|oben|nachstehend"
    r"|nachfolgend|im\s+abschnitt\s+\w+|im\s+verfahren)\s+(?:\w+\s+){0,2}"
    r"(?:dargestellt|aufgef[üu]hrt|erl[äa]utert|beschrieben|dargelegt|behandelt)"
    r"|\b(?:sono|è|vengono|viene)\s+(?:\w+\s+)?(?:illustrat|indicat|descritt"
    r"|riportat|espost|dettagliat|elencat)\w*\s+(?:di\s+seguito|qui\s+sotto"
    r"|sotto|sopra|nella\s+(?:sezione|procedura|parte))"
    r"|\b(?:are|is)\s+(?:\w+\s+)?(?:set\s+out|described|detailed|listed"
    r"|explained|shown|given)\s+(?:below|above|in\s+the\s+(?:section"
    r"|procedure|table))\b",
    re.IGNORECASE,
)
# A fact still unknown (« La part éventuellement excessive n'est pas encore
# connue », research 66; « Aucun montant de perte de gain ne peut
# actuellement être chiffré », research 61; « leur départ reste à
# déterminer »): no rule. Not « n'est pas établi », a finding on the facts,
# nor what the law, the courts or a fault settle or leave open (« Le taux
# journalier n'est pas précisé par la loi », « La responsabilité de l'État
# n'est pas déterminée par la faute de ses agents »): « déterminé » and
# « précisé » (« bestimmt », « determinato », « determined ») say a fact is
# unknown only when the file or the sources lack it (« pas encore », « à ce
# stade », « dans le dossier », « par la cliente », « par les sources »).
_NOT_BY_RULE = (
    r"(?!\w*\s+(?:par|selon|dans|en\s+vertu\s+d\w*|du|des|de|d['\N{RIGHT SINGLE QUOTATION MARK}]|dalla|dal"
    r"|nella|nel|by|in|under|to)\s*(?:la\s+|le\s+|les\s+|l['\N{RIGHT SINGLE QUOTATION MARK}]|the\s+|il\s+|lo\s+"
    r"|sa\s+|son\s+|ses\s+|leur\s+|its\s+|their\s+)?(?:lois?\b|l[ée]gislat"
    r"|jurisprudence|faute|code|r[èe]gle|ordonnance|convention|constitution"
    r"|ordre\s+juridique|droit\b|tribuna|juge"
    r"|legge|giurisprudenza|colpa|law\b|case\s+law|statute|fault|courts?\b"
    r"|rules?\b))"
)
_IN_THE_FILE = (
    r"(?=\w*\s+(?:[àa]\s+ce\s+(?:stade|jour)|en\s+l['\N{RIGHT SINGLE QUOTATION MARK}][ée]tat"
    r"|pour\s+l['\N{RIGHT SINGLE QUOTATION MARK}]instant|actuellement|ici\b|(?:dans|par)\s+(?:la\s+question"
    r"|le\s+dossier|les\s+pi[èe]ces|la\s+demande|l['\N{RIGHT SINGLE QUOTATION MARK}][ée]nonc[ée]|les\s+faits"
    r"|les\s+sources|les\s+d[ée]cisions)|par\s+(?:la\s+|le\s+|l['\N{RIGHT SINGLE QUOTATION MARK}]|notre\s+"
    r"|votre\s+)?(?:client|mandant)|in\s+questa\s+fase|allo\s+stato"
    r"|(?:nel|dal)\s+fascicolo|(?:nella|dalla)\s+domanda|(?:dalla|dal)\s+cliente"
    r"|(?:dalle|nelle)\s+(?:fonti|decisioni)|at\s+this\s+stage|in\s+the\s+file"
    r"|(?:by|in)\s+the\s+(?:question|sources|decisions)|by\s+the\s+client))"
)
_UNKNOWN_RE = re.compile(
    r"\b(?:n['\N{RIGHT SINGLE QUOTATION MARK}]\s*(?:est|sont)|ne\s+(?:sont|est))\s+(?:pas\s+)?"
    r"(?:(?:encore|actuellement)\s+(?:connu|chiffr|quantifi|d[ée]termin"
    rf"|pr[ée]cis)\w*{_NOT_BY_RULE}|(?:connu|chiffr|quantifi)\w*{_NOT_BY_RULE}"
    rf"|(?:d[ée]termin|pr[ée]cis)\w*{_IN_THE_FILE})"
    r"|\b(?:est|sont|reste(?:nt)?|demeure(?:nt)?)\s+(?:encore\s+)?inconnu\w*"
    rf"{_NOT_BY_RULE}"
    r"|\bne\s+peu(?:t|vent)\s+(?:pas\s+)?(?:encore\s+|actuellement\s+)?"
    r"(?:pas\s+)?[êe]tre\s+(?:chiffr|quantifi|calcul|d[ée]termin"
    rf"|tenu\w*\s+pour\s+acquis)\w*(?!\w*\s+qu){_NOT_BY_RULE}"
    r"|\breste(?:nt)?\s+(?:encore\s+)?[àa]\s+(?:d[ée]terminer|pr[ée]ciser"
    r"|chiffrer|[ée]tablir|clarifier|confirmer|v[ée]rifier)\b"
    r"|\b(?:ist|sind)\s+(?:noch\s+nicht\s+(?:bekannt|beziffert|bestimmt)"
    r"|nicht\s+(?:bekannt|beziffert)|(?:noch\s+)?unbekannt)\b"
    r"|\bsteh(?:t|en)\s+noch\s+nicht\s+fest\b"
    r"|\bbleib(?:t|en)\s+(?:noch\s+)?(?:offen|zu\s+bestimmen|zu\s+kl[äa]ren)\b"
    r"|\bnon\s+(?:è|sono)\s+(?:ancora\s+(?:not[oaie]|quantificat\w*"
    rf"|determinat\w*)|not[oaie]|quantificat\w*){_NOT_BY_RULE}"
    rf"|\bnon\s+(?:è|sono)\s+determinat\w*{_IN_THE_FILE}"
    r"|\bresta(?:no)?\s+da\s+(?:determinare|precisare"
    r"|quantificare|stabilire|chiarire|verificare)\b"
    r"|\b(?:is|are)\s+not\s+(?:yet\s+(?:known|quantified|determined)|known"
    rf"|quantified)\b{_NOT_BY_RULE}|\b(?:is|are)\s+not\s+determined{_IN_THE_FILE}"
    r"|\bremains?\s+to\s+be\s+(?:determined|quantified|established"
    r"|clarified|confirmed)\b",
    re.IGNORECASE,
)
# What the file does not give, and what it therefore leaves open (« Les
# dates de fin et de notification ne sont pas fournies », « L'année
# manquant, il est impossible de dire si ce délai est encore ouvert »,
# research 220, 222 and 225): the data of the matter, not a rule, said by
# a clause whose subject they are. « Les faits manquent de gravité » is a
# rule (lacking a quality), and so is « Le délai court dès la réception,
# même si les pièces manquent ».
_FILE_DATA = (
    r"(?:dates?|ann[ée]es?|informations?|indications?|pi[èe]ces?"
    r"|donn[ée]es?|d[ée]tails?|clauses?|documents?"
    r"|[ée]l[ée]ments?\s+(?:de\s+(?:fait|preuve)|du\s+dossier)"
    r"|\w*(?:angaben|daten|datum|unterlagen)|informationen|dokumente"
    r"|dat[ae]|informazioni|indicazioni|documenti"
    r"|elementi\s+(?:di\s+(?:fatto|prova)|del\s+fascicolo)"
    r"|data|details|documents|information|facts)"
)
_MISSING_DATA_RE = re.compile(
    rf"^\W*(?:\S+\s+){{0,5}}?{_FILE_DATA}\b[^.;:]{{0,60}}?(?:\bmanqu\w*"
    r"(?!\s+(?:de|d['\N{RIGHT SINGLE QUOTATION MARK}]))"
    r"|\bfont\s+d[ée]faut\b"
    r"|\bne\s+(?:sont|est)\s+pas\s+(?:encore\s+)?(?:fourni|communiqu"
    r"|indiqu|donn|mentionn|pr[ée]cis|connu)\w*"
    r"|\bne\s+permett?\w*\s+pas\s+de\s+(?:calculer|dire|d[ée]terminer"
    r"|savoir|trancher|[ée]tablir|fixer)\b"
    r"|\bfehl\w*|\b(?:sind|ist)\s+(?:noch\s+)?nicht\s+(?:mitgeteilt"
    r"|angegeben|bekannt)\w*"
    r"|\bmanca\w*|\bnon\s+(?:sono|è)\s+(?:ancora\s+)?(?:indicat|fornit"
    r"|comunicat)\w*"
    r"|\b(?:are|is)\s+(?:not\s+(?:yet\s+)?(?:given|provided|stated)|missing)"
    r"\b)"
    r"|^\W*(?:l['\N{RIGHT SINGLE QUOTATION MARK}]\s*|la\s+)?(?:ann[ée]e|date)\s+manquant\b",
    re.IGNORECASE,
)
# Whether a time limit is open, said unknown for want of those data
# (« aucun délai ne peut être déclaré ouvert ou expiré », « impossible de
# dire si ce délai est encore ouvert »).
_OPEN_UNKNOWN_RE = re.compile(
    r"\bimpossible\s+de\s+(?:dire|savoir|d[ée]terminer|calculer|trancher)\b"
    r"|\bne\s+peu(?:t|vent)\s+(?:pas\s+)?(?:encore\s+)?[êe]tre\s+"
    r"(?:d[ée]clar|dit|tenu|consid[ée]r)\w*\s+(?:ouvert|expir|[ée]chu)\w*"
    r"|\bl[äa]ss\w*\s+sich\s+(?:\S+\s+){0,6}?nicht\s+(?:abschlie(?:ss|ß)end\s+)?"
    r"(?:bestimmen|berechnen|feststellen|sagen)\b"
    r"|\bimpossibile\s+(?:dire|stabilire|determinare|calcolare)\b"
    r"|\b(?:cannot|can\s+not)\s+(?:be\s+)?(?:say|tell|determined|computed"
    r"|calculated)\b",
    re.IGNORECASE,
)
# What the memo itself does not do (« Ces bases et postes ne sont pas
# additionnés ici », research 68).
_NOT_HERE_RE = re.compile(
    r"\b(?:pas|nicht|non|not)\s+(?:\w+\s+)?(?:additionn|cumul|addiert"
    r"|summiert|sommat|added|combined|totall?ed)\w*\s+(?:ici|hier|qui|here)\b",
    re.IGNORECASE,
)
# A point said to need its own examination (« Les conséquences concrètes
# exigent un examen séparé », research 64; « … nécessitent une vérification
# spécialisée », research 67): nothing more follows. « La réduction exige un
# examen des circonstances » goes on and is listed.
_NEEDS_REVIEW_RE = re.compile(
    r"\b(?:exige\w*|n[ée]cessit\w*|requi[eè]r\w*|appell?e\w*|m[ée]rit\w*"
    r"|erforder\w*|bedarf|bed[üu]rfen|verlang\w*|richied\w*|merit\w*"
    r"|requires?|calls?\s+for|needs?|warrants?)\s+(?:un|une|eine[rn]?|un[ao]?"
    r"|an?)\s+(?:\w+\s+)?(?:examen|v[ée]rification|analyse|pr[üu]fung"
    r"|abkl[äa]rung|esame|verifica|analisi|review|examination|check"
    r"|analysis)(?:\s+(?:s[ée]par[ée]e?|distincte?|sp[ée]cialis[ée]e?"
    r"|particuli[èe]re?|approfondie?|compl[ée]mentaire|individuelle?"
    r"|concr[èe]te?|gesondert\w*|separat\w*|vertieft\w*|separat[oa]"
    r"|specific[oa]|approfondit[oa]|separate|specific|specialist|further"
    r"|detailed))?\s*[.!]?\s*$",
    re.IGNORECASE,
)
# What makes a sentence a legal claim even when it gives advice or speaks
# of the sources: a time limit (« Il faut agir dans le délai de recours »,
# « dans les dix jours »; not « chiffrer les jours indemnisables »), a
# figure, a reference, the courts or an authority (« Déposer la demande
# auprès du Ministère public »: the forum).
_TIME_LIMIT_RE = re.compile(
    r"\b(?:d[ée]lais?|prescri\w*|p[ée]rim\w*|frist\w*|verj[äa]hr\w*"
    r"|verwirk\w*|termin[ei]|perent\w*|deadlines?|time[- ]limits?"
    r"|limitation)\b",
    re.IGNORECASE,
)
# A time limit the authority sets, of no length (« répondre dans le délai
# fixé », « innert der angesetzten Frist », research 61 and 62): no rule a
# source could ground.
_SET_LIMIT_RE = re.compile(
    r"\b(?:d[ée]lais?|frist\w*|termin[ei]|time[- ]limits?|deadlines?)\s+"
    r"(?:fix[ée]e?s?|impartie?s?|accord[ée]e?s?|indiqu[ée]e?s?|angesetzt\w*"
    r"|gesetzt\w*|fissat[oi]|assegnat[oi]|set|given)\b"
    r"|\b(?:angesetzt|gesetzt)\w*\s+frist\w*",
    re.IGNORECASE,
)
_DURATION_WORDS = (
    r"(?:jours?|semaines?|mois|ans|ann[ée]es?|tage?n?|wochen|monate?n?"
    r"|jahre?n?|giorni|settimane|mesi|anni|days?|weeks?|months?|years?)"
)
_DURATION_WORD_RE = re.compile(rf"\b{_DURATION_WORDS}\b", re.IGNORECASE)
_WITHIN_RE = re.compile(
    r"\b(?:dans|d[èe]s|sous|within|innert|binnen|innerhalb|entro)\s+"
    rf"(?:\S+\s+){{0,2}}?{_DURATION_WORDS}\b",
    re.IGNORECASE,
)
_AUTHORITY_RE = re.compile(
    rf"\b(?:{_COURT_WORD}|autorit\w*|minist[èe]re\s+public|procureur\w*"
    r"|police|beh[öo]rde\w*|staatsanwalt\w*|ministero\s+pubblico"
    r"|procurator\w*|polizia|authorit\w*|prosecut\w*)\b",
    re.IGNORECASE,
)
# A sentence about the sources (« Les sources ne tranchent pas le cumul
# des réparations »): what the memo could not find, not a rule.
_ABOUT_SOURCES_RE = re.compile(
    r"^(?:(?:les|the|die|le)\s+(?:\w+\s+)?(?:sources|quellen|fonti)\b"
    r"|(?:aucune|nessuna|keine|none)\s+(?:(?:des|delle|der|of\s+the)\s+)?"
    r"(?:sources?|fonti|quellen)\b)",
    re.IGNORECASE,
)
# A sentence about the decisions the one before cites (« Ces affaires
# concernaient des dépenses de défense »): that citation backs it.
_ABOUT_CITED_RE = re.compile(
    r"^(?:ces|cette|ce|ces\s+deux|diese[rsnm]?|queste?|questi|these|this"
    r"|those)\s+(?:\w+\s+)?(?:affaires?|d[ée]cisions?|arr[êe]ts?"
    r"|jugements?|esp[èe]ces?|pr[ée]c[ée]dents?|cas|entscheide?|urteile?"
    r"|f[äa]lle|fall|decisioni|sentenze|cause|casi|precedenti|cases?"
    r"|judgments?|rulings?)\b",
    re.IGNORECASE,
)


def _hard_content(sentence: str) -> bool:
    """Whether ``sentence`` holds a figure, a reference or a word of case
    law: what no pointer, unknown fact or check to make holds."""
    return bool(
        re.search(r"\d", sentence)
        or _CASE_LAW_RE.search(sentence)
        or _CASE_LAW_CLAIM_RE.search(sentence)
        or find_references(sentence)
    )


def _legal_content(sentence: str) -> bool:
    """Whether ``sentence`` holds a figure, a time limit, a reference, a
    court, an authority or a word of case law."""
    return bool(
        _hard_content(sentence)
        or _TIME_LIMIT_RE.search(_SET_LIMIT_RE.sub(" ", sentence))
        or _WITHIN_RE.search(sentence)
        or (
            number_word_values(sentence) and _DURATION_WORD_RE.search(sentence)
        )
        or _AUTHORITY_RE.search(sentence)
    )


# Clauses of one sentence (« La part n'est pas encore connue ; les intérêts
# doivent être demandés »), and a label before a colon (« Pour y parer : »,
# « Mitigation: »).
_CLAUSE_RE = re.compile(r"\s*[;:]\s+")
_LABEL_HEAD_RE = re.compile(r"^([^;:]*?)\s*:\s+\S")
MAX_LABEL_WORDS = 3
# A label states nothing: the remedy of a risk (``risk.mitigation``,
# « Mitigation: »), a heading (« Risque : », « À vérifier : », « Hinweis: »,
# « Nota: », « Note: », « Estimation : », a scenario's letter), a purpose or
# a topic (« Pour le tort moral : », « Quant aux frais : »), on folded text.
# Any other first clause is checked like the rest: « L'indemnité est
# exclue : », « Die Klage verjährt: », « Indemnité due : » state the law.
_HEADINGS = (
    # fr
    r"risques?|remarques?|notes?|nota(?:\s+bene)?|n\.?\s?b\.?|attention"
    r"|important|conseils?|recommandations?|parades?|mitigation|attenuation"
    r"|exemples?|conclusions?|resume|bilan|strategie|estimations?"
    r"|avertissement|rappel|observations?|precisions?|options?|pistes?"
    r"|preuves?|pieces?|prochaines?\s+etapes?|points?\s+ouverts?"
    r"|points?\s+d['\N{RIGHT SINGLE QUOTATION MARK}]attention|en\s+(?:pratique|resume|bref|somme)|concretement"
    # de
    r"|risik(?:o|en)|hinweise?|bemerkungen?|anmerkungen?|achtung|vorsicht"
    r"|wichtig|empfehlungen?|gegenma(?:ss|ß)nahmen?|abhilfe|fazit|beispiele?"
    r"|strategie|schatzung|zusammenfassung|beweise?|belege"
    r"|nachste[rn]?\s+schritte?|offene\s+punkte|in\s+der\s+praxis|konkret"
    # it
    r"|rischi?o?|osservazion[ei]|attenzione|avvertenza|importante"
    r"|raccomandazion[ei]|rimedi?o?|mitigazione|esempi?o?|conclusion[ei]"
    r"|strategia|stima|prov[ae]|prossimi\s+passi|punti\s+aperti"
    r"|in\s+(?:pratica|sintesi)|concretamente"
    # en
    r"|risks?|remarks?|caution|caveat|warning|recommendations?|remedy"
    r"|examples?|strategy|estimate|evidence|summary|next\s+steps?"
    r"|open\s+points|in\s+(?:practice|short)"
)
_LABEL_RE = re.compile(
    r"^(?:"
    # A purpose or a topic: « Pour y parer », « Per ovviare », « Zur Höhe ».
    r"(?:pour|afin\s+d|quant\s+aux?|s['\N{RIGHT SINGLE QUOTATION MARK}]agissant\s+d|concernant"
    r"|en\s+ce\s+qui\s+concerne|fur|zur|zum|bezuglich|hinsichtlich"
    r"|betreffend|per|quanto\s+a|riguardo\s+a|for|to|as\s+(?:to|for)"
    r"|regarding|concerning)\b.*"
    # What remains to do: « À vérifier », « Zu prüfen », « Da verificare ».
    r"|(?:a|da)\s+(?:verifier|controler|examiner|noter|retenir|prevoir"
    r"|clarifier|preciser|confirmer|documenter|eviter|surveiller|verificare"
    r"|controllare|notare|chiarire|evitare|documentare)"
    r"|(?:noch\s+)?zu\s+(?:prufen|beachten|klaren|verifizieren|dokumentieren"
    r"|vermeiden)"
    # A heading, alone or with its complement (« Risque principal »,
    # « Hinweis zur Frist »).
    rf"|(?:{_HEADINGS})(?:\s+(?:principale?|majeure?|importante?|essentielle?"
    r"|cles?|haupt\w*|wichtig\w*|maggiore|main|key|major)"
    r"|\s+(?:de|d['\N{RIGHT SINGLE QUOTATION MARK}]|du|des|sur|pour|zur?|zum|der|bei|fur|di|del\w*|su|of"
    r"|on|for)\b.*)?"
    # A scenario's letter (« A : », « B/C : »).
    r"|[a-h](?:\s*[/,-]\s*[a-h])*"
    r")$"
)


def _label_key(text: str) -> str:
    """``text`` folded, without markdown or end punctuation, for matching
    a label."""
    return " ".join(fold(_plain(text)).strip(" *_-•.").split())


def _is_label(clause: str, titles: frozenset[str]) -> bool:
    """Whether ``clause``, before a colon, is a label: a heading, the
    remedy of a risk, a purpose, a topic, or one of ``titles`` (the memo's
    issue questions and amount labels, :func:`_label_key`)."""
    key = _label_key(clause)
    if key in titles:
        return True
    return bool(
        len(clause.split()) <= MAX_LABEL_WORDS
        and not _hard_content(clause)
        and _LABEL_RE.match(key)
    )


# What follows from a missing datum (« …, de sorte que l'indemnité est
# exclue », « …, weshalb die Kündigung nichtig ist »): an assertion of its
# own.
_CONSEQUENCE_RE = re.compile(
    r",?\s*\b(?:de\s+(?:telle\s+)?sorte\s+qu|si\s+bien\s+qu|ce\s+qui"
    r"|c['\N{RIGHT SINGLE QUOTATION MARK}]est\s+pourquoi|par\s+cons[ée]quent"
    r"|weshalb|weswegen|sodass|so\s+dass|deshalb|folglich"
    r"|sicch[ée]|cosicch[ée]|di\s+modo\s+che|pertanto|per\s+cui"
    r"|so\s+that|therefore|hence|which\s+means)"
    r"(?:e\b|['\N{RIGHT SINGLE QUOTATION MARK}]|\b)",
    re.IGNORECASE,
)
# A condition before the main clause (« Si la date manque, … », « Fehlt das
# Datum, … », "If the document is missing, …"): a rule, the main clause
# tells what it provides.
_CONDITIONAL_RE = re.compile(
    r"^\W*(?:(?:si|lorsque|quand|d[èe]s\s+lors\s+que|en\s+cas|wenn|falls"
    r"|sofern|soweit|fehl(?:t|en)|se|qualora|quando|ove|in\s+caso|if|when"
    r"|where|unless)\b|(?:s|lorsqu)['\N{RIGHT SINGLE QUOTATION MARK}])"
    r"[^,]*,\s*",
    re.IGNORECASE,
)
# What the law makes of a case: no fact still unknown.
_LEGAL_EFFECT_RE = re.compile(
    r"\b(?:nul(?:le)?s?|nullit[ée]|exclue?s?|class[ée]e?s?|rejet\w*"
    r"|d[ée]bout\w*|d[ée]chu\w*|d[ée]ch[ée]ance|perd(?:ent)?|prescrite?s?"
    r"|p[ée]rim[ée]e?s?|irrecevables?|caducs?|caduques?"
    r"|nichtig\w*|ausgeschlossen|abgewiesen|abweisung|abzuweisen|verwirkt"
    r"|verj[äa]hrt|entf[äa]llt|erlischt|ung[üu]ltig"
    r"|null[oaie]|esclus[oaie]|respint[oaie]|decad\w+|prescritt[oaie]"
    r"|inammissibil\w*|perde|perdono"
    r"|void|barred|dismissed|forfeit\w*|invalid|inadmissible)\b",
    re.IGNORECASE,
)


def _still_unknown(clause: str) -> bool:
    """Whether ``clause`` only says that data of the matter lack, or what
    stays unknown for want of them: every part of it, what it draws from
    the lack included (:data:`_CONSEQUENCE_RE`), and neither a rule on a
    condition (:data:`_CONDITIONAL_RE`) nor a legal effect
    (:data:`_LEGAL_EFFECT_RE`)."""
    if _LEGAL_EFFECT_RE.search(clause):
        return False
    return all(
        any(
            pattern.search(main)
            for pattern in (_UNKNOWN_RE, _MISSING_DATA_RE, _OPEN_UNKNOWN_RE)
        )
        for part in _CONSEQUENCE_RE.split(clause)
        if (main := _CONDITIONAL_RE.sub("", part)).strip()
    )


def _clause_needs_no_source(clause: str) -> bool:
    """Whether ``clause`` asserts no rule: advice, a sentence about the
    sources, a pointer to another part of the memo, a fact still unknown, a
    point left for its own examination, or a check still to make."""
    if _BY_AUTHORITY_RE.search(_APPOINTED_COUNSEL_RE.sub(" ", clause)):
        return False
    if _hard_content(clause):
        return False
    if (
        _CROSS_REFERENCE_RE.search(clause)
        or _still_unknown(clause)
        or _NOT_HERE_RE.search(clause)
        or _NEEDS_REVIEW_RE.search(clause)
        or _TO_CHECK_RE.search(clause)
    ):
        return True
    return bool(
        (
            _ADVICE_RE.match(clause)
            or _SHOULD_RE.search(clause)
            or _MAY_RE.match(clause)
            or _ABOUT_SOURCES_RE.match(clause)
        )
        and not _legal_content(clause)
    )


def _needs_no_source(
    sentence: str, after_citation: bool, titles: frozenset[str] = frozenset()
) -> bool:
    """Whether ``sentence`` is no legal assertion: every clause of it
    advice, a sentence about the sources, a pointer to another part of the
    memo, a fact still unknown or a check still to make, holding no
    figure, reference or case law (advice and sentences about the sources
    no time limit, court or authority either), after a label before a
    colon (:func:`_is_label`, ``titles`` the memo's own); or a sentence
    about the decisions the sentence before it cites."""
    if after_citation and _ABOUT_CITED_RE.match(sentence):
        return True
    clauses = [c for c in _CLAUSE_RE.split(sentence) if c.strip()]
    head = _LABEL_HEAD_RE.match(sentence)
    if len(clauses) > 1 and head and _is_label(head.group(1), titles):
        clauses = clauses[1:]
    return all(_clause_needs_no_source(clause) for clause in clauses)


# A number written in a sentence.
_FIGURE_RE = re.compile(rf"(?<![\d.,'\u2019])(?:{NUMBER_PATTERN})")


def _calculation_figures(memo: dict[str, Any]) -> frozenset[float]:
    """The figures of the memo's verified calculation: its totals, and each
    line's quantity, rates and amounts."""
    calculation = memo["amounts"].get("calculation")
    if not calculation or not calculation.get("determined", True):
        return frozenset()
    figures: set[float] = set()

    def note(value: Any) -> None:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            figures.add(round(float(value), 2))

    for name in ("low", "high"):
        note(calculation.get(name))
    for component in calculation.get("components") or []:
        for name in ("quantity", "quantity_high", "low", "high"):
            note(component.get(name))
        for name in ("rate", "low_rate"):
            rate = component.get(name)
            if isinstance(rate, dict):
                note(rate.get("amount"))
                for item in rate.get("awarded") or []:
                    if isinstance(item, dict):
                        note(item.get("amount"))
    return frozenset(figures)


def _restates_calculation(sentence: str, figures: frozenset[float]) -> bool:
    """Whether ``sentence`` only restates the verified calculation, which
    cites its own sources (« Les quelque 137 jours donnent ainsi un repère
    brut de CHF 27'400, non une estimation ferme », research 68): each of
    its numbers is a figure of the calculation, and it holds no reference,
    case law, court, authority or time limit."""
    tokens = [match.group(0) for match in _FIGURE_RE.finditer(sentence)]
    if not figures or not tokens:
        return False
    if (
        find_references(sentence)
        or _CASE_LAW_RE.search(sentence)
        or _CASE_LAW_CLAIM_RE.search(sentence)
        or _AUTHORITY_RE.search(sentence)
        or _TIME_LIMIT_RE.search(sentence)
    ):
        return False
    return all(
        any(
            abs(value - figure) <= 0.5
            for value in number_values(token)
            for figure in figures
        )
        for token in tokens
    )


def _assertions(
    text: str,
    ignored: set[str],
    figures: frozenset[float] = frozenset(),
    titles: frozenset[str] = frozenset(),
) -> list[str]:
    found: list[str] = []
    after_citation = False
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        cited = bool(MARKER_RE.search(sentence))
        if cited:
            after_citation = True
            continue
        plain = _plain(sentence)
        if not (
            plain.endswith((":", "?"))
            or len(plain.split()) < MIN_STATEMENT_WORDS
            or normalize(plain) in ignored
            or _needs_no_source(plain, after_citation, titles)
            or _restates_calculation(plain, figures)
        ):
            found.append(plain)
        after_citation = False
    return found


def unsupported_statements(
    memo: dict[str, Any], statements: list[str]
) -> list[str]:
    """List the memo's legal assertions that cite no source.

    Sentences of the short answer, issue analyses, the amounts summary and
    the risks are checked one by one; an issue's conclusion when the issue
    cites nothing at all; arguments, amount items and procedure steps as a
    whole, and each scenario outcome without citations. Facts, preparation
    lists, the outline of the draft filing and follow-up questions are not
    legal assertions and are not listed. Short sentences, questions, sentences
    ending with a colon, advice to the lawyer (« Il faut obtenir le détail
    des frais ») and sentences about the sources (« Les sources ne tranchent
    pas… ») holding no figure, time limit, reference, court or authority, a
    sentence about the decisions the one before it cites (« Ces affaires
    concernaient… »), and the engine's own statements (an undetermined
    amount's included) are ignored. So are, holding no figure, reference or
    case law, a pointer to another part of the memo (« Les délais sont
    détaillés ci-dessous »), a fact still unknown (« La part excessive n'est
    pas encore connue »; not « n'est pas précisé par la loi »), data the
    file does not give and what it leaves open (« Les dates de notification
    manquent : aucun délai ne peut être déclaré ouvert »), what the
    memo does not do (« Ces bases ne sont pas additionnées ici »), a point
    left to its own examination, a check still to make (« La voie doit
    être contrôlée sur la décision reçue », not what an authority examines
    « d'office ») and what the client or the reader may gather (« La
    cliente peut réunir relevés… »), each clause of a sentence on its own
    after a label before a colon (« Risque : », not « L'indemnité est
    exclue : »); and a sentence whose only figures are the verified
    calculation's, which cites its sources.
    """
    ignored = {normalize(statement) for statement in statements}
    calculation = memo["amounts"].get("calculation")
    if calculation and not calculation.get("determined", True):
        ignored.add(normalize(calculation.get("text") or ""))
    figures = _calculation_figures(memo)
    titles = frozenset(
        key
        for key in [
            *(
                _label_key(issue.get("question") or "")
                for issue in memo["issues"]
            ),
            *(
                _label_key(item.get("label") or "")
                for item in memo["amounts"]["items"]
            ),
        ]
        if key
    )
    found: list[str] = []

    def add(items: list[str]) -> None:
        for item in items:
            if item and item not in found:
                found.append(item)

    def check(text: str) -> list[str]:
        return _assertions(text, ignored, figures, titles)

    add(check(memo["short_answer"]))
    for issue in memo["issues"]:
        add(check(issue["analysis"]))
        if not issue["citations"]:
            add(check(issue["conclusion"]))
    add(check(memo["amounts"]["summary"]))
    for risk in memo["risks"]:
        add(check(risk))
    for side in ("for", "against"):
        for argument in memo["arguments"][side]:
            if not argument["citations"]:
                add([_plain(argument["text"])])
    for item in memo["amounts"]["items"]:
        if not item["citations"]:
            add([_plain(f"{item['label']} : {item['value']}".strip(" :"))])
    for step in memo["procedure"]:
        if not step["citations"]:
            text = " — ".join(
                part for part in (step["step"], step["details"]) if part
            )
            add([_plain(text)])
    assessment = memo.get("assessment")
    if assessment:
        for scenario in assessment["scenarios"]:
            if not scenario["citations"] and scenario["outcome"]:
                add([_plain(scenario["outcome"])])
    return found


def assessment_statements(memo: dict[str, Any]) -> list[str]:
    """The legal assertions of the assessment's reasons (chances,
    confidence) that cite no source, by the rules of
    :func:`unsupported_statements`, which does not read them."""
    assessment = memo.get("assessment") or {}
    figures = _calculation_figures(memo)
    found: list[str] = []
    for name in ("chances", "confidence"):
        part = assessment.get(name) or {}
        reason = part.get("reason") if isinstance(part, dict) else ""
        if isinstance(reason, str) and reason:
            for sentence in _assertions(reason, set(), figures):
                if sentence not in found:
                    found.append(sentence)
    return found


# Figures -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Grounds:
    """What may ground a figure written in the memo.

    ``money`` holds the amounts extracted from the decisions read, the sums
    written next to a currency in the retrieved texts and every number of
    the question; ``days`` the durations of the question (in days) and the
    numbers of days in the retrieved statutes and decisions; ``estimates``
    the products of a duration of the question and a daily rate the
    decisions awarded, so an estimated range ("CHF 13'500 - 27'000") is
    grounded even when its computation is not written out; ``factors`` the
    other multipliers a written computation may use: the months the
    statutes state and the parts of a month the question's dates leave;
    ``foreign`` the sums the sources write in another currency than the
    franc, by currency: a sum in euros is grounded by a sum in euros or a
    number of the question, never by one in francs.
    """

    money: frozenset[float]
    days: frozenset[float]
    question: frozenset[float]
    estimates: frozenset[float] = frozenset()
    factors: frozenset[float] = frozenset()
    foreign: frozenset[tuple[str, float]] = frozenset()

    def sums(self, currency: str) -> frozenset[float]:
        """The sums that may ground one in ``currency``."""
        if currency == "CHF":
            return self.money
        return self.question | {
            value for code, value in self.foreign if code == currency
        }


def _is_estimate(value: float, estimates: frozenset[float]) -> bool:
    tolerance = max(0.5, 0.01 * value)
    return any(abs(estimate - value) <= tolerance for estimate in estimates)


def _is_product(value: float, money: set[float], factors: set[float]) -> bool:
    tolerance = max(0.5, 0.01 * value)
    return any(
        abs(a * b - value) <= tolerance
        for a in money
        for b in factors
        if a > 0 and b > 0
    )


def _figure_texts(
    memo: dict[str, Any],
) -> Iterator[tuple[_Field, list[str], str, bool]]:
    """Every model-written text, with its unit's citations, for a
    ``deadline`` field (procedure step, next action) the step's name, and
    whether it tells what happened rather than what to do: a reader field
    (what a decision decided) or the client's facts (« licenciée le
    lendemain de la fin du délai de protection »)."""
    facts = memo["facts"]
    told = [
        facts,
        *(
            facts.get(key)
            for key in ("assumptions", "missing_facts", "established")
        ),
    ]
    for item in _fields(memo):
        citations = (
            item.unit.container.get("citations", []) if item.unit else []
        )
        step = ""
        if item.key == "deadline" and item.unit is not None:
            container = item.unit.container
            step = (
                container.get("step", "") or container.get("action", "")
            ) or item.get()
        yield item, citations, step, any(item.container is c for c in told)
    for decision in memo["case_law"]:
        for item in _reader_fields(decision):
            yield item, [decision["id"]], "", True


def _length(duration: Duration) -> tuple[str, list[set[float]]]:
    """A duration's ends in days or months: two weeks are 14 days, a year
    12 months."""
    unit, factor = {"week": ("day", 7), "year": ("month", 12)}.get(
        duration.unit, (duration.unit, 1)
    )
    return unit, [{value * factor for value in end} for end in duration.ends]


def _lengths(texts: Iterable[str]) -> set[tuple[str, float]]:
    """Every duration of ``texts`` (:func:`_length`), with its unit."""
    return {
        (unit, value)
        for text in texts
        for unit, ends in map(_length, find_durations(text))
        for end in ends
        for value in end
    }


def _check_deadline(
    sentence: str,
    ids: list[str],
    index: SourceIndex,
    grounds: Grounds,
    log: _Log,
    label: str,
    *,
    step: bool,
) -> bool:
    """A time limit must cite the statute whose text states it.

    Prose (no ``step``: not what a step of the procedure must observe) may
    report what a decision it cites says, every duration being the
    decision's own (« Pour la surdétention, ATF 149 IV 289 confirme CHF 35
    par jour pour 27 jours », « le tribunal a retenu un délai de congé de
    deux mois »): stored memos warned of such sentences.

    Every duration of the sentence must be written in a statute among
    ``ids``, one of them at least; the others may also be the question's
    (« après 14 ans de séjour, dans les 30 jours ») or a cited decision's.

    Returns whether it is so; a warning is logged when not.
    """
    statute_ids = [i for i in ids if i in index.statutes]
    if not statute_ids:
        cited = [i for i in ids if i in index.decisions]
        if (
            not step
            and cited
            and _lengths([sentence]) <= _lengths(map(index.text, cited))
        ):
            return True
        log.add("warn.deadline_unsourced", step=label)
        return False

    stated = _lengths(index.text(i) for i in statute_ids)
    told: set[tuple[str, float]] | None = None
    grounded = False
    for duration in find_durations(sentence):
        unit, ends = _length(duration)
        for end, own in zip(ends, duration.ends, strict=True):
            values = {(unit, value) for value in end}
            if values & stated:
                grounded = True
                continue
            if told is None:
                told = _lengths(
                    index.text(i) for i in ids if i in index.decisions
                )
            if not (own & grounds.question or values & told):
                log.add(
                    "warn.deadline_figure",
                    excerpt=label,
                    ids=", ".join(statute_ids),
                )
                return False
    if not grounded:
        log.add(
            "warn.deadline_figure", excerpt=label, ids=", ".join(statute_ids)
        )
    return grounded


def check_figures(
    memo: dict[str, Any], index: SourceIndex, grounds: Grounds, log: _Log
) -> None:
    """Flag time limits without their statute and ungrounded figures.

    A ``deadline`` field whose time limit is not stated by the statute it
    cites is also marked "to be verified" in the memo itself. An ungrounded
    sum of money or number of days is reported in the warnings and counted
    in ``verification.unverified``, never marked inside the prose (a lawyer
    reads « (montant non vérifié) » next to a plain multiplication as noise).
    """
    for item, unit_citations, step, reader in _figure_texts(memo):
        _check_field_figures(
            item, unit_citations, step, index, grounds, log, reader=reader
        )


def _check_field_figures(
    item: _Field,
    unit_citations: list[str],
    step: str,
    index: SourceIndex,
    grounds: Grounds,
    log: _Log,
    *,
    reader: bool = False,
) -> None:
    """:func:`check_figures` on one text field.

    A reader field tells what happened in the decision (« elle a déposé sa
    note cinq jours après l'échéance du délai »), and the facts what
    happened to the client: a time limit there is told, not one to observe,
    and needs no statute; the figures are still checked.
    """
    text = item.get()
    doubtful = False
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        ids = marker_ids(sentence) or [
            i for i in unit_citations if _VALID_ID_RE.match(i)
        ]
        deadline = (
            not reader
            and bool(durations_by_unit(sentence))
            and bool(step or _DEADLINE_RE.search(sentence))
        )
        if deadline and not _check_deadline(
            sentence,
            ids,
            index,
            grounds,
            log,
            _excerpt(f"{step} : {sentence}" if step else sentence),
            step=bool(step),
        ):
            doubtful = True
        cited_days: set[float] = set()
        for source_id in ids:
            if source_id in index.decisions:
                cited_days |= index.decisions[source_id].days
        # An explicit computation ("135 x 200 = CHF 27'000") is accepted
        # when both operands are written in the sentence and grounded; the
        # numbers of a citation (« al. 3 », « consid. 2 ») are no operands.
        plain = without_citations(MARKER_RE.sub(" ", sentence))
        written = extract_numbers(plain) | number_word_values(plain)
        # A computation written out (« 5'600 x 2 », « 2 mois et 28/31 »):
        # its small whole factors are visible to the reader.
        factors = (
            written
            & (grounds.days | cited_days | grounds.question | grounds.factors)
        ) | {v for v in written if v.is_integer() and 1 <= v <= 12}
        for figure in find_money(sentence):
            currency = currency_of(figure.label)
            known = grounds.sums(currency)
            estimates = grounds.estimates if currency == "CHF" else frozenset()
            if all(
                values & known
                or 0.0 in values
                or any(
                    _is_product(v, written & known, factors) for v in values
                )
                or any(_is_estimate(v, estimates) for v in values)
                for values in figure.values
            ):
                continue
            log.add("warn.number_unsourced", value=figure.label)
        if deadline:
            continue
        for figure in find_days(sentence):
            if all(
                values & (grounds.days | cited_days)
                for values in figure.values
            ):
                continue
            log.add("warn.number_unsourced", value=figure.label)
    if doubtful and item.key == "deadline":
        flag = t("deadline.to_verify", log.language)
        if not text.rstrip().endswith(flag):
            item.set(f"{text.rstrip()} {flag}")


# Rates written for a decision --------------------------------------------------

# What tells a step of a court's computation rather than its award, on folded
# text: a base or starting rate, a rate before a reduction, a reduction
# (« part d'un montant de base de CHF 200 par jour », « réduit à CHF 120 par
# jour avant de le diminuer de moitié », « Grundbetrag », « tariffa di
# partenza », « before halving »).
_RATE_STEP_RE = re.compile(
    r"\bde base\b|\ben partant\b|\bpart(?:ant|ait)? d['\N{RIGHT SINGLE QUOTATION MARK}]un\b"
    r"|\breduit\w*|\breduc\w*|\bramen\w*|\babaiss\w*|\bdiminu\w*"
    r"|\bmoitie\b|\bdegressi\w*"
    r"|\bgrund(?:betrag|ansatz)\w*|\bausgangs\w*|\bbasis(?:betrag|satz)\w*"
    r"|\bherab\w*|\breduzier\w*|\bgekurzt\w*|\bhalbiert\w*|\bhalfte\b"
    r"|\bdi base\b|\bdi partenza\b|\bridott\w*|\bridu\w*|\bdimezz\w*"
    r"|\bmeta\b"
    r"|\bbase rate\b|\bstarting\b|\blower\w*|\bhalv\w*"
)
# What tells a rule or a reference rate rather than an award, on folded text
# (« la jurisprudence admet en principe 200 fr. par jour », « les 200 fr. par
# jour ne constituent pas un tarif acquis », « le montant de référence de
# CHF 200 par jour concerne la détention de courte durée » (G1 dossier,
# ACPR/5/2025, which awarded CHF 180), « grundsätzlich », « Referenzbetrag »,
# « di regola », « importo di riferimento », « as a rule »).
_RATE_RULE_RE = re.compile(
    r"\ben principe\b|\ben regle generale\b|\btarifs?\b|\bbaremes?\b"
    r"|\busuel\w*|\breferen\w*"
    r"|\bgrundsatzlich\w*|\bin der regel\b|\brichtwert\w*"
    r"|\bin linea di principio\b|\bdi (?:regola|norma)\b|\briferiment\w*"
    r"|\bas a rule\b|\bin principle\b|\bguideline\w*"
)

# What makes a sum a point of comparison rather than a rate given, right
# before it, on folded text: « une indemnité nettement inférieure à 200 fr.
# par jour » (the G1 dossier of 20 December 2026, of ATF 149 IV 289, which
# awarded CHF 35), « deutlich unter CHF 200 », « below CHF 200 ».
_RATE_COMPARISON_RE = re.compile(
    r"(?:(?:\binferieur\w*|\bsuperieur\w*|\binferior\w*|\bsuperior\w*)\s+a"
    r"|\bmoins de|\bplus de|\bau[- ]dela de|\ben deca de"
    r"|\bunter(?:halb)?|\buber(?:halb)?|\bweniger als|\bmehr als"
    r"|\bmeno di|\bpiu di|\bbelow|\babove|\bless than|\bmore than"
    r"|\bunder|\bover"
    r")\s*$"
)


def _without_comparisons(text: str) -> str:
    """``text`` with each sum written as a point of comparison
    (:data:`_RATE_COMPARISON_RE`) blanked out."""
    for figure in reversed(find_money(text)):
        before = fold(text[max(0, figure.start - 40) : figure.start])
        if _RATE_COMPARISON_RE.search(before):
            text = (
                text[: figure.start]
                + " " * (figure.end - figure.start)
                + text[figure.end :]
            )
    return text


@dataclass(frozen=True, slots=True)
class RateMismatch:
    """A daily rate the memo writes for one decision, which the decision
    did not award: ``decision`` names it (« AARP/167/2024 [S3] »),
    ``written`` and ``awarded`` are formatted sums (« CHF 120 »,
    « CHF 60 »), ``excerpt`` the sentence."""

    source_id: str
    decision: str
    written: str
    awarded: str
    excerpt: str

    def values(self) -> dict[str, str]:
        """The placeholders of ``warn.rate_mismatch``."""
        return {
            "decision": self.decision,
            "written": self.written,
            "awarded": self.awarded,
            "excerpt": self.excerpt,
        }


def awarded_daily_rates(
    decision: Mapping[str, Any],
) -> list[tuple[float, str]]:
    """``(rate, currency)`` of each sum a decision awarded per day or over
    its days, the steps of its computation left out
    (:func:`~lr_research.quantum.without_calculation_steps`), in order."""
    rates: list[tuple[float, str]] = []
    for amount in without_calculation_steps(decision.get("amounts") or []):
        if not is_award(amount):
            continue
        try:
            value = float(amount.get("amount") or 0)
            days = float(amount.get("days") or 0)
        except (TypeError, ValueError):
            continue
        currency = str(amount.get("currency") or "CHF")
        if amount.get("unit") == "per_day" and value > 0:
            rates.append((value, currency))
        elif amount.get("unit") == "total" and value > 0 and days > 0:
            rates.append((round(value / days, 2), currency))
    return list(dict.fromkeys(rates))


def _stated_base_rates(decision: Mapping[str, Any]) -> list[float]:
    """The base daily rates a decision states it starts from
    (:func:`~lr_research.content_rules.is_base_rate`): AARP/605/2013's
    CHF 100 a day « généralement admis par la Chambre », before CHF 35 for
    its claimant."""
    rates: list[float] = []
    for amount in decision.get("amounts") or []:
        if not isinstance(amount, Mapping) or not is_base_rate(dict(amount)):
            continue
        try:
            rates.append(float(amount.get("amount") or 0))
        except (TypeError, ValueError):
            continue
    return rates


# Sections of the memo that are no prose of the writer's.
_NOT_PROSE = frozenset(
    {
        "case_law",
        "statutes",
        "doctrine",
        "verification",
        "search_trace",
        "comparables",
        "citations",
        "intake",
    }
)


def _prose(value: Any) -> Iterator[str]:
    """Every text under ``value``, the sections of :data:`_NOT_PROSE`
    left out: a memo of any version."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            if key not in _NOT_PROSE:
                yield from _prose(item)
    elif isinstance(value, list):
        for item in value:
            yield from _prose(item)


def _rate_texts(memo: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """``(text, own id)``: the writer's texts (no own id), then what the
    reader wrote about each decision (its id)."""
    for text in _prose(memo):
        yield text, ""
    for decision in memo.get("case_law") or []:
        if not isinstance(decision, Mapping):
            continue
        own = str(decision.get("id") or "")
        for key in ("holding", "relevance", "facts"):
            if isinstance(decision.get(key), str):
                yield decision[key], own
        for point in decision.get("points") or []:
            if isinstance(point, Mapping) and isinstance(
                point.get("rule"), str
            ):
                yield point["rule"], own


def _sums(rates: list[tuple[float, str]]) -> str:
    return ", ".join(
        f"{currency} {format_number(rate)}" for rate, currency in rates
    )


def rate_mismatches(memo: Mapping[str, Any]) -> list[RateMismatch]:
    """The daily rates the memo writes for a decision that it did not award.

    A sentence speaks of one decision when it cites one (its marker, or its
    reference written out: « AARP/167/2024 »), or, said of a decision by its
    reader, cites none. A rate it writes per day (« CHF 120 par jour », not
    in a quotation) must then be one the decision awarded, per day or as a
    total over its days (:func:`awarded_daily_rates`), within
    :data:`~lr_research.quantum.RATE_TOLERANCE`. The sentence is left alone
    when it also writes an awarded rate or the base rate the decision
    states it starts from (:func:`_stated_base_rates`), tells a step of the
    court's computation (a base rate, a rate before a reduction:
    :data:`_RATE_STEP_RE`), a rule or a reference rate
    (:data:`_RATE_RULE_RE`: « en principe », « tarif ») or denies
    (:data:`~lr_research.content_rules.NEGATION_RE`: « ne constituent pas
    un tarif acquis »), and so is a decision that awarded no daily rate. A
    sum written as a point of comparison (« inférieure à 200 fr. par
    jour »: :data:`_RATE_COMPARISON_RE`) is not a rate given. In
    the G1 dossier of 12 December 2026, AARP/167/2024 awarded CHF 60 a day
    while its row read CHF 120, the rate it halved.
    """
    decisions = {
        str(decision["id"]): decision
        for decision in memo.get("case_law") or []
        if isinstance(decision, Mapping) and decision.get("id")
    }
    awarded = {
        source_id: rates
        for source_id, decision in decisions.items()
        if (rates := awarded_daily_rates(decision))
    }
    if not awarded:
        return []
    found: list[RateMismatch] = []
    seen: set[tuple[str, float]] = set()
    for text, own in _rate_texts(memo):
        for start, end in sentence_spans(text):
            sentence = text[start:end]
            ids = [i for i in marker_ids(sentence) if i in decisions]
            ids += [
                source_id
                for source_id, decision in decisions.items()
                if decision.get("citation")
                and str(decision["citation"]) in sentence
            ]
            ids = list(dict.fromkeys(ids)) or ([own] if own else [])
            if len(ids) != 1 or ids[0] not in awarded:
                continue
            plain = sentence
            for low, high, _ in find_quotations(sentence):
                plain = plain[:low] + " " * (high - low) + plain[high:]
            plain = _without_comparisons(plain)
            written = sorted(per_day_values(plain))
            folded = fold(plain)
            if not written or any(
                pattern.search(folded)
                for pattern in (_RATE_STEP_RE, _RATE_RULE_RE, NEGATION_RE)
            ):
                continue
            rates = awarded[ids[0]]
            stated = [rate for rate, _ in rates]
            stated += _stated_base_rates(decisions[ids[0]])
            if any(
                abs(value - rate) <= RATE_TOLERANCE
                for value in written
                for rate in stated
            ):
                continue
            decision = decisions[ids[0]]
            name = str(decision.get("citation") or "").strip()
            label = f"{name} [{ids[0]}]" if name else f"[{ids[0]}]"
            currency = rates[0][1]
            for value in written:
                if (ids[0], value) in seen:
                    continue
                seen.add((ids[0], value))
                found.append(
                    RateMismatch(
                        ids[0],
                        label,
                        f"{currency} {format_number(value)}",
                        _sums(rates),
                        _excerpt(sentence),
                    )
                )
    return found


def memo_with_rate_check(memo: Mapping[str, Any]) -> dict[str, Any]:
    """The memo with a warning for each daily rate it writes for a decision
    that the decision did not award (:func:`rate_mismatches`), in
    ``verification.warnings`` and counted in ``verification.unverified``:
    memos stored before the check get it when served and exported, and a
    stored rate warning the check no longer finds (a sum written as a point
    of comparison, since 20 December 2026) is dropped, without changing what
    is stored. A memo without a verification report is returned as it is."""
    result = dict(memo)
    verification = memo.get("verification")
    if not isinstance(verification, Mapping):
        return result
    language = str(memo.get("language") or "fr")
    stored = [str(w) for w in verification.get("warnings") or []]
    current = list(
        dict.fromkeys(
            t("warn.rate_mismatch", language, **mismatch.values())
            for mismatch in rate_mismatches(memo)
        )
    )
    prefix = t("warn.rate_mismatch", language).split("{", 1)[0]
    kept = [w for w in stored if not w.startswith(prefix) or w in current]
    warnings = [*kept, *(w for w in current if w not in kept)]
    if warnings == stored:
        return result
    checked = dict(verification)
    checked["warnings"] = warnings
    if isinstance(checked.get("unverified"), int):
        checked["unverified"] = max(
            0, checked["unverified"] + len(warnings) - len(stored)
        )
    result["verification"] = checked
    return result


# Orchestration -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class VerificationInput:
    """What the verifying stage checks the memo against.

    ``issue_status`` gives, per issue id, ``retained`` (decisions read and
    kept), ``not_read`` (decisions found but none read) or ``none``;
    ``question`` is the lawyer's question (the calculation's quantities may
    come from it); ``forum_canton`` the canton of the forum, or ``""``;
    ``issue_titles`` the question of each issue by id, written in place of
    an issue id in the texts; ``reader_dropped`` how many quotes, points and
    amounts the reading checks removed.
    """

    language: str
    index: SourceIndex
    issue_status: dict[str, str]
    grounds: Grounds
    warnings: list[str]
    statements: list[str] = field(default_factory=list)
    question: str = ""
    forum_canton: str = ""
    issue_titles: dict[str, str] = field(default_factory=dict)
    reader_dropped: int = 0


def _normalize_all_markers(
    memo: dict[str, Any],
    index: SourceIndex,
    report: MarkerReport,
) -> tuple[int, int]:
    """Make every citation marker canonical; count the citations.

    Returns ``(total, verified)``: the citations the model made and those
    naming a retrieved source.
    """
    known = index.known
    total = verified = 0

    def pinpoint_ok(source_id: str, pinpoint: str) -> bool:
        return source_id in index.decisions and pinpoint_found(
            pinpoint, index.text(source_id)
        )

    for unit in _units(memo):
        ids: list[str] = []
        unit_dropped: list[str] = []
        for name in unit.fields:
            local = MarkerReport()
            unit.container[name] = normalize_markers(
                unit.container.get(name, ""), known, pinpoint_ok, local
            )
            _merge(report, local)
            unit_dropped += local.dropped
            ids += [i for i in local.cited if i not in ids]
        if unit.has_citations:
            for source_id in unit.container.get("citations", []):
                if not _VALID_ID_RE.match(source_id):
                    continue
                if source_id not in ids:
                    ids.append(source_id)
                # One removal per unit: the marker dropped from its text and
                # the same id dropped from its citations are one claim.
                if source_id not in known and source_id not in unit_dropped:
                    report.dropped.append(source_id)
                    unit_dropped.append(source_id)
        total += len(ids)
        verified += sum(1 for i in ids if i in known)
    for entries in _string_lists(memo):
        for position, entry in enumerate(entries):
            local = MarkerReport()
            entries[position] = normalize_markers(
                entry, known, pinpoint_ok, local
            )
            _merge(report, local)
            total += len(local.cited)
            verified += sum(1 for i in local.cited if i in known)
    for decision in memo["case_law"]:
        _strip_reader_markers(decision)
    return total, verified


def _no_pinpoint(source_id: str, pinpoint: str) -> bool:
    return False


def _strip_reader_markers(decision: dict[str, Any]) -> None:
    """Remove every citation marker and link from the reader's texts of a
    decision: they describe that decision and cite no other source."""
    for field_ in _reader_fields(decision):
        field_.set(
            tidy_removed(
                normalize_markers(
                    field_.get(), set(), _no_pinpoint, MarkerReport()
                ),
                DROPPED,
            )
        )


def _cites_statute(item: _Field) -> bool:
    """Whether the unit of ``item`` cites a statute in its citations."""
    if item.unit is None:
        return False
    return any(
        str(i).startswith("L")
        for i in item.unit.container.get("citations", [])
    )


def _state_gaps(
    memo: dict[str, Any],
    data: VerificationInput,
    log: _Log,
    normalized: dict[str, tuple[str, str]],
) -> list[str]:
    """Open issues without decisions (and a memo without any) with the
    engine's statement; remove case law cited from memory there.

    Returns the statements the engine inserted.
    """
    language = data.language
    known = data.index.known
    no_decision = t("statement.no_decision_issue", language)
    not_read = t("statement.decisions_not_read", language)
    statements = [
        *data.statements,
        no_decision,
        not_read,
        t("calculation.range_note_bounds", language),
    ]
    statute_sums = frozenset(
        money_values(
            "\n".join(s.article.text for s in data.index.statutes.values())
        )
    )
    if not memo["case_law"]:
        for item in _fields(memo):
            item.set(
                remove_case_law_sentences(
                    item.get(),
                    log,
                    statute_backed=_cites_statute(item),
                    statute_sums=statute_sums,
                )
            )
    # A decision not read backs no claim: its marker counts for nothing.
    unread = data.index.unread
    for issue in memo["issues"]:
        status = data.issue_status.get(issue["id"], "none")
        cites_decision = any(
            i.startswith("S") and i not in unread
            for i in marker_ids(issue["analysis"])
        ) or any(
            i.startswith("S") and i in known and i not in unread
            for i in issue["citations"]
        )
        if status == "retained" or cites_decision:
            continue
        backed = any(i.startswith("L") for i in issue["citations"])
        issue["analysis"] = remove_case_law_sentences(
            issue["analysis"],
            log,
            statute_backed=backed,
            statute_sums=statute_sums,
            unread=unread,
        )
        issue["conclusion"] = remove_case_law_sentences(
            issue["conclusion"],
            log,
            statute_backed=backed,
            statute_sums=statute_sums,
            unread=unread,
        )
        # Something was deleted from an issue without decisions: what
        # remains was not enough for the model's own confidence.
        if (issue["analysis"], issue["conclusion"]) != normalized.get(
            issue["id"]
        ):
            issue["confidence"] = "low"
        elif issue["confidence"] == "high":
            issue["confidence"] = "medium"
        statement = not_read if status == "not_read" else no_decision
        issue["analysis"] = ensure_statement(issue["analysis"], statement)
    if unread:
        # Elsewhere, what the courts hold cited only to decisions not read
        # goes: their summary is no evidence.
        for item in _fields(memo):
            item.set(
                remove_case_law_sentences(
                    item.get(),
                    log,
                    statute_backed=_cites_statute(item),
                    statute_sums=statute_sums,
                    unread=unread,
                    only_unread=True,
                )
            )
    if not memo["case_law"]:
        key = (
            "statement.no_decision_memo"
            if data.index.statutes
            else "statement.no_sources"
        )
        statement = t(key, language)
        statements.append(statement)
        memo["short_answer"] = ensure_statement(
            memo["short_answer"], statement
        )
    return statements


def _sync_citations(memo: dict[str, Any], known: set[str]) -> None:
    """Each ``citations`` list: the markers of its texts, then the rest of
    the model's list, retrieved sources only. An issue citing nothing has
    low confidence."""
    for unit in _units(memo):
        if not unit.has_citations:
            continue
        ids: list[str] = []
        for name in unit.fields:
            ids += [
                i
                for i in marker_ids(unit.container.get(name, ""))
                if i in known and i not in ids
            ]
        for source_id in unit.container.get("citations", []):
            if source_id in known and source_id not in ids:
                ids.append(source_id)
        unit.container["citations"] = ids
    for issue in memo["issues"]:
        if not issue["citations"]:
            issue["confidence"] = "low"


def verify_memo(memo: dict[str, Any], data: VerificationInput) -> None:
    """Run every check, edit the memo in place, fill ``verification``."""
    index = data.index
    log = _Log(data.language, list(data.warnings))
    report = MarkerReport()
    # What the reading stage found in the decisions' texts, before the
    # checks below edit the records.
    reader_verified = sum(
        bool(decision["quote"] and decision.get("quote_verified"))
        + len(decision.get("points") or [])
        + len(decision.get("amounts") or [])
        for decision in memo["case_law"]
    )
    total, verified = _normalize_all_markers(memo, index, report)

    normalized = {
        issue["id"]: (issue["analysis"], issue["conclusion"])
        for issue in memo["issues"]
    }
    for item in _fields(memo):
        checked = check_text(item.get(), index, log)
        item.set(relabel_practice(checked, index, log))
    for decision in memo["case_law"]:
        for field_ in _reader_fields(decision):
            field_.set(_checked_reader_text(field_, index, log, decision))
    statements = _state_gaps(memo, data, log, normalized)
    _scrub_ids(memo, data)
    check_established(memo, data.question, log.add)

    _drop_empty_entries(memo)
    _sync_citations(memo, index.known)
    one_stance(memo, log.add)

    for source_id in report.dropped:
        log.add("warn.citation_dropped", id=source_id)
    for source_id, pinpoint in report.bad_pinpoints:
        log.add("warn.pinpoint_dropped", pinpoint=pinpoint, decision=source_id)
    if report.links_removed:
        log.add("warn.links_removed", count=report.links_removed)
    determined = check_calculation(
        memo,
        calculation_sources(
            memo, index, data.question, forum=data.forum_canton
        ),
        log.add,
        data.language,
    )
    grounds = data.grounds
    if determined:
        grounds = replace(grounds, money=grounds.money | determined)
    check_figures(memo, index, grounds, log)
    for mismatch in rate_mismatches(memo):
        log.add("warn.rate_mismatch", **mismatch.values())
    check_short_deadlines(memo, data.language)
    complete_triggers(memo, data.language)
    settle_confidence(memo, data.forum_canton, data.language)
    quotes = [d for d in memo["case_law"] if d["quote"]]
    memo["verification"] = {
        "citations_total": total,
        "citations_verified": verified,
        "quotes_total": len(quotes),
        "quotes_verified": sum(1 for d in quotes if d["quote_verified"]),
        "reader_total": reader_verified + data.reader_dropped,
        "reader_verified": reader_verified,
        "removed": data.reader_dropped + log.removals,
        "unverified": log.count(UNVERIFIED_KEYS),
        "unsupported_statements": unsupported_statements(memo, statements),
        "warnings": log.warnings,
    }


# A fact is established when at least this share of its words, and every
# number it writes, are in the question.
ESTABLISHED_SHARE = 1 / 3
_FACT_WORD_RE = re.compile(r"[^\W\d_]{4,}")
# Two words are one in another form (« prostituée », « prostitution ») when
# they share their first ESTABLISHED_STEM letters, accents and case aside.
ESTABLISHED_STEM = 6
# How a memo names the client: never a fact the question must state.
_CLIENT_WORDS = frozenset(
    {
        "client",
        "cliente",
        "clients",
        "clientes",
        "klient",
        "klientin",
        "mandant",
        "mandantin",
        "assistito",
        "assistita",
    }
)
_GROUPED_DIGITS_RE = re.compile(
    r"(?<=\d)['\N{RIGHT SINGLE QUOTATION MARK}\s](?=\d{3}\b)"
)


def _fact_numbers(text: str) -> set[str]:
    """The numbers ``text`` writes, « 4,5 » and « 4.5 » alike, « 4'500 »
    one number."""
    text = _GROUPED_DIGITS_RE.sub("", text)
    numbers = set()
    for number in _DIGITS_RE.findall(text):
        value = number.replace(",", ".")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        numbers.add(value)
    return numbers


def _stated(word: str, words: set[str]) -> bool:
    """Whether the question's ``words`` hold ``word``, or the same word in
    another form: the first :data:`ESTABLISHED_STEM` letters of both."""
    if word in words:
        return True
    if len(word) < ESTABLISHED_STEM:
        return False
    stem = word[:ESTABLISHED_STEM]
    return any(other.startswith(stem) for other in words)


def check_established(
    memo: dict[str, Any], question: str, warn: Callable[..., None]
) -> None:
    """Keep a fact the writer gives as established (``facts.established``)
    only when the question states it: every number it writes is in the
    question, and at least :data:`ESTABLISHED_SHARE` of its words of four
    letters or more and its numbers, accents and case aside, are the question's, in any
    form (« prostitution » for « prostituée »: :func:`_stated`); the words
    naming the client (« la cliente ») do not count. A lawyer's review of the G1
    dossier asked to tell what is established from what remains to be
    proven; « 137 jours », computed from « 4,5 mois », is an assumption,
    not a fact the question establishes. The warning is no removal: the
    fact may stand elsewhere in the memo, only its label goes. Without a
    question nothing is checked."""
    facts = memo.get("facts")
    if not isinstance(facts, dict) or not question.strip():
        return
    established = facts.get("established")
    if not established:
        return
    numbers = _fact_numbers(question)
    words = set(_FACT_WORD_RE.findall(fold(question)))
    kept = []
    for fact in established:
        text = re.sub(r"\s+([.,;:])", r"\1", MARKER_RE.sub("", fact))
        own = set(_FACT_WORD_RE.findall(fold(text))) - _CLIENT_WORDS
        figures = _fact_numbers(text)
        # A figure of the question counts as a word of it: « Die Klientin ist
        # 51 Jahre alt » for « unserer Klientin (51) ».
        if (
            own
            and figures <= numbers
            and sum(_stated(word, words) for word in own) + len(figures)
            >= ESTABLISHED_SHARE * (len(own) + len(figures))
        ):
            kept.append(text.strip())
        else:
            warn("warn.established_dropped", fact=text.strip())
    facts["established"] = kept


# Words a short deadline may have (« 30 jours dès la notification »).
SHORT_DEADLINE_WORDS = 8

_DIGITS_RE = re.compile(r"\d+(?:[.,]\d+)?")


def check_short_deadlines(memo: dict[str, Any], language: str) -> None:
    """Keep a step's ``deadline_short`` only when it says no more than its
    checked ``deadline``: at most :data:`SHORT_DEADLINE_WORDS` words,
    every duration and number in it written in the deadline, and the
    deadline not marked to be verified. Otherwise it is ``""`` and the
    renderers show the deadline."""
    flag = t("deadline.to_verify", language)
    for step in [*memo.get("next_steps", []), *memo["procedure"]]:
        short = step.get("deadline_short", "")
        deadline = step.get("deadline", "")
        if short and (
            flag in deadline or not _says_no_more(short.strip(), deadline)
        ):
            step["deadline_short"] = ""


def _says_no_more(short: str, deadline: str) -> bool:
    """Whether ``short`` is a short form of ``deadline``: few words, and
    only durations and numbers the deadline writes."""
    if not deadline or len(short.split()) > SHORT_DEADLINE_WORDS:
        return False
    durations = durations_by_unit(deadline)
    for unit, values in durations_by_unit(short).items():
        if not values <= durations.get(unit, set()):
            return False
    allowed = {
        float(number.replace(",", "."))
        for number in _DIGITS_RE.findall(deadline)
    } | {value for values in durations.values() for value in values}
    return all(
        float(number.replace(",", ".")) in allowed
        for number in _DIGITS_RE.findall(short)
    )


def _scrub_ids(memo: dict[str, Any], data: VerificationInput) -> None:
    """No issue id in what a lawyer reads: the memo's texts and the
    reader's texts about each decision."""
    fields = [*_fields(memo)]
    for decision in memo["case_law"]:
        fields += _reader_fields(decision)
    scrub_issue_ids(
        ((item.get, item.set) for item in fields),
        data.issue_titles,
        data.language,
    )


def calculation_sources(
    memo: dict[str, Any],
    index: SourceIndex,
    question: str,
    forum: str = "",
) -> CalculationSources:
    """What the memo's calculation may rest on: per decision, its verified
    quote and points and the sums awarded the reading checked (with the
    months of wages they amount to); per statute, its text; the question.
    The sums the reading found awarded or claimed in each decision protect
    a figure citing it. A base daily rate a decision states it starts from
    (:func:`~lr_research.content_rules.is_base_rate`) grounds a rate citing
    it too, and gives the decision's base rate when its own award is its
    claimant's case. The multiples of a base a decision awarded (the months
    of wages of its awards) or its verified quote and points state
    (:func:`~lr_research.content_rules.base_multiples`) ground a line
    counted in a base the question does not give; those it awarded on a
    stated basis are also the practice such a line is set against
    (``awarded_multiples``, those of the courts of ``forum``, the forum
    canton, marked). The facts the writer states never ground."""
    texts: dict[str, list[str]] = {}
    amounts: dict[str, frozenset[float]] = {}
    daily: list[DailyRate] = []
    bases: list[DailyRate] = []
    reducing: list[str] = []
    multiples: dict[str, frozenset[tuple[str, float]]] = {}
    awarded: list[AwardedMultiple] = []
    for decision in memo["case_law"]:
        local = bool(forum) and (
            decision.get("level") == "cantonal"
            and decision.get("canton") == forum
        )
        own = [decision["quote"]] if decision.get("quote_verified") else []
        own += [point["quote"] for point in decision.get("points", [])]
        stated = {pair for text in own for pair in base_multiples(text)}
        for text in own:
            if currency_of(text) != "CHF":
                continue
            written: dict[float, bool] = {}
            for value, specific in per_day_rates(text):
                written[value] = written.get(value, True) and specific
            daily += [
                DailyRate(
                    decision["id"], value, "CHF", "", True, None, specific
                )
                for value, specific in sorted(written.items())
            ]
        if any(states_length_reduction(text) for text in own):
            reducing.append(decision["id"])
        found: set[float] = set()
        for amount in decision.get("amounts", []):
            if is_award(amount) or amount.get("kind") == "claimed":
                found.add(float(amount["amount"]))
            if is_base_rate(amount):
                bases.append(_base_rate(decision["id"], amount))
                own.append(
                    f"{amount.get('currency') or 'CHF'} {amount['amount']} "
                    f"— {amount.get('context') or ''}"
                )
            if not is_award(amount):
                continue
            daily += _award_rate(decision["id"], amount)
            own.append(
                f"{amount['currency']} {amount['amount']} — {amount['context']}"
            )
            if amount.get("months"):
                own.append(f"{amount['months']} months")
                stated.add(("month", float(amount["months"])))
                key = basis_key(amount.get("basis") or "")
                if key:
                    awarded.append(
                        AwardedMultiple(
                            decision["id"],
                            "month",
                            float(amount["months"]),
                            key,
                            forum=local,
                        )
                    )
        texts[decision["id"]] = own
        multiples[decision["id"]] = frozenset(stated)
        amounts[decision["id"]] = frozenset(found)
    for source_id, source in index.statutes.items():
        texts[source_id] = [source.article.text]
    return CalculationSources(
        rate_texts=texts,
        question=question,
        amounts=amounts,
        keys={
            source_id: source.keys
            for source_id, source in index.decisions.items()
        },
        daily_rates=tuple(daily),
        length_reduction=tuple(reducing),
        base_rates=tuple(bases),
        multiples=multiples,
        awarded_multiples=tuple(awarded),
        forum=forum,
        dates={
            decision["id"]: str(decision.get("decision_date") or "")[:10]
            for decision in memo["case_law"]
        },
        rejected=tuple(
            (decision["id"], rate)
            for decision in memo["case_law"]
            for rate in sorted(rejected_rates(index.text(decision["id"])))
        ),
    )


def _base_rate(source_id: str, amount: dict[str, Any]) -> DailyRate:
    """The base daily rate a decision states it starts from
    (:func:`~lr_research.content_rules.is_base_rate`)."""
    return DailyRate(
        source_id,
        float(amount["amount"]),
        amount.get("currency") or "CHF",
        basis_key(amount.get("basis") or ""),
        True,
        base=True,
    )


def _award_rate(source_id: str, amount: dict[str, Any]) -> list[DailyRate]:
    """The daily rate of a sum awarded: per day, or a total over its days,
    with the days it was for when the reading found them, and whether its
    context makes it specific to its own case (:func:`specific_rate`)."""
    unit = amount.get("unit")
    if unit == "per_day":
        rate, stated = float(amount["amount"]), True
    elif unit == "total" and amount.get("days"):
        rate, stated = (
            round(float(amount["amount"]) / float(amount["days"]), 2),
            False,
        )
    else:
        return []
    return [
        DailyRate(
            source_id,
            rate,
            amount.get("currency") or "CHF",
            basis_key(amount.get("basis") or ""),
            stated,
            float(amount["days"]) if amount.get("days") else None,
            specific_rate(amount.get("context") or ""),
        )
    ]


def _merge(report: MarkerReport, local: MarkerReport) -> None:
    """Add one text's marker report to the memo's.

    Each text's dropped markers and rejected pinpoints are kept, also when
    an earlier text had the same: each is a removal (``verification.
    removed``); their warnings are deduplicated when logged.
    """
    report.dropped += local.dropped
    report.bad_pinpoints += local.bad_pinpoints
    report.links_removed += local.links_removed


def money_grounds(texts: list[str]) -> set[float]:
    """Every sum of money written next to a currency in ``texts``."""
    values: set[float] = set()
    for text in texts:
        for figure in find_money(text):
            for end in figure.values:
                values |= end
    return values


def question_numbers(question: str) -> set[float]:
    """Every number the lawyer wrote in the question, its sums written in
    words or in thousands included (« quarante mille francs », « 30k »)."""
    values: set[float] = money_values(question)
    for token in re.findall(
        r"\d+(?:['\N{RIGHT SINGLE QUOTATION MARK}]\d{3})*(?:[.,]\d+)?",
        question,
    ):
        values |= number_values(token)
    return values


# What the checks are run against -----------------------------------------------


def decision_source(source_id: str, decision: ReadDecision) -> DecisionSource:
    """A decision read, as the checks see it under ``source_id``."""
    hit = decision.candidate.hit
    twin = decision.candidate.twin
    return DecisionSource(
        id=source_id,
        keys=frozenset(read_keys(decision)),
        text=decision.source_text,
        haystack=name_words(f"{hit.citation} {hit.title}"),
        level=hit.level,
        days=frozenset(day_values(decision.source_text)),
        canton=canton_of(hit),
        read=decision.ok,
        published=decision.published_text,
        docket=(twin.citation or twin.record_key) if twin else "",
    )


def figure_grounds(
    question: str,
    statutes: list[StatuteArticle],
    decisions: list[ReadDecision],
    comparables: list[dict[str, Any]],
) -> Grounds:
    """What grounds the figures written about these sources.

    Parameters
    ----------
    question
        The lawyer's question.
    statutes
        The articles retrieved.
    decisions
        The decisions read.
    comparables
        The comparable awards built from ``decisions``
        (:func:`~lr_research.quantum.build_comparables`).

    Returns
    -------
    Grounds
        Money: the sums written next to a currency in the sources, the
        amounts the reader extracted, the implied daily rates of the sums
        awarded (the engine's own computation) and the numbers of the
        question. Days: the durations of the question and the spans
        between its dates, and the days in the statutes and decisions.
        Estimates: a duration of the question times a daily rate awarded
        ("135 jours x 200 fr."). Factors: the months the statutes state and
        the parts of a month the question's dates leave.
    """
    statute_texts = [article.text for article in statutes]
    asked = question_numbers(question)
    money = (
        money_grounds(
            statute_texts + [decision.source_text for decision in decisions]
        )
        | asked
    )
    foreign = {
        (currency, value)
        for text in statute_texts + [d.source_text for d in decisions]
        for figure in find_money(text)
        if (currency := currency_of(figure.label)) != "CHF"
        for end in figure.values
        for value in end
    }
    for decision in decisions:
        read = {
            (a.currency, round(a.amount, 2))
            for a in decision.amounts
            if a.unit != "percent"
        }
        money |= {value for _, value in read}
        foreign |= {pair for pair in read if pair[0] != "CHF"}
    rates = {
        float(row["daily_rate"])
        for row in comparables
        if row["daily_rate"] is not None and is_award(row)
    }
    money |= {round(rate, 2) for rate in rates}
    asked_days = durations_in_days(question) | date_day_spans(question)
    days = set(asked_days)
    for text in statute_texts + [d.source_text for d in decisions]:
        days |= day_values(text)
    factors = set(month_fractions(question))
    for statute_text in statute_texts:
        factors |= durations_by_unit(statute_text).get("month", set())
        factors |= number_word_values(statute_text)
    return Grounds(
        money=frozenset(money),
        days=frozenset(days),
        question=frozenset(asked),
        estimates=frozenset(
            round(duration * rate, 2)
            for duration in asked_days
            for rate in rates
        ),
        factors=frozenset(factors),
        foreign=frozenset(foreign),
    )


def check_reader_fields(
    decision: dict[str, Any],
    index: SourceIndex,
    language: str,
    issue_titles: dict[str, str] | None = None,
) -> None:
    """Check one decision's reader texts the way the memo's are, in place.

    The holding, relevance, facts and rules of ``decision`` (a case-law
    record whose ``id`` is in ``index``) go through what :func:`verify_memo`
    does to them: markers and links removed; sentences citing a decision or
    an article that neither ``index`` nor the decision's own text contains,
    and sentences with a quotation not found in the decision, removed;
    issue ids replaced by the issue's question (``issue_titles``). For the
    partial results, before the memo exists; the warnings are not kept.
    """
    log = _Log(language)
    _strip_reader_markers(decision)
    for field_ in _reader_fields(decision):
        field_.set(_checked_reader_text(field_, index, log, decision))
    scrub_issue_ids(
        ((item.get, item.set) for item in _reader_fields(decision)),
        issue_titles or {},
        language,
    )
