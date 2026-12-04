"""Find the facts, the reasoning and the operative part of a court decision.

Swiss and ECtHR decisions announce their parts with fixed headings: « En
fait » / « Sachverhalt » / « In fatto », « En droit » / « Erwägungen » /
« In diritto » / « THE LAW », « Par ces motifs » / « Demnach erkennt » /
« Per questi motivi » / « FOR THESE REASONS ». :func:`split_decision` looks
for those headings, the phrasings of individual courts included, and returns
character offsets into the text, so a caller can cut excerpts from a part or
link to it without copying the text.

The splitter is strict on purpose, because a wrong split is worse than none
(the reader would take signatures for the court's order, the viewer would
jump to the wrong place):

- a heading counts only on a line of its own, after optional numbering
  (« I. », « A. », « 3. ») and before an optional colon; a heading may wrap
  over two lines (« Demgemäss / erkennt das Appellationsgericht: »). Words
  that also occur in running text (« prononce », « Droit », « Die Kammer
  erkennt ») count only with a colon or as a paragraph of their own;
- « Par ces motifs, » counts only bare or followed by the deciding body or
  a decision verb (« la Cour d'appel pénale, », « statuant », « visti »),
  and, when its line ends a sentence, only with an operative verb (« la
  Commission DÉCLARE LA REQUÊTE IRRECEVABLE. »); a dispositif quoted from
  a lower court (« a statué comme suit : ») is no heading;
- headings listed in a table of contents (lines that recur later in the
  text or end with a page number) are ignored;
- the reasoning starts at the first reasoning heading that does not merely
  open the facts (« CONSIDÉRANT / En fait : »);
- the facts run from the first facts heading before the reasoning up to the
  reasoning; they are only given when the reasoning is found;
- the operative part starts at the first operative heading after the
  reasoning that lies in the second half of the decision (earlier ones quote
  a lower court or rule on a preliminary point), else at the last one after
  the reasoning; separate opinions appended to an ECtHR judgment are not
  searched; it ends at the signature, the place and date, the appeal
  instructions, an annex, or the outline that entscheidsuche appends to
  some texts;
- a part too short to be real, or an operative part holding most of the
  decision, is dropped.

A part that cannot be placed is ``None``; when no part is found the result
is ``None``. Published ATF/BGE extracts have no operative part.

Every pattern keeps its quantifiers over blanks possessive or bounded, so a
long run of spaces (a PDF layout) costs linear time.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from itertools import pairwise

__all__ = ["DecisionParts", "split_decision"]

Span = tuple[int, int]

_WS = r"[ \t\xa0]"
# Line start and optional numbering ("I.", "A.", "3.", "a)").
_START = rf"^{_WS}*+(?:(?:[IVX]{{1,4}}|[A-Ha-h]|\d{{1,2}})[.)]{_WS}*+)?"
# Optional punctuation, then the end of the line, or a run of no-break
# spaces (Ticino layout: "Per questi motivi,\xa0\xa0\xa0\xa0visti ...").
_END = rf"(?:{_WS}*+[:.,;]?+{_WS}*+\r?$|{_WS}{{0,3}}[:.,;]?\xa0{{3}})"
# One or two lines of a heading sentence, without a colon.
_LINES = r"[^\n:]{1,70}(?:\n[^\n:]{1,70})?"


def _w(phrase: str) -> str:
    """``phrase`` with its spaces matching any whitespace (line wraps too)."""
    return r"\s+".join(phrase.split(" "))


def _spaced(phrase: str) -> str:
    """``phrase``, also letter-spaced (« E n  f a i t », « C O N S ... »).

    Its words stay apart: « en droit » does not match « endroit ».
    """
    words = [
        rf"{_WS}{{0,2}}".join(re.escape(char) for char in word)
        for word in phrase.split(" ")
    ]
    return rf"{_WS}{{1,4}}".join(words)


def _headings(alternatives: list[str]) -> re.Pattern[str]:
    return re.compile(
        rf"{_START}(?:{'|'.join(alternatives)}){_END}",
        re.IGNORECASE | re.MULTILINE,
    )


# Each part has distinctive headings and weak ones, which also occur in
# running text and therefore need a colon or a paragraph of their own.
_FACTS = _headings(
    [
        _spaced("en fait"),
        _w(r"consid[ée]rant en fait"),
        _w(r"faits \((?:r[ée]sum[ée]|extraits)\)"),
        _w(r"faits et proc[ée]dure"),
        _w(r"proc[ée]dure et faits"),
        _w(r"en proc[ée]dure et en fait"),
        _w(r"(?:r[ée]sum[ée]|expos[ée]) des faits"),
        _w(r"statuant en faits?"),
        _w(r"objet de l['\u2019]affaire"),
        "sachverhalt",
        _w(r"sachverhalt \(gek[üu]rzt\)"),
        _w(r"sachverhalt ab seite \d+"),
        "prozessgeschichte",
        "verfahrensgeschichte",
        "tatbestand",
        _w(r"nachdem sich ergeben"),
        _w("in fatto"),
        _w("ritenuto in fatto"),
        _w("considerato in fatto"),
        _spaced("the facts"),
        _w("as to the facts"),
        _w(r"summary of the (?:relevant )?facts"),
        _w("subject matter of the case"),
    ]
)
_WEAK_FACTS = _headings(
    [
        "faits",
        r"proc[ée]dure",
        "fatti",
        "ritenuto",
        rf"(?:der|die|das)\s{{1,20}}{_LINES}\s{{1,20}}entnimmt\s+den\s+akten",
    ]
)
_REASONING = _headings(
    [
        _spaced("en droit"),
        _w(r"consid[ée]rants? en droit"),
        _w(r"consid[ée]rants \(extraits\)"),
        _w(r"consid[ée]rants du jugement"),
        _w(r"extrait des consid[ée]rants"),
        _spaced("considerant"),
        _spaced("considérant"),
        _w(r"faits et droit"),
        _w(r"en fait et en droit"),
        _w(r"statuant en faits? et consid[ée]rant en droit"),
        _w(r"appr[ée]ciation de la cour"),
        _w(r"(?:aus den )?erw[äa]gungen"),
        _w(r"sachverhalt und erw[äa]gungen"),
        _w(r"nachdem sich ergeben und in erw[äa]gung"),
        _w("in rechtlicher hinsicht"),
        "rechtliches",
        _w("in diritto"),
        _w("considerando in diritto"),
        _w("considerato in diritto"),
        _w("ritenuto in diritto"),
        _w(r"considerato,? in fatto ed? in diritto"),
        _w(r"in fatto ed? in diritto"),
        _w("la corte considera in diritto"),
        _w("the law"),
        _w("as to the law"),
        _w(r"the court['\u2019]s assessment"),
    ]
)
_WEAK_REASONING = _headings(
    [
        "droit",
        r"consid[ée]rants?",
        rf"(?:la|le|elle)\s{{1,20}}(?:{_LINES}\s{{1,20}})?"
        r"consid[èe]re(?:\s+en\s+droit)?",
        _w(r"(?:und )?(?:zieht )?in erw[äa]gung"),
        r"erw[äa]gend",
        rf"(?:der|die|das)\s{{1,20}}{_LINES}\s{{1,20}}"
        r"(?:erw[äa]gt|zieht\s+in\s+erw[äa]gung)",
        "diritto",
        "considerando",
    ]
)
# "Par ces motifs" and its translations, P.Q.M. included.
_REASONS = (
    r"(?:(?:par|pour)\s+ces\s+motifs|per\s+(?:questi|i\s+quali)\s+motivi"
    r"|for\s+th(?:ese|ose)\s+reasons|p\.\s?q\.\s?m\.?)"
)
# The clause after "Par ces motifs," names the deciding body or opens with
# a decision verb: "la Cour d'appel pénale,", "statuant à huis clos",
# "visti gli art. 3 CP" -- not "on ne saurait", "le grief doit être
# rejeté" or "I voted against".
_BODY = (
    r"(?:(?:la|le|les|l['\u2019]|il|lo|the)\s{0,3}(?:[^\W\d_]{1,12}\s{1,3})?"
    r"(?:cour|co[^\W\d_]{1,6}is{2,3}io ?n|tribunal|tribunale|chambre|juges?|juridiction"
    r"|autorit[ée]|pr[ée]sidente?|conseil|minist[èe]re|procureure?|corte"
    r"|camera|giudice|pretore|presidente|court|committee)\b"
    r"|(?:et\s{1,3})?(?:statuant|vus?|vues?|en\s+application"
    r"|faisant\s+application|appliquant|visti|vista|visto|in\s+applicazione"
    r"|richiamat[io]|unanimously|by\s+a\s+majority"
    r"|[àa]\s+l['\u2019]unanimit[ée]|prononce|d[ée]cide|arr[êe]te|pronuncia"
    r"|dichiara|decide|decides|holds|declares)\b)"
)
_OPERATIVE = _headings(
    [
        _REASONS,
        # "Par ces motifs . la Commission", "PAR CES MOTIFS ET SOUS CETTE
        # RÉSERVE, LA COUR", "Par ces motifs, et tous moyens de fond
        # réservés, la Commission".
        _REASONS
        + rf"{_WS}{{0,3}}[,.]?(?:\s{{1,3}}(?:et|and)\s[^\n,]{{1,60}}+,)?"
        + rf"\s{{1,3}}{_BODY}[^\n]{{0,160}}+",
        "dispositif",
        "dispositiv",
        "dispositivo",
        _w(
            r"(?:demnach|demgem[äa]ss|es) wird (?:erkannt|beschlossen|verf[üu]gt)"
        ),
        _w(r"dichiara e pronuncia"),
    ]
)
# A "Par ces motifs, ..." line that ends a sentence counts only with an
# operative verb (« la Commission DÉCLARE LA REQUÊTE IRRECEVABLE. »).
_REASONS_PATTERN = re.compile(_REASONS, re.IGNORECASE)
_BODY_PATTERN = re.compile(_BODY, re.IGNORECASE)
_SENTENCE_END = re.compile(r"[.;][ \t\xa0\r]*$")
_OPEN_END = re.compile(r"[,:][ \t\xa0\r]*$")
# Words that open a court's ruling after "Par ces motifs, la Cour".
_DECIDING = re.compile(
    r"\b(?:statuant|vus?|vues?|en application|faisant application|appliquant"
    r"|visti|vista|visto|in applicazione|richiamat[io]|unanimously"
    r"|by a majority|[àa] l['\u2019]unanimit[ée]|[àa] la majorit[ée]|d[ée]lib[ée]r)",
    re.IGNORECASE,
)
# Characters a clause may run on after the deciding body without a ruling
# word, a comma or a colon (« LA COUR PÉNALE DU TRIBUNAL CANTONAL »).
_CLAUSE_REST = 40
_OPERATIVE_VERB = re.compile(
    r"\b(?:d[ée]clare|declares|d[ée]cide|decides|raye|strikes|holds"
    r"|adopt(?:s|ed)?|adopte|dichiara|pronuncia|erkennt)\b",
    re.IGNORECASE,
)
_WEAK_OPERATIVE = _headings(
    [
        "prononce",
        r"d[ée]cide",
        _spaced("décide"),
        r"arr[êe]te",
        r"(?:la\s+|le\s+|l['\u2019])(?:cour|tribunal|chambre|juge|pr[ée]sident|"
        r"commission|autorit[ée])[^\n:]{0,60}\s{1,20}"
        r"(?:arr[êe]te|d[ée]cide|prononce)",
        _w(
            r"(?:demnach|demgem[äa]ss) (?:erkennt|beschliesst|verf[üu]gt|entscheidet)"
        )
        + r"[^\n:]{0,120}+",
        # "Demnach wird in Anwendung von Art. 19 ... StPO / erkannt:"
        r"(?:demnach|demgem[äa]ss|es)\s+wird\b[^:]{0,600}?\b"
        r"(?:erkannt|beschlossen|verf[üu]gt|entschieden)",
        rf"(?:das|die|der)\s{{1,20}}{_LINES}\s{{1,20}}"
        r"(?:erkennt|beschliesst|entscheidet|verf[üu]gt)",
        r"(?:und\s+)?(?:erkennt|erkannt|beschliesst|beschlossen|verf[üu]gt)",
        # Zug: the decision's title word, unnumbered, before the order
        # (Bern numbers a reasoning section « IX. Verfügung »).
        r"(?<![^\n])(?:urteil|beschluss|verf[üu]gung)",
        _w("(?:e )?pronuncia"),
        _w(r"la corte (?:pronuncia|decide)"),
        # "Visti gli art.:   12, 34 segg. CP;" (padded with no-break spaces).
        _w(r"visti gli art(?:icoli|\.)?") + r"(?:[^\n]{0,80}+)?",
    ]
)
# The lower court's dispositif quoted in the reasoning: « Le premier juge a
# statué comme suit : / Par ces motifs, le Tribunal de police : ».
_QUOTED = re.compile(
    r"(?:statu[ée]|ordonn[ée]|prononc[ée]|d[ée]cid[ée]|jug[ée])\s+"
    r"(?:comme suit|ainsi)|(?:ainsi|comme suit)\s+libell[ée]"
    r"|dont le dispositif|dispositif suivant|teneur suivante|wie folgt"
    r"|\bfolgende[nm]? (?:dispositiv|wortlaut)|come segue|seguente dispositivo"
    r"|in the following terms|reads as follows",
    re.IGNORECASE,
)
_QUOTE_WINDOW = 300
# A separate opinion appended to an ECtHR judgment: its own "For these
# reasons" is no operative part.
_OPINION = re.compile(
    rf"^{_WS}*+(?:(?:partly |partially |joint )?(?:dissenting|concurring"
    r"|separate) opinion|opinion (?:(?:en partie |partiellement )?"
    r"(?:dissidente|concordante|s[ée]par[ée]e)|commune)|d[ée]claration du juge"
    r"|declaration of judge)[^\n]{0,200}+$",
    re.IGNORECASE | re.MULTILINE,
)
# The names line above an ECtHR signature (« Claudia Westerdiek Dean
# Spielmann / Greffière Président »).
_ROLE_LINE = re.compile(
    r"(?:deputy |section )?(?:registrar|greffi[eè]re?|secretary"
    r"|secr[ée]taire)\b",
    re.IGNORECASE,
)
# Where the operative part ends: signature, place and date, appeal
# instructions, annex. Searched only after the operative heading.
_CLOSING = re.compile(
    rf"^{_WS}*+(?:"
    + "|".join(
        [
            r"rechtsmittelbelehrung",
            r"rechtsmittel\s*:",
            r"gegen diesen entscheid",
            r"(?:informazione sui )?rimedi giuridici",
            r"ricorso al tribunale federale",
            r"voies de recours",
            r"(?:communication concernant les )?moyens de recours",
            r"au nom d(?:e la|u|es)\b",
            r"im namen de[rs]\b",
            r"namens de[rs]\b",
            r"in nome della\b",
            r"(?:ober|kantons|appellations)gericht des kantons [^\W\d_]+"
            + _END,
            # "APPELLATIONSGERICHT BASEL-STADT" over the signatures.
            r"(?-i:[A-ZÄÖÜ]{3,}GERICHT(?: DES KANTONS)?(?: [A-ZÄÖÜ][A-ZÄÖÜ-]+)+)"
            + _END,
            r"(?:le|la) pr[ée]sente? (?:arr[êe]t|jugement|d[ée]cision|"
            r"prononc[ée])\b[^\n]{0,40}peut",
            r"cet arr[êe]t peut",
            r"done in (?:english|french)",
            r"(?:fait|rendu) en (?:fran[çc]ais|anglais)",
            # "(TRANSLATION)", "(TRADUCTION)" before the other language's
            # version, often garbled by OCR ("1 TRANSLAT/ON I").
            r"[(1I][ \t]?[tr27][r2]a[^\n]{3,11}[)I1]" + _END,
            r"(?:liste des requ[ée]rants|list of applicants|annexe?|appendix)"
            + _END,
            r"(?:le|la) pr[ée]sidente?(?:\s*:|" + _END + ")",
            r"(?:le|la) secr[ée]taire\b",
            r"(?:der|die) (?:vize)?pr[äa]sident(?:in)?(?:\s*:|" + _END + ")",
            r"(?:il|la) (?:vice)?president[ea](?:\s*:[^\n]{0,60}+)?" + _END,
            r"(?:il|la) segretari[oa](?:\s*:[^\n]{0,60}+)?" + _END,
            r"(?:le|la) greffi[eè]re?(?:\s*:[^\n]{0,60}+)?" + _END,
            r"(?:der|die) gerichtsschreiber(?:in)?(?:\s*:[^\n]{0,60}+)?"
            + _END,
            r"(?:il|la) cancellier[ea](?:\s*:[^\n]{0,60}+)?" + _END,
            r"(?:deputy |section )?(?:registrar|greffi[eè]re?|secretary"
            r"|secr[ée]taire)(?: (?:adjointe?|to the (?:commission|first chamber"
            r"|second chamber)))?\s+(?:acting\s+)?pr[ée]sident",
            r"versand" + _END,
            # "Lausanne, le 3 mars 2020", "Zürich, 8. Januar 2013",
            # "Bellinzona, il 1° giugno 2012", "Bern, 30. Juli 2024 Der
            # Präsident i.V.:", not a wrapped line of the operative part
            # ("avere, il 3 luglio 2017 a Stabio", "Lausanne, le 11 février
            # 2012 et l'exécution").
            r"(?-i:[A-ZÄÖÜ])[\w'\u2019-]{0,40}+(?:[ -][\w'\u2019-]{1,40}+)?,"
            r"\s{1,3}(?:le |den |il )?\d{1,2}(?:er|°|º)?\.?\s?"
            r"(?:[^\W\d_]{1,12}|\d{1,2}\.)\s?\d{4}"
            r"(?:[ \t\xa0]{1,3}(?-i:[A-ZÄÖÜ/(-])[^\n]{0,40}+)?" + _END,
        ]
    )
    + ")",
    re.IGNORECASE | re.MULTILINE,
)
# A blank line, or a page number ("- 60 -"), before a heading.
_BLANK_BEFORE = re.compile(
    r"(?:\A|\n)[ \t\xa0]*(?:[-\u2013]?[ \t\xa0]*\d{1,4}[ \t\xa0]*[-\u2013]?)?"
    r"[ \t\xa0\r]*\n[ \t\xa0\r]*\Z"
)
_BLANK_AFTER = re.compile(r"[ \t\xa0\r]*+(?:\n[ \t\xa0\r]*+(?:\n|\Z)|\Z)")
_DIGEST_START = re.compile(r"\n\n\n\t\S")
# A line that does not start with a tab (blank lines aside).
_PLAIN_LINE = re.compile(r"\n(?!\t)[ \xa0\r]*+\S")
# Tables of contents: a title, entries ending with a page number
# ("…………… p. 314"), and the numbering and leaders stripped from an entry
# to compare it with the heading it lists.
_TOC_TITLE = re.compile(
    r"^[ \t\xa0]*+(?:table des mati[èe]res|table of contents|contents"
    r"|sommaire|inhaltsverzeichnis|inhalt|indice)[ \t\xa0:]*+$",
    re.IGNORECASE | re.MULTILINE,
)
_TOC_PAGE = re.compile(
    r"(?:\.{4,}+|…{2,}+|(?:\. ){4,}+|_{4,}+)[ \t\xa0.…]*+"
    r"(?:p\.[ \t\xa0]*+)?\d{1,4}[ \t\xa0]*+$|\bp\.[ \t\xa0]*+\d{1,4}[ \t\xa0]*+$"
)
_TOC_NUMBERING = re.compile(
    r"\(?(?:[IVX]{1,4}|[A-Za-z]|\d{1,3})(?:\.\d+)*+[.)]++\s*+"
)
# A line short enough to be an entry (at most 150 characters).
_TOC_LINE = re.compile(r"^[^\n]{3,150}+$", re.MULTILINE)
_THREE_LETTERS = re.compile(r"[^\W\d_](?:[\W\d_]*+[^\W\d_]){2}")
_TOC_GAP = 300
_TOC_MIN_ENTRIES = 4
# Without a title or page numbers, a run needs this many entries, making
# up this share of its lines.
_TOC_MIN_DENSE = 8
_TOC_DENSITY = 0.8
# The headings such a run lists stand this many times further apart than
# its entries (a repeated passage recurs as close together).
_TOC_SPREAD = 10
_FILLED_LINE = re.compile(r"^[ \t\xa0]*+\S", re.MULTILINE)
# A facts heading this close after a reasoning heading means the latter
# opens the whole decision (« CONSIDÉRANT / En fait : »).
_OPENING_GAP = 300
# A reasoning heading naming the law, whitespace removed (« Endroit »).
_LAW = re.compile(r"droit|diritto|law|rechtlich", re.IGNORECASE)
# Minimum plausible sizes; an operative part may not hold most of the text.
_MIN_FACTS = 150
_MIN_REASONING = 400
_MAX_OPERATIVE_SHARE = 0.5
_MAX_OPERATIVE_SHORT = 6000
_SIGNATURE_NAMES = 80


@dataclass(frozen=True, slots=True)
class DecisionParts:
    """Character spans ``(start, end)`` of a decision's parts.

    Each span is an offset pair into the text given to
    :func:`split_decision` (Python string indexes, i.e. Unicode code
    points); ``None`` means the part was not found.

    Parameters
    ----------
    facts
        The facts and the procedural history.
    reasoning
        The court's reasoning (considérants, Erwägungen, considerandi).
    operative
        The operative part (dispositif, Dispositiv, dispositivo), up to the
        signature or the appeal instructions.
    """

    facts: Span | None = None
    reasoning: Span | None = None
    operative: Span | None = None

    def as_dict(self) -> dict[str, list[int]]:
        """The found parts as ``{"facts": [start, end], ...}`` (JSON-ready)."""
        parts = {
            "facts": self.facts,
            "reasoning": self.reasoning,
            "operative": self.operative,
        }
        return {name: list(span) for name, span in parts.items() if span}


def _body_end(text: str) -> int:
    """Where the decision ends: before an appended outline, if any.

    entscheidsuche appends an outline to some texts (most Zurich ones): it
    starts after two blank lines and every line of it starts with a tab.
    """
    plain_until = -1
    for match in _DIGEST_START.finditer(text):
        if match.start() < plain_until:
            continue
        plain = _PLAIN_LINE.search(text, match.start() + 1)
        if plain is None:
            return match.start()
        plain_until = plain.start()
    return len(text)


def _toc_key(line: str) -> tuple[str, bool]:
    """A line without numbering, page number and case, for comparing.

    Returns the key and whether the line ends with a page number.
    """
    line = line.strip()
    page = _TOC_PAGE.search(line) if line[-1:].isdigit() else None
    if page is not None:
        line = line[: page.start()]
    numbering = _TOC_NUMBERING.match(line)
    if numbering is not None:
        line = line[numbering.end() :]
    key = " ".join(line.casefold().split()).rstrip(" :.,;")
    return key, page is not None


def _toc_spans(text: str, end: int) -> list[Span]:
    """The tables of contents in ``text[:end]``.

    An entry is a line that ends with a page number, or a short line that
    recurs later in the text as a line (the heading it lists). A table of
    contents is a run of at least ``_TOC_MIN_ENTRIES`` entries, each within
    ``_TOC_GAP`` characters of the next, that a title (« TABLE DES
    MATIÈRES ») opens, whose entries end with page numbers, or whose lines
    are nearly all entries listing headings spread far apart (the outline
    HUDOC puts before a judgment). Scattered recurring lines are no table
    of contents (wrapped lines recur in long decisions), nor is a passage
    the text repeats. Under a title, a long entry may separate two entries
    by up to twice the gap.
    """
    lines: list[tuple[int, int, str, bool]] = []
    for line in _TOC_LINE.finditer(text, 0, end):
        key, paged = _toc_key(line.group())
        if _THREE_LETTERS.search(key):
            lines.append((line.start(), line.end(), key, paged))
    # Where each line recurs next, if it does.
    following: dict[str, int] = {}
    entries: list[tuple[int, int, bool, int | None]] = []
    for start, stop, key, paged in reversed(lines):
        recurs = following.get(key)
        following[key] = start
        if paged or recurs is not None:
            entries.append((start, stop, paged, recurs))
    entries.reverse()
    spans: list[Span] = []
    first = 0
    while first < len(entries):
        last = first
        while (
            last + 1 < len(entries)
            and entries[last + 1][0] - entries[last][1] <= _TOC_GAP
        ):
            last += 1
        run_start, run_end = entries[first][0], entries[last][1]
        count = last - first + 1
        title = None
        for title in _TOC_TITLE.finditer(
            text, max(0, run_start - _TOC_GAP), run_start
        ):
            pass
        with_pages = sum(entry[2] for entry in entries[first : last + 1])
        listed = [entry[3] for entry in entries[first : last + 1] if entry[3]]
        apart = sorted(abs(b - a) for a, b in pairwise(listed))
        dense = (
            count >= _TOC_MIN_DENSE
            and count
            >= _TOC_DENSITY
            * len(_FILLED_LINE.findall(text, run_start, run_end))
            and len(apart) >= 2
            and apart[len(apart) // 2] * count
            >= _TOC_SPREAD * (run_end - run_start)
        )
        if count >= _TOC_MIN_ENTRIES and (
            title is not None or with_pages >= _TOC_MIN_ENTRIES or dense
        ):
            while (
                title is not None
                and last + 1 < len(entries)
                and entries[last + 1][0] - entries[last][1] <= 2 * _TOC_GAP
            ):
                last += 1
            spans.append(
                (title.start() if title else run_start, entries[last][1])
            )
        first = last + 1
    return spans


def _stands_alone(text: str, match: re.Match[str]) -> bool:
    """A weak heading ends with a colon or is a paragraph of its own."""
    if match.group(0).rstrip(" \t\xa0\r").endswith(":"):
        return True
    before = text[max(0, match.start() - 80) : match.start()]
    return bool(
        (match.start() == 0 or _BLANK_BEFORE.search(before))
        and _BLANK_AFTER.match(text, match.end())
    )


def _find(
    strong: re.Pattern[str],
    weak: re.Pattern[str],
    text: str,
    start: int,
    end: int,
    toc: list[Span],
) -> list[re.Match[str]]:
    """Heading matches between ``start`` and ``end`` outside ``toc``."""
    found = list(strong.finditer(text, start, end))
    found += [
        match
        for match in weak.finditer(text, start, end)
        if _stands_alone(text, match)
    ]
    return sorted(
        (
            match
            for match in found
            if not any(a <= match.start() < b for a, b in toc)
        ),
        key=lambda match: match.start(),
    )


def _heading_start(text: str, match: re.Match[str]) -> int:
    """Offset of the heading's first visible character."""
    start = match.start()
    while start < match.end() and text[start].isspace():
        start += 1
    return start


def _is_operative_heading(text: str, match: re.Match[str]) -> bool:
    """Not a sentence of the reasoning, nor a lower court's dispositif."""
    line = match.group(0)
    reasons = _REASONS_PATTERN.search(line)
    if reasons is not None:
        clause = line[reasons.end() :].strip(" \t\xa0\r,:;.")
        if (
            clause
            and not _OPERATIVE_VERB.search(clause)
            and not _DECIDING.search(clause)
        ):
            # « Pour ces motifs, la Cour évalue à 180 le nombre d'heures »
            # is a sentence of the reasoning.
            body = _BODY_PATTERN.search(clause)
            rest = (clause[body.end() :] if body else clause).strip(" ,.:;")
            if rest and (
                _SENTENCE_END.search(line)
                or (len(rest) > _CLAUSE_REST and not _OPEN_END.search(line))
            ):
                return False
    before = text[max(0, match.start() - _QUOTE_WINDOW) : match.start()]
    return _QUOTED.search(before) is None


def _closing(text: str, start: int, end: int) -> int:
    """Where the operative part whose heading ends at ``start`` ends."""
    closing = _CLOSING.search(text, start, end)
    if closing is None:
        return end
    stop = _heading_start(text, closing)
    if _ROLE_LINE.match(text, stop):
        # The signatories' names stand on the line above their roles
        # (capitalised words and particles, no ruling « DECLARES ... »).
        head = text[start:stop].rstrip()
        line_start = head.rfind("\n") + 1
        names = head[line_start:]
        if (
            line_start > 0
            and 0 < len(names.strip()) <= _SIGNATURE_NAMES
            and not names.rstrip().endswith((".", ":", ";"))
            and not any(char.isdigit() for char in names)
            and not _OPERATIVE_VERB.search(names)
            and all(
                word[:1].isupper() or len(word) <= 3 for word in names.split()
            )
        ):
            stop = start + line_start
    return stop


def _operative(
    text: str,
    after: int,
    end: int,
    has_reasoning: bool,
    other_headings: list[re.Match[str]],
    toc: list[Span],
) -> Span | None:
    """The operative part: its heading after ``after``, up to a closing.

    A distinctive facts or reasoning heading standing alone after it also
    ends it (the other language's version follows some ECtHR Commission
    decisions).
    """
    candidates = [
        match
        for match in _find(_OPERATIVE, _WEAK_OPERATIVE, text, after, end, toc)
        if _is_operative_heading(text, match)
    ]
    second_half = [m for m in candidates if m.start() >= end / 2]
    if second_half:
        heading = second_half[0]
    elif candidates and has_reasoning:
        heading = candidates[-1]
    else:
        return None
    start = _heading_start(text, heading)
    stop = min(
        [_closing(text, heading.end(), end)]
        + [
            _heading_start(text, other)
            for other in other_headings
            if other.start() >= heading.end()
        ]
    )
    size = stop - start
    if size <= 0 or (
        size > _MAX_OPERATIVE_SHORT and size > _MAX_OPERATIVE_SHARE * end
    ):
        return None
    return (start, stop)


def split_decision(text: str) -> DecisionParts | None:
    """Locate the facts, the reasoning and the operative part of a decision.

    Parameters
    ----------
    text
        The decision's full text (French, German, Italian or English).

    Returns
    -------
    DecisionParts | None
        The spans found (offsets into ``text``), or ``None`` when no part
        could be placed.
    """
    if not text:
        return None
    end = _body_end(text)
    toc = _toc_spans(text, end)
    facts_headings = _find(_FACTS, _WEAK_FACTS, text, 0, end, toc)
    reasoning_headings = _find(_REASONING, _WEAK_REASONING, text, 0, end, toc)

    def opens_facts(heading: re.Match[str]) -> bool:
        return any(
            heading.start() <= facts.start() <= heading.end() + _OPENING_GAP
            for facts in facts_headings
        )

    reasoning = reasoning_headings[0] if reasoning_headings else None
    if reasoning is not None and opens_facts(reasoning):
        # « CONSIDÉRANT / En fait : ... En droit : »: the reasoning starts
        # at the heading naming the law. Without one, the court files its
        # facts under the reasoning (« zieht in Erwägung: I. Prozess-
        # geschichte »), and a later « Erwägungen » is a subheading.
        reasoning = next(
            (
                heading
                for heading in reasoning_headings[1:]
                if not opens_facts(heading)
                and _LAW.search(re.sub(r"\s+", "", heading.group(0)))
            ),
            reasoning,
        )
    if reasoning is not None:
        opinion = _OPINION.search(text, reasoning.end(), end)
        if opinion is not None and not any(
            a <= opinion.start() < b for a, b in toc
        ):
            end = opinion.start()
    operative = _operative(
        text,
        reasoning.end() if reasoning else 0,
        end,
        reasoning is not None,
        [
            heading
            for pattern in (_FACTS, _REASONING)
            for heading in pattern.finditer(text, 0, end)
            if _stands_alone(text, heading)
        ],
        toc,
    )
    reasoning_span = facts = None
    if reasoning is not None:
        start = _heading_start(text, reasoning)
        stop = operative[0] if operative else end
        if stop - start >= _MIN_REASONING:
            reasoning_span = (start, stop)
        facts_heading = next(
            (h for h in facts_headings if h.start() < reasoning.start()), None
        )
        if reasoning_span and facts_heading is not None:
            facts_start = _heading_start(text, facts_heading)
            if start - facts_start >= _MIN_FACTS:
                facts = (facts_start, start)
    if not (facts or reasoning_span or operative):
        return None
    return DecisionParts(facts, reasoning_span, operative)
