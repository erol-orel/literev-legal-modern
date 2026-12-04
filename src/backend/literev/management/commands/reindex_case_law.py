"""Rebuild case-law indexes with the current case-law mapping.

The text fields of the case-law indexes need the case-law analyzer
(``lr_search.case_law_mapping``: elision of French and Italian articles, so
``autorité`` finds « l'autorité »). Indexes built before it, by dynamic
mapping, keep the ``standard`` analyzer until they are rebuilt. This
command copies each source's documents inside Elasticsearch (``_reindex``,
no re-download) into a new version ``<source>-<timestamp>`` created with
:func:`lr_search.case_law_index_body` (the other fields keep the old
index's types), checks that every document arrived, and points the alias
named after the source at it in one atomic ``_aliases`` call that also
deletes the previous index (:func:`lr_search.swap_alias`). On any failure
the new index is deleted and the source is left as it was.

Examples
--------
Show what would be rebuilt::

    python manage.py reindex_case_law --all --dry-run

Rebuild the Geneva chambers and the ECtHR source, which are concrete
indexes (loaded or restored before aliases were used)::

    python manage.py reindex_case_law \\
        --source chambre_penale,chambre_civile,chambre_administrative,echr \\
        --migrate-concrete-index

Indexes already on the current mapping are skipped (``--force`` rebuilds
them anyway). Do not run an import into a source while it is rebuilt: the
documents it writes during the copy would be lost by the swap. The command
needs free disk for a second copy of each index while it runs and exits
with an error when a source failed.
"""

from __future__ import annotations

import time

from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from literev.libs.sources import SOURCES, SOURCES_BY_KEY
from lr_search import (
    CASE_LAW_MAPPING_VERSION,
    AliasState,
    alias_state,
    case_law_index_body,
    case_law_mapping_version,
    swap_alias,
    swap_refusal,
    versioned_index_name,
)

POLL_INTERVAL_S = 5.0
_REQUEST_TIMEOUT_S = 120


class RebuildFailed(RuntimeError):
    """A source could not be rebuilt; it was left unchanged."""


@dataclass(frozen=True)
class Plan:
    """What to do with one source."""

    source: str
    state: AliasState
    current: bool


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


class Command(BaseCommand):
    help = (
        "Rebuild case-law indexes with the current case-law mapping "
        "(elision analyzer) and swap their alias."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--source",
            default="",
            help="Comma-separated source keys (see literev.libs.sources).",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Every registered source that has an index.",
        )
        parser.add_argument(
            "--migrate-concrete-index",
            action="store_true",
            help=(
                "Allow replacing a concrete index named like the source "
                "(the Geneva chambers, echr and courts imported before "
                "aliases were used)."
            ),
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Rebuild indexes already on the current mapping too.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be rebuilt, change nothing.",
        )

    def _client(self) -> Any:
        from elasticsearch import Elasticsearch

        return Elasticsearch(
            [getattr(settings, "ES_HOST_URL", "")],
            basic_auth=(
                getattr(settings, "ES_USERNAME", ""),
                getattr(settings, "ES_PASSWORD", ""),
            ),
            verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
            request_timeout=_REQUEST_TIMEOUT_S,
        )

    # -- planning --------------------------------------------------------

    def _sources(self, options: dict[str, Any]) -> list[str]:
        wanted = [
            key.strip() for key in options["source"].split(",") if key.strip()
        ]
        if options["all"] == bool(wanted):
            raise CommandError("Give either --source or --all.")
        unknown = [key for key in wanted if key not in SOURCES_BY_KEY]
        if unknown:
            raise CommandError(f"Unknown source(s): {', '.join(unknown)}.")
        return wanted or [source.key for source in SOURCES]

    def _plan(self, client: Any, source: str) -> Plan:
        state = alias_state(client, source)
        current = state.exists and all(
            case_law_mapping_version(entry.get("mappings", {}))
            >= CASE_LAW_MAPPING_VERSION
            for entry in _body(
                client.indices.get_mapping(index=source)
            ).values()
        )
        return Plan(source=source, state=state, current=current)

    # -- one source ------------------------------------------------------

    def _properties(self, client: Any, source: str) -> dict[str, Any]:
        """The mapped fields of the index(es) behind ``source``."""
        properties: dict[str, Any] = {}
        for entry in _body(client.indices.get_mapping(index=source)).values():
            for name, spec in (
                entry.get("mappings", {}).get("properties", {}).items()
            ):
                properties.setdefault(name, spec)
        return properties

    def _wait(self, client: Any, task_id: str) -> dict[str, Any]:
        while True:
            task = _body(client.tasks.get(task_id=task_id))
            if task.get("completed"):
                return task
            status = task.get("task", {}).get("status", {})
            self.stdout.write(
                f"  {status.get('created', 0)}/{status.get('total', '?')} "
                "documents copied…"
            )
            time.sleep(POLL_INTERVAL_S)

    def _rebuild(self, client: Any, plan: Plan, replace_concrete: bool) -> str:
        source = plan.source
        new_index = versioned_index_name(source)
        client.indices.create(
            index=new_index,
            **case_law_index_body(self._properties(client, source)),
        )
        try:
            started = _body(
                client.reindex(
                    source={"index": source},
                    dest={"index": new_index},
                    wait_for_completion=False,
                )
            )
            task = self._wait(client, started["task"])
            response = task.get("response", {})
            failures = response.get("failures") or []
            if task.get("error") or failures:
                raise RebuildFailed(
                    f"the copy failed: {task.get('error') or failures[0]}"
                )
            client.indices.refresh(index=new_index)
            expected = _body(client.count(index=source))["count"]
            copied = _body(client.count(index=new_index))["count"]
            if copied != expected:
                raise RebuildFailed(
                    f"{copied} of {expected} documents were copied"
                )
            removed = swap_alias(
                client, source, new_index, replace_concrete=replace_concrete
            )
        except BaseException:
            client.indices.delete(index=new_index, ignore_unavailable=True)
            raise
        return (
            f"{source}: {copied} documents, alias now points to {new_index}"
            + (f" (removed {', '.join(removed)})" if removed else "")
            + "."
        )

    # -- entry point -----------------------------------------------------

    def handle(self, *args: Any, **options: Any) -> None:
        sources = self._sources(options)
        client = self._client()
        if not client.ping():
            raise CommandError(
                f"Elasticsearch is not reachable at {settings.ES_HOST_URL}."
            )
        replace_concrete: bool = options["migrate_concrete_index"]
        plans: list[Plan] = []
        problems: list[str] = []
        for source in sources:
            plan = self._plan(client, source)
            if not plan.state.exists:
                if not options["all"]:
                    self.stdout.write(f"{source}: no index, skipped.")
                continue
            if plan.current and not options["force"]:
                self.stdout.write(f"{source}: already up to date, skipped.")
                continue
            refusal = swap_refusal(
                plan.state, replace_concrete=replace_concrete
            )
            if refusal:
                if plan.state.concrete:
                    refusal += (
                        " If it holds this source's decisions, add "
                        "--migrate-concrete-index."
                    )
                problems.append(refusal)
            plans.append(plan)
        # Refuse before copying anything rather than after the first source.
        if problems:
            raise CommandError(" ".join(problems))

        failures: list[str] = []
        for plan in plans:
            if options["dry_run"]:
                self.stdout.write(
                    f"{plan.source}: would rebuild "
                    f"{', '.join(plan.state.indices)}."
                )
                continue
            self.stdout.write(f"{plan.source}: rebuilding…")
            try:
                self.stdout.write(
                    self._rebuild(client, plan, replace_concrete)
                )
            except Exception as error:
                failures.append(f"{plan.source}: {error}")
                self.stderr.write(
                    f"{plan.source}: rebuild failed, left unchanged: {error}"
                )
        if not plans:
            self.stdout.write("Nothing to rebuild.")
        if failures:
            raise CommandError(
                f"{len(failures)} source(s) failed: " + "; ".join(failures)
            )
