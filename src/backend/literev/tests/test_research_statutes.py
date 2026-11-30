"""Unit tests for the research statute-port factory (``libs.research.statutes``).

``lr_fedlex`` is replaced by a fake module (or hidden) in ``sys.modules``, so
these run with or without the real package installed.
"""

from __future__ import annotations

import logging
import sys
import types

from unittest.mock import MagicMock, patch

import pytest

from django.test import override_settings

from literev.libs.research import statutes
from lr_contracts.research import StatutePort


def test_empty_port_knows_no_statute() -> None:
    port = statutes.EmptyStatutePort()
    assert isinstance(port, StatutePort)
    assert port.get("CPP", "429", lang="fr") is None
    assert port.search("détention", lang="fr") == []


@override_settings(FEDLEX_INDEX="fedlex_test")
def test_builds_the_fedlex_store_over_the_configured_index() -> None:
    store_class = MagicMock(name="ElasticsearchStatuteStore")
    module = types.ModuleType("lr_fedlex")
    module.ElasticsearchStatuteStore = store_class  # type: ignore[attr-defined]
    client = object()

    with patch.dict(sys.modules, {"lr_fedlex": module}):
        port = statutes.build_statute_port(client)

    store_class.assert_called_once_with(client, "fedlex_test")
    assert port is store_class.return_value


@override_settings(FEDLEX_INDEX="")
def test_index_defaults_to_fedlex_articles() -> None:
    assert statutes.fedlex_index() == "fedlex_articles"


def test_falls_back_to_no_statutes_without_lr_fedlex(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with (
        patch.dict(sys.modules, {"lr_fedlex": None}),
        caplog.at_level(logging.WARNING, logger=statutes.__name__),
    ):
        port = statutes.build_statute_port(object())

    assert isinstance(port, statutes.EmptyStatutePort)
    assert "without statutes" in caplog.text
