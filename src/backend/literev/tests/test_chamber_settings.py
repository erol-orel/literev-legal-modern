"""``LITEREV_CHAMBER_NAMES``: the Geneva chambers plus the extra sources."""

from __future__ import annotations

import json
import os
import subprocess  # nosec B404
import sys

from pathlib import Path

import pytest

from django.conf import settings

GENEVA = ["chambre_penale", "chambre_civile", "chambre_administrative"]


def _chamber_names(value: str) -> list[str]:
    """``LITEREV_CHAMBER_NAMES`` as the base settings read ``value``."""
    code = (
        "import json, config.settings.base as s; "
        "print(json.dumps(s.LITEREV_CHAMBER_NAMES))"
    )
    result = subprocess.run(  # nosec B603
        [sys.executable, "-c", code],
        cwd=Path(settings.BASE_DIR),
        env={**os.environ, "LITEREV_CHAMBER_NAMES": value},
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # Audit O7: an empty variable (.env rendered from .env.tpl) added
        # an empty source name.
        ("", GENEVA),
        (" ", GENEVA),
        (" ge_cj, ,vd_tc,", [*GENEVA, "ge_cj", "vd_tc"]),
    ],
)
def test_empty_chamber_names_are_dropped(
    value: str, expected: list[str]
) -> None:
    assert _chamber_names(value) == expected
