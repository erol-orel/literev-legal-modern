"""Import federal acts from Fedlex into the statute index.

For each act of the ``lr_fedlex`` catalogue (or the ones given with
``--acts``) and each language, the current consolidated version is found
through the Fedlex SPARQL endpoint, its Akoma Ntoso XML is downloaded and
split into articles, and one document per article is written to the statute
index (``settings.FEDLEX_INDEX``, ``fedlex_articles`` by default).

Documents have stable ids (``312.0:fr:429``), so re-running the command
updates articles in place; articles that are no longer part of the current
version (for example because they were repealed) are removed.

Examples
--------
Preview the Criminal Procedure Code and the ECHR without writing anything::

    python manage.py import_fedlex --acts CPP,CEDH --dry-run

Import the whole catalogue in French, German and Italian::

    python manage.py import_fedlex
"""

from __future__ import annotations

import json

from typing import Any

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from literev.libs.statutes import (
    elasticsearch_client,
    ensure_statute_index,
    index_act_import,
)
from lr_fedlex import LANGUAGES, FedlexClient, import_act, resolve_acts


def _split(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


class Command(BaseCommand):
    help = "Import federal acts from Fedlex into the statute index."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--acts",
            default="",
            help=(
                "Comma-separated abbreviations (any language) or SR numbers, "
                "e.g. 'CPP,StGB,0.101'. Default: the whole catalogue."
            ),
        )
        parser.add_argument(
            "--languages",
            default=",".join(LANGUAGES),
            help="Comma-separated languages among fr, de, it (default all).",
        )
        parser.add_argument(
            "--index",
            default="",
            help="Target index (default settings.FEDLEX_INDEX).",
        )
        parser.add_argument(
            "--recreate",
            action="store_true",
            help="Drop and recreate the index before importing.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Download and parse, print the summary, write nothing.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            acts = resolve_acts(_split(options["acts"]))
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        languages = [lang.lower() for lang in _split(options["languages"])]
        invalid = [lang for lang in languages if lang not in LANGUAGES]
        if invalid or not languages:
            raise CommandError(
                f"--languages must list some of {', '.join(LANGUAGES)}; "
                f"got {options['languages']!r}"
            )
        index = options["index"] or settings.FEDLEX_INDEX
        dry_run: bool = options["dry_run"]

        es = None
        if not dry_run:
            es = elasticsearch_client()
            if ensure_statute_index(es, index, recreate=options["recreate"]):
                self.stdout.write(f"Created index '{index}'.")

        fedlex = FedlexClient()
        failures: list[str] = []
        total_articles = 0
        sample_printed = False
        for act in acts:
            for result in import_act(fedlex, act, languages):
                label = f"{act.abbreviation(result.lang)} (SR {act.sr}) {result.lang}"
                if not result.ok:
                    failures.append(f"{label}: {result.error}")
                    self.stderr.write(
                        self.style.ERROR(f"{label}: {result.error}")
                    )
                    continue
                for warning in result.warnings:
                    self.stdout.write(
                        self.style.WARNING(f"{label}: {warning}")
                    )
                articles = len(result.documents)
                total_articles += articles
                details = (
                    f"{articles} articles of version {result.version_date} "
                    f"({result.repealed} repealed articles and "
                    f"{result.skipped} other provisions left out)"
                )
                if es is None:
                    self.stdout.write(f"{label}: would index {details}")
                    if not sample_printed:
                        sample = json.dumps(
                            result.documents[0], ensure_ascii=False, indent=2
                        )
                        self.stdout.write(sample)
                        sample_printed = True
                    continue
                indexed, deleted, errors = index_act_import(es, index, result)
                if errors:
                    failures.append(f"{label}: {len(errors)} bulk errors")
                    self.stderr.write(
                        self.style.ERROR(
                            f"{label}: {len(errors)} bulk errors, first: "
                            f"{errors[0]}"
                        )
                    )
                self.stdout.write(
                    f"{label}: indexed {indexed} of {details}; "
                    f"removed {deleted} stale"
                )

        if es is not None:
            es.indices.refresh(index=index)
        verb = "Would index" if dry_run else "Indexed"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb} {total_articles} articles of {len(acts)} acts "
                f"({', '.join(languages)}) into '{index}'."
            )
        )
        if failures:
            raise CommandError(
                f"{len(failures)} import(s) failed:\n" + "\n".join(failures)
            )
