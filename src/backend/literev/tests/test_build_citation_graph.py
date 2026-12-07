"""``manage.py build_citation_graph`` over a fake Elasticsearch scan."""

from __future__ import annotations

import json

from io import StringIO
from pathlib import Path
from typing import Any
from unittest import mock

from django.core.management import call_command

COMMAND = "literev.management.commands.build_citation_graph.Command._client"
SCAN = "elasticsearch.helpers.scan"

# Trimmed from CAPE 31 août 2016/282 (vd_tc) and 6B_1374/2021.
OVERRULING = (
    "Dans ce cas, contrairement à la lettre de la disposition et en "
    "modification de la jurisprudence antérieure (ATF 134 IV 132 consid. "
    "6.1), il s'agit de diminuer la faute et non la peine (ATF 136 IV 55 "
    "précité consid. 5.5)."
)
DISTINGUISHING = (
    "En l'occurrence, le cas d'espèce se distingue des arrêts 6B_1052/2014 "
    "et 6B_437/2014 dont se prévaut le recourant. Voir aussi ATF 136 IV 55."
)


def _hits() -> list[dict[str, Any]]:
    return [
        {"_id": "VD_1", "_source": {"document_text": OVERRULING}},
        # An older index: the text is only in raw_document_text.
        {"_id": "GE_1", "_source": {"raw_document_text": DISTINGUISHING}},
        {"_id": "EMPTY", "_source": {}},
    ]


def test_graph_with_treatments(tmp_path: Path) -> None:
    output = tmp_path / "graph.json"
    stdout = StringIO()
    with mock.patch(COMMAND), mock.patch(SCAN, return_value=_hits()) as scan:
        call_command(
            "build_citation_graph",
            "--index",
            "vd_tc,ge_tp",
            "--output",
            str(output),
            stdout=stdout,
        )

    assert scan.call_args.kwargs["_source"] == [
        "document_text",
        "raw_document_text",
    ]
    graph = json.loads(output.read_text(encoding="utf-8"))
    assert graph["n_decisions"] == 2
    treatments = {
        (edge["source"], edge["target"]): edge["treatment"]
        for edge in graph["edges"]
    }
    assert treatments == {
        ("VD_1", "ATF_134_IV_132"): "overruled",
        ("VD_1", "ATF_136_IV_55"): "cited",
        ("GE_1", "TF_6B_1052/2014"): "distinguished",
        ("GE_1", "TF_6B_437/2014"): "distinguished",
        ("GE_1", "ATF_136_IV_55"): "cited",
    }
    assert graph["in_degree"]["ATF_136_IV_55"] == 2
    assert graph["treated_negatively"] == {"ATF_134_IV_132": 1}
    assert "ATF_134_IV_132" in stdout.getvalue()


def test_limit(tmp_path: Path) -> None:
    output = tmp_path / "graph.json"
    with mock.patch(COMMAND), mock.patch(SCAN, return_value=_hits()):
        call_command(
            "build_citation_graph",
            "--index",
            "vd_tc",
            "--output",
            str(output),
            "--limit",
            "1",
            stdout=StringIO(),
        )
    graph = json.loads(output.read_text(encoding="utf-8"))
    assert graph["n_decisions"] == 1
    assert graph["treated_negatively"] == {"ATF_134_IV_132": 1}
