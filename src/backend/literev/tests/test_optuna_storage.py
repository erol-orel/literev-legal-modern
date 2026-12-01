"""Tests for the Optuna storage URL and trial counting helpers."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import psycopg2

from django.test import override_settings

from literev.libs import utils

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "USER": "u",
        "PASSWORD": "p",
        "HOST": "db",
        "PORT": "5432",
        "NAME": "literev",
    }
}


@override_settings(DATABASES=DATABASES)
def test_optuna_storage_names_the_psycopg2_driver() -> None:
    # A bare postgresql:// URL selects psycopg 3 from SQLAlchemy 2.1.
    assert (
        utils.get_optuna_storage_uri()
        == "postgresql+psycopg2://u:p@db:5432/literev"
    )
    # psycopg2.connect still gets the plain libpq URI.
    assert utils.get_database_uri() == "postgresql://u:p@db:5432/literev"


def test_count_trials_is_zero_without_optuna_tables() -> None:
    cursor = MagicMock()
    cursor.execute.side_effect = psycopg2.errors.UndefinedTable(
        'relation "studies" does not exist'
    )
    connection = MagicMock()
    connection.cursor.return_value = cursor
    project = MagicMock(pk=7, id=7)

    with (
        patch.object(utils, "get_database_uri", return_value="postgresql://x"),
        patch.object(utils.psycopg2, "connect", return_value=connection),
    ):
        assert utils.count_trials(project) == 0
