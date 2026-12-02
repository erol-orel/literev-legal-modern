"""Unit tests for the research statute-port factory (``libs.research.statutes``)."""

from __future__ import annotations

from unittest.mock import patch

from django.test import override_settings

from literev.libs.research import statutes
from lr_contracts.research import StatutePort
from lr_fedlex import ElasticsearchStatuteStore


@override_settings(FEDLEX_INDEX="fedlex_test")
def test_builds_the_fedlex_store_over_the_configured_index() -> None:
    client = object()

    port = statutes.build_statute_port(client)

    assert isinstance(port, ElasticsearchStatuteStore)
    assert isinstance(port, StatutePort)
    assert port.client is client
    assert port.index == "fedlex_test"


def test_delegates_to_the_shared_statute_wiring() -> None:
    client = object()
    with patch.object(
        statutes, "get_statute_store", wraps=statutes.get_statute_store
    ) as shared:
        statutes.build_statute_port(client)
    shared.assert_called_once_with(client)
