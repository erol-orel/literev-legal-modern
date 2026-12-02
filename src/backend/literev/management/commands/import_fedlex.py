"""Import federal acts from Fedlex into the statute index.

For each act of the ``lr_fedlex`` catalogue (or the ones given with
``--acts``) and each language, the current consolidated version is found
through the Fedlex SPARQL endpoint, its Akoma Ntoso XML is downloaded and
split into articles (words the XML glued together are split again from the
HTML of the same version), and one document per article is written to the
statute index (``settings.FEDLEX_INDEX``, an alias, ``fedlex_articles`` by
default).

An incremental import writes into the index behind the alias: documents
have stable ids (``312.0:fr:429``), so re-running updates articles in place,
and articles that are no longer part of the current version are removed -
unless Fedlex returned an older version than the indexed one, or the new
version would remove more than a few percent of the act's articles (a
partial parse looks like that), in which case the act is left untouched and
the command fails.

``--recreate`` rebuilds everything into a new index and moves the alias to
it only when every act imported, so the API keeps serving the previous
index during the rebuild; it is the way to apply a mapping change and to
replace an index created before aliases were used.

Examples
--------
Preview the Criminal Procedure Code and the ECHR without writing anything::

    python manage.py import_fedlex --acts CPP,CEDH --dry-run

Update the whole catalogue in French, German and Italian::

    python manage.py import_fedlex

Rebuild the index from scratch (whole catalogue only)::

    python manage.py import_fedlex --recreate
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
    check_mapping,
    create_versioned_index,
    elasticsearch_client,
    index_act_import,
)
from lr_fedlex import (
    LANGUAGES,
    FedlexAct,
    FedlexClient,
    import_act,
    resolve_acts,
)
from lr_search import alias_state, swap_alias, swap_refusal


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
            help="Index alias (default settings.FEDLEX_INDEX).",
        )
        parser.add_argument(
            "--recreate",
            action="store_true",
            help=(
                "Rebuild the whole catalogue into a new index and switch the "
                "alias to it when every act imported (not with --acts)."
            ),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Download and parse, print the summary, write nothing.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if options["recreate"] and _split(options["acts"]):
            raise CommandError(
                "--recreate rebuilds the whole index; it cannot be combined "
                "with --acts (an incremental import updates single acts)"
            )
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
        alias = options["index"] or settings.FEDLEX_INDEX
        dry_run: bool = options["dry_run"]

        es = None
        target = ""
        fresh = False
        # A rebuild that replaces an index swaps the alias at the end.
        pending_swap = False
        if not dry_run:
            es = elasticsearch_client()
            state = alias_state(es, alias)
            if options["recreate"] or not state.exists:
                # A legacy concrete statute index is replaced; any other
                # index behind the alias is not deleted.
                refusal = swap_refusal(state, replace_concrete=True)
                if refusal:
                    raise CommandError(refusal)
                target = create_versioned_index(es, alias)
                fresh = True
                self.stdout.write(f"Created index '{target}'.")
                if state.exists:
                    pending_swap = True
                else:
                    # First import: nothing to protect, serve as it fills.
                    swap_alias(es, alias, target)
                    self.stdout.write(f"Alias '{alias}' points to '{target}'.")
            else:
                if len(state.indices) != 1:
                    raise CommandError(
                        f"alias '{alias}' points to several indexes "
                        f"({', '.join(state.indices)}); rebuild with --recreate"
                    )
                target = state.indices[0]
                problem = check_mapping(es, target)
                if problem:
                    raise CommandError(problem)

        try:
            failures, total_articles = self._import(
                acts, languages, es, target, fresh, options["verbosity"]
            )
            if es is not None:
                es.indices.refresh(index=target)
        except BaseException:
            if es is not None and pending_swap:
                es.indices.delete(index=target)
            raise
        if es is not None and pending_swap:
            if failures:
                es.indices.delete(index=target)
                raise CommandError(
                    f"{len(failures)} import(s) failed; '{alias}' still "
                    "serves the previous index:\n" + "\n".join(failures)
                )
            swap_alias(es, alias, target, replace_concrete=True)
            self.stdout.write(f"Alias '{alias}' now points to '{target}'.")
        verb = "Would index" if dry_run else "Indexed"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb} {total_articles} articles of {len(acts)} acts "
                f"({', '.join(languages)}) into '{alias}'."
            )
        )
        if failures:
            raise CommandError(
                f"{len(failures)} import(s) failed:\n" + "\n".join(failures)
            )

    def _import(
        self,
        acts: list[FedlexAct],
        languages: list[str],
        es: Any,
        target: str,
        fresh: bool,
        verbosity: int,
    ) -> tuple[list[str], int]:
        """Import every act and language; failures and articles written."""
        fedlex = FedlexClient()
        failures: list[str] = []
        total_articles = 0
        sample_printed = False
        for act in acts:
            for result in import_act(fedlex, act, languages):
                label = (
                    f"{act.abbreviation(result.lang)} (SR {act.sr}) "
                    f"{result.lang}"
                )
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
                if verbosity > 1:
                    for repair in result.repairs:
                        self.stdout.write(f"{label}: repaired {repair}")
                articles = len(result.documents)
                total_articles += articles
                details = (
                    f"{articles} articles of version {result.version_date}"
                    f" (valid until {result.valid_until or 'further notice'};"
                    f" {result.repealed} repealed articles and "
                    f"{result.skipped} other provisions left out; "
                    f"{len(result.repairs)} words repaired from the HTML)"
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
                written = index_act_import(es, target, result, fresh=fresh)
                if written.refused:
                    failures.append(f"{label}: {written.refused}")
                    self.stderr.write(
                        self.style.ERROR(
                            f"{label}: not updated, {written.refused}"
                        )
                    )
                    continue
                if written.errors:
                    failures.append(
                        f"{label}: {len(written.errors)} bulk errors"
                    )
                    self.stderr.write(
                        self.style.ERROR(
                            f"{label}: {len(written.errors)} bulk errors, "
                            f"first: {written.errors[0]}"
                        )
                    )
                self.stdout.write(
                    f"{label}: indexed {written.indexed} of {details}; "
                    f"removed {written.deleted} stale"
                )
        return failures, total_articles
