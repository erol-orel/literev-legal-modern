"""Unit tests for the research statute-port factory (``libs.research.statutes``)."""

from __future__ import annotations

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
