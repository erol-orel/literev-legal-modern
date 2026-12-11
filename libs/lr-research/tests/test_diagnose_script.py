"""Tests of ``scripts/diagnose_gold.py`` (why a gold decision is missed).

The Elasticsearch probe (``literev.libs.research.gold_probe``) is tested in
the app suite; here a fake prober answers, and the script's replay, causes
and report are checked.
"""

from __future__ import annotations

import importlib.util
import json
import sys

from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

import pytest

from research_fixtures import FakeCaseLaw, french_corpus

from lr_research import ResearchOptions, case_law
from lr_research.case_law import Search
from lr_research.model import RegimeChange

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "diagnose_gold.py"
PLAN = (
    ROOT
    / "scripts"
    / "retrieval_plans"
    / "G1-crim-detention-compensation.json"
)


@pytest.fixture(scope="module")
def script() -> ModuleType:
    if not SCRIPT.exists():
        pytest.skip("scripts/diagnose_gold.py is not in this checkout")
    spec = importlib.util.spec_from_file_location("diagnose_gold", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["diagnose_gold"] = module
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class Document:
    source: str
    level: str
    index: str
    doc_id: str
    record_key: str
    language: str
    date: str
    citation: str


@dataclass
class Probe:
    in_scope: bool
    rank: int | None = None
    unfiltered: bool = False
    lenient: bool = False
    loose: bool = False
    words: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)
    needed: int = 1
    error: str = ""


Answer = Callable[[Search], Probe]


class FakeProber:
    """Locates the gold decisions listed and answers each search's probe."""

    def __init__(self, answers: dict[str, tuple[Document, Answer]]) -> None:
        self.answers = answers
        self.probed: list[str] = []

    def locate(self, key: str, label: str) -> list[Document]:
        known = self.answers.get(key)
        return [] if known is None else [known[0]]

    def probe(self, decision: Document, searches: list[Search]) -> list[Probe]:
        self.probed.append(decision.record_key)
        answer = next(
            a for d, a in self.answers.values() if d.doc_id == decision.doc_id
        )
        return [answer(search) for search in searches]


def _document(record_key: str, language: str = "fr") -> Document:
    return Document(
        source="atf",
        level="federal",
        index="atf_v2",
        doc_id=record_key,
        record_key=record_key,
        language=language,
        date="2010-01-01",
        citation=record_key.replace("_", " "),
    )


def _replay(script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(case_law, "MAX_SEARCHES", 12)
    options = ResearchOptions()
    raw = json.loads(PLAN.read_text(encoding="utf-8"))
    plan = script.replay_retrieval.build_plan(raw, options)
    result = script.replay_retrieval.replay(
        plan, FakeCaseLaw(french_corpus()), options
    )
    return plan, result


GOLD = [
    "ATF 143 IV 339",
    "ATF 101 I 1",
    "ATF 102 II 2",
    "ATF 103 III 3",
    "ATF 104 IV 4",
    "ATF 105 V 5",
    "ATF 106 I 6",
    "ATF 107 II 7",
]


def _prober(dropped: set[Search]) -> FakeProber:
    def terms(search: Search) -> Probe:
        return Probe(
            True,
            lenient=True,
            words=["429", "CPP", "journalier"],
            present=["429", "CPP"],
            needed=2 if "journalier" in search.query else 3,
        )

    return FakeProber(
        {
            "atf:143:IV:339": (
                _document("ATF_143_IV_339"),
                lambda search: Probe(True, rank=1),
            ),
            "atf:102:II:2": (_document("ATF_102_II_2"), terms),
            "atf:103:III:3": (
                _document("ATF_103_III_3"),
                lambda search: Probe(
                    True, rank=2 if search in dropped else None
                ),
            ),
            "atf:104:IV:4": (
                _document("ATF_104_IV_4"),
                lambda search: Probe(True, rank=50),
            ),
            "atf:105:V:5": (
                _document("ATF_105_V_5", "de"),
                lambda search: Probe(True, unfiltered=True),
            ),
            "atf:106:I:6": (
                _document("ATF_106_I_6"),
                lambda search: Probe(True, words=["bail"], present=[]),
            ),
            "atf:107:II:7": (
                _document("ATF_107_II_7"),
                lambda search: Probe(False),
            ),
        }
    )


def test_each_gold_decision_gets_its_cause(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan, result = _replay(script, monkeypatch)
    assert result.dropped
    dropped = set(result.dropped)
    replay = script.replay_retrieval.score(
        "G1", "plan.json", plan, result, GOLD
    )
    prober = _prober(dropped)

    diagnoses = script.diagnose("G1", plan, result, replay, prober)

    assert [d.cause for d in diagnoses] == [
        "read",
        "missing",
        "terms",
        "dropped",
        "depth",
        "language",
        "no-match",
        "scope",
    ]
    read, missing, terms, drop, depth, language, nothing, scope = diagnoses
    assert read.searches and all(o.rank == 1 for o in read.searches)
    # The run searches know where the engine kept the decision.
    assert any(o.returned == 1 for o in read.searches if o.ran)
    assert missing.documents == [] and missing.searches == []
    assert "has 2/3 words, needs 2; lacks journalier" in terms.detail
    assert "but the cap dropped it" in drop.detail
    assert all(not o.ran for o in drop.searches if o.rank is not None)
    assert "best rank 50" in depth.detail
    assert language.detail.startswith("tagged de:")
    assert "none of" in nothing.detail and "lacks bail" in nothing.detail
    assert scope.searches == []
    # The probes covered every run and dropped keyword search.
    probed = script.probed_searches(result)
    assert len(probed) == len(result.searches) + len(result.dropped)


def test_the_report_has_one_line_per_decision_and_a_summary(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan, result = _replay(script, monkeypatch)
    replay = script.replay_retrieval.score(
        "G1", "plan.json", plan, result, GOLD
    )
    diagnoses = script.diagnose(
        "G1", plan, result, replay, _prober(set(result.dropped))
    )

    lines = [script.format_diagnosis(d, 15) for d in diagnoses]

    assert lines[0].startswith("G1 ATF 143 IV 339 ")
    assert "federal fr 2010-01-01 atf:ATF_143_IV_339" in lines[0]
    assert " pool y read y " in lines[0]
    assert lines[1] == "G1 ATF 101 I 1      missing: in no case-law index"
    assert f"match 0/{len(result.searches)} dropped " in lines[3]
    summary = script.format_summary(diagnoses)
    assert summary.splitlines()[0] == (
        "causes over 8 gold decisions: missing 1, read 1, dropped 1, "
        "depth 1, language 1, terms 1, no-match 1, scope 1"
    )
    assert "  terms: G1 ATF 102 II 2" in summary
    header = script.format_header("G1", "plan.json", plan, result, 1.25)
    assert header.startswith(
        f"G1 (plan.json): {len(result.searches)} searches run, "
        f"{len(result.dropped)} dropped, forum GE, kept per level up to "
    )
    assert header.endswith(", 1.2 s")


def test_found_decisions_are_placed_before_any_probe(
    script: ModuleType,
) -> None:
    diagnosis = script.GoldDiagnosis(
        case="G3",
        label="ATF 140 III 496",
        key="atf:140:III:496",
        documents=[],
        rank=35,
        level_rank=12,
        search_rank=4,
    )

    assert script.classify(diagnosis, {})[0] == "fused-low"
    diagnosis.pool = True
    cause, detail = script.classify(diagnosis, {})
    assert cause == "pool"
    assert detail.startswith(
        "fused rank 35, 12 in its level, best single-search rank 4"
    )


def test_a_decision_before_a_regime_change_is_flagged(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan, _ = _replay(script, monkeypatch)
    documents = [_document("ATF_1")]
    assert not script.former_law(plan, documents)
    plan.regime_changes = [RegimeChange("CPP", "2011-01-01")]
    assert script.former_law(plan, documents)
    assert not script.former_law(plan, [])


def test_the_django_prober_takes_one_port_from_the_replay_factory(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The replay's django_ports gives a factory (one port per plan): the
    # prober refused it as no Elasticsearch adapter (candidate F).
    class Adapter:
        pass

    port = Adapter()
    monkeypatch.setattr(
        script.replay_retrieval,
        "django_ports",
        lambda rerank, dense=None: (lambda: port, None),
    )
    fakes = {
        "literev.libs.research.case_law": {
            "ElasticsearchCaseLawSearch": Adapter
        },
        "literev.libs.research.es_client": {
            "elasticsearch_client": lambda: "es"
        },
        "literev.libs.research.gold_probe": {
            "GoldProbe": lambda client, adapter: (client, adapter)
        },
    }
    for name in ("literev", "literev.libs", "literev.libs.research", *fakes):
        module = ModuleType(name)
        for attribute, value in fakes.get(name, {}).items():
            setattr(module, attribute, value)
        monkeypatch.setitem(sys.modules, name, module)

    assert script.django_prober(None) == (port, ("es", port))
