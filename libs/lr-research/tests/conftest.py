"""Pytest fixtures for the research engine tests.

The fakes and the fixture corpus live in ``research_fixtures``; this
directory is put on ``sys.path`` so the test modules can import it under
both pytest import modes (the root configuration uses ``importlib``).
"""

from __future__ import annotations

import sys

from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from research_fixtures import (
    ART_5_CEDH,
    ART_51,
    ART_396,
    ART_429,
    ART_430,
    ART_431,
    FakeLLM,
    FakeStatutes,
    StoredDecision,
    french_corpus,
    plan_response,
    reading_response,
    writing_response,
)


@pytest.fixture
def corpus() -> list[StoredDecision]:
    return french_corpus()


@pytest.fixture
def statutes() -> FakeStatutes:
    return FakeStatutes(
        [ART_429, ART_430, ART_431, ART_396, ART_51, ART_5_CEDH]
    )


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM(
        planning=lambda system, user: plan_response(),
        reading=reading_response,
        writing=writing_response,
    )
