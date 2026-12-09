"""Rebuild case-law indexes with the current case-law mapping.

The text fields of the case-law indexes need the case-law analyzer
(``lr_search.case_law_mapping``: elision of French and Italian articles, so
``autorité`` finds « l'autorité »). Indexes built before it, by dynamic
mapping, keep the ``standard`` analyzer until they are rebuilt. This
command copies the indexes behind each source inside Elasticsearch
(``_reindex``, no re-download) into a new version ``<source>-<timestamp>``
created with :func:`lr_search.case_law_index_body` (the other fields keep
the old index's types, and its ``_meta`` the state of
``update_entscheidsuche``: mark, records to read again, baseline day),
checks that every document arrived and that the source still names the
indexes it copied, and points the alias named after
the source at the copy in one atomic ``_aliases`` call that also deletes
the previous index (:func:`lr_search.swap_alias`). On any failure,
including Ctrl-C, the copy task is cancelled, the new index deleted and the
source left as it was.

Examples
--------
Show what would be rebuilt, and which sources need
``--migrate-concrete-index``::

    python manage.py reindex_case_law --all --dry-run

Rebuild the Geneva chambers and the ECtHR source, which are concrete
indexes (loaded or restored before aliases were used)::

    python manage.py reindex_case_law \\
        --source chambre_penale,chambre_civile,chambre_administrative,echr \\
        --migrate-concrete-index

Indexes already on the current mapping are skipped (``--force`` rebuilds
them anyway). Run it in a maintenance window for each source: writes into
a source during its copy (an import, an update of an existing decision)
are not carried over, and a project scrolling the old index fails when the
swap deletes it. A copy that ends with more or fewer documents than the
source, or a source swapped by an import meanwhile, makes the command
leave that source unchanged. It needs free disk for a second copy of each
index while it runs and exits with an error when a source failed.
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

from literev.libs.entscheidsuche_update import carried_update_meta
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
# Consecutive transient errors tolerated while polling the copy task.
POLL_RETRIES = 6
# How long a cancelled copy may take to stop before giving up on it.
CANCEL_TIMEOUT_S = 300.0
_REQUEST_TIMEOUT_S = 120


class RebuildFailed(RuntimeError):
    """A source could not be rebuilt; it was left unchanged."""


@dataclass(frozen=True)
class Plan:
    """What to do with one source.

    ``refusal`` is why the swap would be refused (e.g. a concrete index
    without ``--migrate-concrete-index``), or ``""``.
    """

    source: str
    state: AliasState
    current: bool
    refusal: str = ""


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


def _transient(error: Exception) -> bool:
    """Whether a failed request is worth retrying (no answer, 429, 5xx)."""
    from elasticsearch import ApiError, TransportError

    if isinstance(error, TransportError):
        return True
    return isinstance(error, ApiError) and (
        error.status_code == 429 or error.status_code >= 500
    )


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

    def _plan(self, client: Any, source: str, replace_concrete: bool) -> Plan:
        alias = self._alias(source)
        state = alias_state(client, alias)
        if not state.exists:
            return Plan(source=source, state=state, current=False)
        current = all(
            self._is_current(entry.get("mappings", {}))
            for entry in _body(
                client.indices.get_mapping(index=alias)
            ).values()
        )
        refusal = swap_refusal(state, replace_concrete=replace_concrete)
        if refusal and state.concrete:
            refusal += (
                " If it holds this source's decisions, add "
                "--migrate-concrete-index."
            )
        return Plan(
            source=source, state=state, current=current, refusal=refusal
        )

    # -- what is rebuilt (reindex_sections overrides these) ---------------

    def _alias(self, source: str) -> str:
        """The alias (or concrete index) holding ``source``'s documents."""
        return source

    def _is_current(self, mappings: dict[str, Any]) -> bool:
        """Whether an index with ``mappings`` needs no rebuild."""
        return case_law_mapping_version(mappings) >= CASE_LAW_MAPPING_VERSION

    def _index_body(self, client: Any, plan: Plan) -> dict[str, Any]:
        """Keyword arguments of ``indices.create`` for the copy.

        The ``_meta`` carries the scheduled update's state over (its mark,
        records to read again, baseline day), read before the copy starts:
        without it, the next update would seed its mark again from the
        documents.
        """
        indices = list(plan.state.indices)
        body = case_law_index_body(self._properties(client, indices))
        body["mappings"]["_meta"].update(carried_update_meta(client, indices))
        return body

    def _copy_source(self, indices: list[str]) -> dict[str, Any]:
        """The ``source`` of the ``_reindex`` request."""
        return {"index": indices}

    def _finish_copy(self, client: Any, plan: Plan, new_index: str) -> None:
        """Make the complete copy ready to be counted and swapped in."""
        client.indices.refresh(index=new_index)

    def _order(self, client: Any, plans: list[Plan]) -> list[Plan]:
        """The order in which the sources are rebuilt."""
        return plans

    def _dry_run_report(self, client: Any, plans: list[Plan]) -> list[str]:
        """What ``--dry-run`` prints."""
        lines = []
        for plan in plans:
            indices = ", ".join(plan.state.indices)
            lines.append(
                f"{plan.state.alias}: would be refused: {plan.refusal}"
                if plan.refusal
                else f"{plan.state.alias}: would rebuild {indices}."
            )
        return lines

    # -- one source ------------------------------------------------------

    def _properties(self, client: Any, indices: list[str]) -> dict[str, Any]:
        """The mapped fields of ``indices``."""
        properties: dict[str, Any] = {}
        for entry in _body(client.indices.get_mapping(index=indices)).values():
            for name, spec in (
                entry.get("mappings", {}).get("properties", {}).items()
            ):
                properties.setdefault(name, spec)
        return properties

    def _task(self, client: Any, task_id: str) -> dict[str, Any]:
        """The copy task's state, retrying transient errors."""
        errors = 0
        while True:
            try:
                return dict(_body(client.tasks.get(task_id=task_id)))
            except Exception as error:
                errors += 1
                if errors > POLL_RETRIES or not _transient(error):
                    raise
                self.stderr.write(
                    f"  checking the copy failed ({error}), retrying…"
                )
                time.sleep(POLL_INTERVAL_S)

    def _wait(self, client: Any, task_id: str) -> dict[str, Any]:
        while True:
            task = self._task(client, task_id)
            if task.get("completed"):
                return task
            status = task.get("task", {}).get("status", {})
            self.stdout.write(
                f"  {status.get('created', 0)}/{status.get('total', '?')} "
                "documents copied…"
            )
            time.sleep(POLL_INTERVAL_S)

    def _stop(self, client: Any, task_id: str, new_index: str) -> bool:
        """Cancel the copy and wait until it stopped writing.

        Deleting the new index while the copy still runs would let it
        create the index again with a dynamic mapping, unnamed by any
        alias. Returns whether the copy stopped; when it did not, the
        operator is told what to clean up.
        """
        from elasticsearch import NotFoundError

        try:
            try:
                client.tasks.cancel(task_id=task_id)
            except NotFoundError:
                pass  # already finished
            deadline = time.monotonic() + CANCEL_TIMEOUT_S
            while not self._task(client, task_id).get("completed"):
                if time.monotonic() > deadline:
                    raise RebuildFailed("it is still running")
                time.sleep(POLL_INTERVAL_S)
        except Exception as error:
            self.stderr.write(
                f"Could not stop the copy task {task_id} ({error}). Cancel "
                f"it (POST _tasks/{task_id}/_cancel), then delete the index "
                f"{new_index} once the task has finished."
            )
            return False
        return True

    def _rebuild(self, client: Any, plan: Plan, replace_concrete: bool) -> str:
        alias = plan.state.alias
        indices = list(plan.state.indices)
        new_index = versioned_index_name(alias)
        client.indices.create(
            index=new_index, **self._index_body(client, plan)
        )
        task_id = ""
        try:
            started = _body(
                client.reindex(
                    source=self._copy_source(indices),
                    dest={"index": new_index},
                    wait_for_completion=False,
                )
            )
            task_id = started["task"]
            task = self._wait(client, task_id)
            task_id = ""  # finished: nothing left to cancel
            response = task.get("response", {})
            failures = response.get("failures") or []
            if task.get("error") or failures:
                raise RebuildFailed(
                    f"the copy failed: {task.get('error') or failures[0]}"
                )
            self._finish_copy(client, plan, new_index)
            # An import that swapped the source meanwhile wins: swapping now
            # would replace its fresh version with this older copy.
            now = alias_state(client, alias)
            if now != plan.state:
                raise RebuildFailed(
                    f"{alias} changed during the copy (it now names "
                    f"{', '.join(now.indices) or 'nothing'}, not "
                    f"{', '.join(indices)}); run the command again"
                )
            expected = _body(client.count(index=indices))["count"]
            copied = _body(client.count(index=new_index))["count"]
            if copied != expected:
                raise RebuildFailed(
                    f"{copied} of {expected} documents were copied"
                )
            removed = swap_alias(
                client, alias, new_index, replace_concrete=replace_concrete
            )
        except BaseException:
            if not task_id or self._stop(client, task_id, new_index):
                client.indices.delete(index=new_index, ignore_unavailable=True)
            raise
        return (
            f"{alias}: {copied} documents, alias now points to {new_index}"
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
        for source in sources:
            plan = self._plan(client, source, replace_concrete)
            alias = plan.state.alias
            if not plan.state.exists:
                if not options["all"]:
                    self.stdout.write(f"{alias}: no index, skipped.")
                continue
            if plan.current and not options["force"]:
                self.stdout.write(f"{alias}: already up to date, skipped.")
                continue
            plans.append(plan)
        if not plans:
            self.stdout.write("Nothing to rebuild.")
            return
        plans = self._order(client, plans)

        if options["dry_run"]:
            for line in self._dry_run_report(client, plans):
                self.stdout.write(line)
            return
        # Refuse before copying anything rather than after the first source.
        refusals = [plan.refusal for plan in plans if plan.refusal]
        if refusals:
            raise CommandError(" ".join(refusals))

        failures: list[str] = []
        for plan in plans:
            alias = plan.state.alias
            self.stdout.write(f"{alias}: rebuilding…")
            try:
                self.stdout.write(
                    self._rebuild(client, plan, replace_concrete)
                )
            except Exception as error:
                failures.append(f"{alias}: {error}")
                self.stderr.write(
                    f"{alias}: rebuild failed, left unchanged: {error}"
                )
        if failures:
            raise CommandError(
                f"{len(failures)} source(s) failed: " + "; ".join(failures)
            )
