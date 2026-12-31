"""Language detection for Swiss decisions."""

from __future__ import annotations

from lingua import Language, LanguageDetectorBuilder

# English is told apart too, to answer that a text is in none of the three.
_CODES = {
    Language.FRENCH: "fr",
    Language.GERMAN: "de",
    Language.ITALIAN: "it",
}
_detector = LanguageDetectorBuilder.from_languages(
    Language.ENGLISH, *_CODES
).build()


def detect_language(text: str) -> str | None:
    """Detect a text's language: ``fr``, ``de`` or ``it``, else ``None``.

    Parameters
    ----------
    text : str
        The text to inspect.

    Returns
    -------
    str | None
        The two-letter code, or ``None`` for another language.
    """
    detected = _detector.detect_language_of(text)
    return None if detected is None else _CODES.get(detected)
