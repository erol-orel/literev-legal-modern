"""Report statute versions of the index that expired or expire soon.

Fedlex publishes consolidated versions ahead of their applicability date
and gives the current one an end date (``valid_until``) as soon as the next
version is known. This command first says which catalogue is in use (the file
``settings.FEDLEX_CATALOGUE_PATH`` with its act count, reference date and
SHA-256, or the packaged placeholder), then lists, for every catalogue act
and language, the indexed version and its end date. It exits with an error
when the catalogue file is unusable, a version has expired, an act is
missing or incomplete (fewer documents than the version has articles: an
interrupted import), or the index holds acts that left the catalogue, so it
can run from cron next to ``import_fedlex`` (see docs/statutes.md). An act
and language that is not indexed because the last import found that Fedlex
publishes no Akoma Ntoso version of it (recorded in the index's mapping) is
"not published", not missing: counted, listed with ``-v 2``, no error.

Examples
--------
::

    python manage.py fedlex_status              # warn 30 days ahead
    python manage.py fedlex_status --days 60 --languages fr
"""

from __future__ import annotations

import collections
import datetime as dt

from typing import Any

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)
from elasticsearch import ApiError, TransportError

from literev.libs.statutes import (
    describe_catalogue,
    elasticsearch_client,
    unpublished_versions,
)
from lr_fedlex import (
    LANGUAGES,
    catalogue_source,
    indexed_versions,
    obsolete_srs,
    version_status,
    versions_by_act,
)
from lr_search import alias_state

#: Problems listed in the error message (all are printed above it).
MAX_LISTED_PROBLEMS = 50


class Command(BaseCommand):
    help = (
        "Say which statute catalogue is in use; list indexed statute "
        "versions that expired or expire soon; fail when one expired, an act "
        "is missing or incomplete, or the catalogue file is unusable."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--days",
            type=int,
            default=30,
            help="Report versions ending within this many days (default 30).",
        )
        parser.add_argument(
            "--languages",
            default=",".join(LANGUAGES),
            help="Comma-separated languages among fr, de, it (default all).",
        )
        parser.add_argument(
            "--index",
            default="",
            help="Index alias (default settings.FEDLEX_INDEX).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        languages = [
            lang.strip().lower()
            for lang in options["languages"].split(",")
            if lang.strip()
        ]
        if not languages or any(lang not in LANGUAGES for lang in languages):
            raise CommandError(
                f"--languages must list some of {', '.join(LANGUAGES)}"
            )
        if options["days"] < 0:
            raise CommandError("--days must be zero or positive")
        source = catalogue_source()
        acts = source.catalogue.acts
        line = describe_catalogue(source)
        self.stdout.write(self.style.ERROR(line) if source.error else line)
        alias = options["index"] or settings.FEDLEX_INDEX
        es = elasticsearch_client()
        try:
            exists = alias_state(es, alias).exists
            versions = list(indexed_versions(es, alias)) if exists else []
            unpublished = unpublished_versions(es, alias) if exists else {}
        except (ApiError, TransportError) as exc:
            raise CommandError(
                f"statute index '{alias}' failed: {exc}"
            ) from exc
        if not exists:
            raise CommandError(
                f"statute index '{alias}' does not exist; run import_fedlex"
            )
        by_act = versions_by_act(versions)

        today = dt.date.today()
        counts: collections.Counter[str] = collections.Counter()
        problems: list[str] = []
        for act in acts:
            for lang in languages:
                label = f"{act.label(lang)} {lang}"
                found = by_act.get((act.sr, lang), [])
                if not found and (act.sr, lang) in unpublished:
                    counts["not published"] += 1
                    if options["verbosity"] > 1:
                        latest = unpublished[(act.sr, lang)] or "unknown"
                        self.stdout.write(
                            f"{label}: not published (no Akoma Ntoso version "
                            f"on Fedlex; latest version {latest})"
                        )
                    continue
                if not found:
                    counts["missing"] += 1
                    problems.append(f"{label}: not indexed")
                    self.stdout.write(self.style.ERROR(f"{label}: missing"))
                    continue
                for version in found:
                    status = (
                        "incomplete"
                        if version.incomplete
                        else version_status(
                            version.valid_until, today, options["days"]
                        )
                    )
                    counts[status] += 1
                    line = (
                        f"{label}: version {version.version_date}, valid "
                        f"until {version.valid_until or 'further notice'}, "
                        f"{version.articles} articles: {status}"
                    )
                    if status in ("expired", "incomplete"):
                        problems.append(line)
                        self.stdout.write(self.style.ERROR(line))
                    elif status == "expiring":
                        self.stdout.write(self.style.WARNING(line))
                    elif options["verbosity"] > 1:
                        self.stdout.write(line)
        obsolete = obsolete_srs((sr for sr, _ in by_act), acts)
        if obsolete:
            line = (
                f"{len(obsolete)} indexed act(s) not in the catalogue: SR "
                + ", ".join(obsolete)
            )
            problems.append(line)
            self.stdout.write(self.style.ERROR(line))
        summary = ", ".join(
            f"{counts[name]} {name}"
            for name in (
                "current",
                "expiring",
                "expired",
                "incomplete",
                "missing",
                "not published",
            )
        )
        self.stdout.write(
            f"Statute index '{alias}': {summary}, {len(obsolete)} obsolete."
        )
        messages = []
        if source.error:
            messages.append(
                f"catalogue file {source.path} is unusable ({source.error}); "
                "run `manage.py build_fedlex_catalogue`"
            )
        if problems:
            listed = problems[:MAX_LISTED_PROBLEMS]
            more = len(problems) - len(listed)
            messages.append(
                f"{len(problems)} act version(s) expired, incomplete, "
                "missing or obsolete; run `manage.py import_fedlex`:\n"
                + "\n".join(listed)
                + (f"\n... and {more} more" if more else "")
            )
        if messages:
            raise CommandError("\n".join(messages))
