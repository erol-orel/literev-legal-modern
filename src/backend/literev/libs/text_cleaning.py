"""Make text safe to store in PostgreSQL and to write into Word documents.

Text from court decisions and language models can carry characters that
break the storage or the export layers:

- PostgreSQL rejects NUL (``\\x00``) in text and ``\\u0000`` in ``jsonb``,
  lone UTF-16 surrogates, and the ``NaN`` / ``Infinity`` JSON tokens.
- XML, hence python-docx, rejects the C0 control characters other than tab,
  line feed and carriage return, and the non-characters U+FFFE / U+FFFF.

:func:`clean_text` and :func:`clean_json` remove all of these. Form feeds,
vertical tabs and the separator controls (frequent in text extracted from
PDFs) become a space so the words around them stay apart.
"""

from __future__ import annotations

import math
import re

from typing import Any

_SPACE_LIKE = re.compile(r"[\x0b\x0c\x1c-\x1f]")
_INVALID = re.compile(r"[\x00-\x08\x0e-\x1b\x7f￾￿\ud800-\udfff]")


def clean_text(text: str) -> str:
    """Return ``text`` without characters PostgreSQL or XML reject."""
    return _INVALID.sub("", _SPACE_LIKE.sub(" ", text))


def clean_json(value: Any) -> Any:
    """Return a JSON-safe copy of ``value`` with every string cleaned.

    Dict keys and string values go through :func:`clean_text`; non-finite
    floats become ``None``; tuples become lists; values of other types are
    stored as their (cleaned) string form.
    """
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return clean_text(value)
    if isinstance(value, dict):
        return {
            clean_text(str(key)): clean_json(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [clean_json(item) for item in value]
    return clean_text(str(value))
