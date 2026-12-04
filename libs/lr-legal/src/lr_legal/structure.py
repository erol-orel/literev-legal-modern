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
- the reasoning starts at the first reasoning heading that does not merely
  open the facts (« CONSIDÉRANT / En fait : »);
- the facts run from the first facts heading before the reasoning up to the
  reasoning; they are only given when the reasoning is found;
- the operative part starts at the first operative heading after the
  reasoning that lies in the second half of the decision (earlier ones quote
  a lower court or rule on a preliminary point), else at the last one after
  the reasoning; it ends at the signature, the place and date, the appeal
  instructions, or the outline that entscheidsuche appends to some texts;
- a part too short to be real, or an operative part holding most of the
  decision, is dropped.

A part that cannot be placed is ``None``; when no part is found the result
is ``None``. Published ATF/BGE extracts have no operative part.
"""

from __future__ import annotations

import re

from dataclasses import dataclass

__all__ = ["DecisionParts", "split_decision"]

Span = tuple[int, int]

_WS = r"[ \t\xa0]"
# Line start and optional numbering ("I.", "A.", "3.", "a)").
_START = rf"^{_WS}*(?:(?:[IVX]{{1,4}}|[A-Ha-h]|\d{{1,2}})[.)]{_WS}*)?"
# Optional punctuation, then the end of the line, or a run of no-break
# spaces (Ticino layout: "Per questi motivi,\xa0\xa0\xa0\xa0visti ...").
_END = rf"{_WS}*[:.,;]?(?:{_WS}*\r?$|\xa0{{3,}})"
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
    ]
)
_WEAK_FACTS = _headings(
    [
        "faits",
        r"proc[ée]dure",
        "fatti",
        "ritenuto",
        rf"(?:der|die|das)\s+{_LINES}\s+entnimmt\s+den\s+akten",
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
    ]
)
_WEAK_REASONING = _headings(
    [
        "droit",
        r"consid[ée]rants?",
        rf"(?:la|le|elle)\s+(?:{_LINES}\s+)?consid[èe]re(?:\s+en\s+droit)?",
        _w(r"(?:und )?(?:zieht )?in erw[äa]gung"),
        r"erw[äa]gend",
        rf"(?:der|die|das)\s+{_LINES}\s+(?:erw[äa]gt|zieht\s+in\s+erw[äa]gung)",
        "diritto",
        "considerando",
    ]
)
# "Par ces motifs, la Cour d'appel pénale," / "Per questi motivi, il
# Tribunale federale pronuncia:" -- but not "Pour ces motifs, le prévenu ..."
_CLAUSE = r"(?:[ \t\xa0]*,[^\n]{0,80}[,:])?"
_OPERATIVE = _headings(
    [
        _w("par ces motifs") + _CLAUSE,
        _w("pour ces motifs") + _CLAUSE,
        _w("per questi motivi") + _CLAUSE,
        _w("per i quali motivi") + _CLAUSE,
        _w("for these reasons") + _CLAUSE,
        "dispositif",
        "dispositiv",
        "dispositivo",
        _w(
            r"(?:demnach|demgem[äa]ss|es) wird (?:erkannt|beschlossen|verf[üu]gt)"
        ),
        _w(r"dichiara e pronuncia"),
    ]
)
_WEAK_OPERATIVE = _headings(
    [
        _w("par ces motifs") + r"[^\n]{0,80}",
        # "Pour ces motifs, la Commission", not "Pour ces motifs, les
        # conclusions ... doivent être rejetées".
        _w("pour ces motifs")
        + r",?\s+(?:la|le|l['\u2019])\s*(?:cour|commission|tribunal|chambre|juge|"
        r"autorit[ée])\b[^\n]{0,60}",
        _w("per questi motivi") + r"[^\n]{0,80}",
        _w("per i quali motivi") + r"[^\n]{0,80}",
        _w("for these reasons") + r"[^\n]{0,80}",
        "prononce",
        r"d[ée]cide",
        _spaced("décide"),
        r"arr[êe]te",
        r"(?:la\s+|le\s+|l['\u2019])(?:cour|tribunal|chambre|juge|pr[ée]sident|"
        r"commission|autorit[ée])[^\n:]{0,60}\s+(?:arr[êe]te|d[ée]cide|prononce)",
        _w(
            r"(?:demnach|demgem[äa]ss) (?:erkennt|beschliesst|verf[üu]gt|entscheidet)"
        )
        + r"[^\n:]{0,120}",
        # "Demnach wird in Anwendung von Art. 19 ... StPO / erkannt:"
        r"(?:demnach|demgem[äa]ss|es)\s+wird\b[^:]{0,600}?\b"
        r"(?:erkannt|beschlossen|verf[üu]gt|entschieden)",
        rf"(?:das|die|der)\s+{_LINES}\s+"
        r"(?:erkennt|beschliesst|entscheidet|verf[üu]gt)",
        r"(?:und\s+)?(?:erkennt|erkannt|beschliesst|beschlossen|verf[üu]gt)",
        # Zug: the decision's title word, unnumbered, before the order
        # (Bern numbers a reasoning section « IX. Verfügung »).
        r"(?<![^\n])(?:urteil|beschluss|verf[üu]gung)",
        _w("(?:e )?pronuncia"),
        _w(r"la corte (?:pronuncia|decide)"),
        _w(r"visti gli art(?:icoli|\.)?") + r"[^\n]{0,80}",
    ]
)
# Where the operative part ends: signature, place and date, appeal
# instructions. Searched only after the operative heading.
_CLOSING = re.compile(
    rf"^{_WS}*(?:"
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
            r"(?:le|la) pr[ée]sente? (?:arr[êe]t|jugement|d[ée]cision|"
            r"prononc[ée])\b[^\n]{0,40}peut",
            r"cet arr[êe]t peut",
            r"done in (?:english|french)",
            r"(?:fait|rendu) en (?:fran[çc]ais|anglais)",
            # "(TRANSLATION)", "(TRADUCTION)" before the other language's
            # version, often garbled by OCR ("1 TRANSLAT/ON I").
            r"[(1I][ \t]?[tr27][r2]a[^\n]{3,11}[)I1]" + _END,
            r"(?:le|la) pr[ée]sidente?\s*:",
            r"(?:der|die) (?:vize)?pr[äa]sident(?:in)?\s*:",
            r"(?:il|la) (?:vice)?president[ea](?:\s*:[^\n]{0,60})?" + _END,
            r"(?:il|la) segretari[oa](?:\s*:[^\n]{0,60})?" + _END,
            r"(?:le|la) greffi[eè]re?(?:\s*:[^\n]{0,60})?" + _END,
            r"(?:der|die) gerichtsschreiber(?:in)?(?:\s*:[^\n]{0,60})?" + _END,
            r"(?:il|la) cancellier[ea](?:\s*:[^\n]{0,60})?" + _END,
            r"(?:registrar|greffier|secretary)\s+(?:acting\s+)?pr[ée]sident",
            r"versand" + _END,
            # "Lausanne, le 3 mars 2020", "Zürich, 8. Januar 2013"
            r"[A-ZÄÖÜ][\w'\u2019-]+(?:[ -][\w'\u2019-]+)?,\s+(?:le |den |il )?\d{1,2}"
            r"(?:er)?\.?\s?(?:[^\W\d_]+|\d{1,2}\.)\s?\d{4}" + _END,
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
_BLANK_AFTER = re.compile(r"[ \t\xa0\r]*(?:\n[ \t\xa0\r]*(?:\n|\Z)|\Z)")
_DIGEST_START = re.compile(r"\n\n\n\t\S")
# A line that does not start with a tab (blank lines aside).
_PLAIN_LINE = re.compile(r"\n(?!\t)[ \xa0\r]*\S")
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


@dataclass(frozen=True, slots=True)
class DecisionParts:
    """Character spans ``(start, end)`` of a decision's parts.

    Each span is an offset pair into the text given to
    :func:`split_decision`; ``None`` means the part was not found.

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
) -> list[re.Match[str]]:
    """Heading matches between ``start`` and ``end``, in text order."""
    found = list(strong.finditer(text, start, end))
    found += [
        match
        for match in weak.finditer(text, start, end)
        if _stands_alone(text, match)
    ]
    return sorted(found, key=lambda match: match.start())


def _heading_start(text: str, match: re.Match[str]) -> int:
    """Offset of the heading's first visible character."""
    start = match.start()
    while start < match.end() and text[start].isspace():
        start += 1
    return start


def _operative(
    text: str,
    after: int,
    end: int,
    has_reasoning: bool,
    other_headings: list[re.Match[str]],
) -> Span | None:
    """The operative part: its heading after ``after``, up to a closing.

    A distinctive facts or reasoning heading standing alone after it also
    ends it (the other language's version follows some ECtHR Commission
    decisions).
    """
    candidates = _find(_OPERATIVE, _WEAK_OPERATIVE, text, after, end)
    second_half = [m for m in candidates if m.start() >= end / 2]
    if second_half:
        heading = second_half[0]
    elif candidates and has_reasoning:
        heading = candidates[-1]
    else:
        return None
    start = _heading_start(text, heading)
    closing = _CLOSING.search(text, heading.end(), end)
    stop = min(
        [_heading_start(text, closing) if closing else end]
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
    facts_headings = _find(_FACTS, _WEAK_FACTS, text, 0, end)
    reasoning_headings = _find(_REASONING, _WEAK_REASONING, text, 0, end)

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
