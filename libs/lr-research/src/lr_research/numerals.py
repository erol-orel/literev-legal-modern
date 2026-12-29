"""Numbers written in words, in French, German, Italian and English.

One grammar and one evaluator for every reader of numbers (durations, days,
sums of money): « vingt-cinq », « quatre-vingt-dix », « soixante et un »,
« fünfundzwanzig », « hundertzwanzig », « ventotto », « centoventi »,
« twenty-five », « one hundred and twenty ». Everything works on folded text
(:func:`lr_research.text.fold`: lower case, no accents).
"""

from __future__ import annotations

import re

# The value of each part a number in words is made of.
_PARTS: dict[str, float] = {
    # French
    "un": 1,
    "une": 1,
    "deux": 2,
    "trois": 3,
    "quatre": 4,
    "cinq": 5,
    "six": 6,
    "sept": 7,
    "huit": 8,
    "neuf": 9,
    "dix": 10,
    "onze": 11,
    "douze": 12,
    "treize": 13,
    "quatorze": 14,
    "quinze": 15,
    "seize": 16,
    "vingt": 20,
    "vingts": 20,
    "trente": 30,
    "quarante": 40,
    "cinquante": 50,
    "soixante": 60,
    "septante": 70,
    "huitante": 80,
    "octante": 80,
    "nonante": 90,
    "cent": 100,
    "cents": 100,
    "mille": 1e3,
    # German
    "ein": 1,
    "eine": 1,
    "einen": 1,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "funf": 5,
    "sechs": 6,
    "sieben": 7,
    "acht": 8,
    "neun": 9,
    "zehn": 10,
    "elf": 11,
    "zwolf": 12,
    "dreizehn": 13,
    "vierzehn": 14,
    "funfzehn": 15,
    "sechzehn": 16,
    "siebzehn": 17,
    "achtzehn": 18,
    "neunzehn": 19,
    "zwanzig": 20,
    "dreissig": 30,
    "vierzig": 40,
    "funfzig": 50,
    "sechzig": 60,
    "siebzig": 70,
    "achtzig": 80,
    "neunzig": 90,
    "hundert": 100,
    "tausend": 1e3,
    # Italian (a ten loses its last vowel before « uno » and « otto »)
    "uno": 1,
    "due": 2,
    "tre": 3,
    "quattro": 4,
    "cinque": 5,
    "sei": 6,
    "sette": 7,
    "otto": 8,
    "nove": 9,
    "dieci": 10,
    "undici": 11,
    "dodici": 12,
    "tredici": 13,
    "quattordici": 14,
    "quindici": 15,
    "sedici": 16,
    "diciassette": 17,
    "diciotto": 18,
    "diciannove": 19,
    "vent": 20,
    "venti": 20,
    "trent": 30,
    "trenta": 30,
    "quarant": 40,
    "quaranta": 40,
    "cinquant": 50,
    "cinquanta": 50,
    "sessant": 60,
    "sessanta": 60,
    "settant": 70,
    "settanta": 70,
    "ottant": 80,
    "ottanta": 80,
    "novant": 90,
    "novanta": 90,
    "cento": 100,
    "mila": 1e3,
    # English
    "a": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100,
    "thousand": 1e3,
    # Millions
    "million": 1e6,
    "millions": 1e6,
    "millionen": 1e6,
    "milione": 1e6,
    "milioni": 1e6,
}
_PART_RE = re.compile(
    # What joins two parts counts for nothing (« und », not « undici »).
    r"und(?!ici)|and|et|[\s-]+|"
    + "|".join(sorted(_PARTS, key=len, reverse=True))
)

_FR_UNITS = (
    r"(?:deux|trois|quatre|cinq|six|sept|huit|neuf|dix(?:-(?:sept|huit|neuf))?"
    r"|onze|douze|treize|quatorze|quinze|seize)"
)
_FR_TENS = (
    r"(?:quatre[\s-]vingts?|vingt|trente|quarante|cinquante|soixante"
    r"|septante|huitante|octante|nonante)"
)
_FR = rf"(?:{_FR_TENS}(?:[\s-](?:et[\s-](?:une?|onze)|une?|{_FR_UNITS}))?|{_FR_UNITS})"
_FR_FULL = rf"(?:(?:{_FR_UNITS}[\s-])?cents?(?:[\s-](?:et[\s-])?{_FR})?|{_FR})"

_DE_UNITS = r"(?:zwei|drei|vier|funf|sechs|sieben|acht|neun)"
_DE_TENS = (
    r"(?:zwanzig|dreissig|vierzig|funfzig|sechzig|siebzig|achtzig|neunzig)"
)
_DE = (
    rf"(?:(?:(?:ein|{_DE_UNITS})und)?{_DE_TENS}|zehn|elf|zwolf|dreizehn"
    r"|vierzehn|funfzehn|sechzehn|siebzehn|achtzehn|neunzehn"
    rf"|{_DE_UNITS})"
)
_DE_FULL = rf"(?:(?:ein|{_DE_UNITS})?hundert(?:(?:und)?{_DE})?|{_DE})"

_IT_UNITS = r"(?:due|tre|quattro|cinque|sei|sette|otto|nove)"
_IT_STEMS = r"(?:vent|trent|quarant|cinquant|sessant|settant|ottant|novant)"
_IT = (
    rf"(?:{_IT_STEMS}(?:uno?\b|otto\b|[ai]{_IT_UNITS}?)|dieci|undici|dodici"
    r"|tredici|quattordici|quindici|sedici|diciassette|diciotto|diciannove"
    rf"|{_IT_UNITS})"
)
_IT_FULL = rf"(?:{_IT_UNITS}?cento(?:{_IT})?|{_IT})"

_EN_UNITS = r"(?:two|three|four|five|six|seven|eight|nine)"
_EN = (
    r"(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
    rf"(?:[\s-](?:one|{_EN_UNITS}))?|ten|eleven|twelve|thirteen|fourteen"
    rf"|fifteen|sixteen|seventeen|eighteen|nineteen|{_EN_UNITS})"
)
_EN_FULL = (
    rf"(?:(?:(?:an?|one|{_EN_UNITS})\s)?hundred(?:\s(?:and\s)?{_EN})?|{_EN})"
)

#: Any part of a number in words, as a pattern over folded text, for sums of
#: money of any size (« deux cent trente mille », « dreissigtausend »).
NUMBER_PARTS = "|".join(
    sorted((part for part in _PARTS if part != "a"), key=len, reverse=True)
)
#: A number of two or more written in words, below a thousand, as a pattern
#: over folded text; put between word boundaries.
NUMBER_WORDS = rf"(?:{_FR_FULL}\b|{_DE_FULL}\b|{_IT_FULL}\b|{_EN_FULL}\b)"
#: The same, a German word that runs on (« zehntägig », « Dreimonatsfrist »).
GERMAN_NUMBER_WORDS = _DE_FULL


def word_value(words: str) -> float | None:
    """The value of a number in words, folded, or ``None``.

    « quatre-vingt-dix » is 90, « funfundzwanzig » 25, « ventotto » 28,
    « one hundred and twenty » 120, « deux millions » 2'000'000. Hundreds,
    thousands and millions multiply what is before them, the French
    « quatre-vingt » is four twenties, everything else adds up.
    """
    text = words.strip()
    if not text:
        return None
    total = current = 0.0
    position = 0
    before = ""
    while position < len(text):
        match = _PART_RE.match(text, position)
        if match is None:
            return None
        position = match.end()
        part = match.group(0)
        value = _PARTS.get(part)
        if value is None:
            continue
        if value >= 1000:
            total += (current or 1) * value
            current = 0
        elif value == 100:
            current = (current or 1) * 100
        elif before == "quatre" and part in ("vingt", "vingts"):
            current += 76
        else:
            current += value
        before = part
    return total + current or None
