"""Import federal acts from Fedlex into the statute index.

For each act of the ``lr_fedlex`` catalogue (the curated acts and every act
of the internal Classified Compilation in force listed in the catalogue
file ``settings.FEDLEX_CATALOGUE_PATH`` that ``build_fedlex_catalogue``
writes, or the acts given with ``--acts``) and each language, the current
consolidated version is found through the Fedlex SPARQL endpoint, its Akoma
Ntoso XML is downloaded and split into articles (words the XML glued
together are split again from the HTML of the same version), and one
document per article is written to the statute index
(``settings.FEDLEX_INDEX``, an alias, ``fedlex_articles`` by default). A
run over the whole catalogue is refused while the catalogue file is missing
or unusable: the curated acts alone would shrink the index.

An incremental import writes into the index behind the alias: documents
have stable ids (``312.0:fr:429``), so re-running updates articles in place,
and articles that are no longer part of the current version are removed -
unless Fedlex returned an older version than the indexed one, or the new
version would remove more than a few percent of the act's articles (a
partial parse looks like that), in which case the act is left untouched and
counts as failed. An act whose current version is already indexed whole
(same version and end date, every article present, built from the act's
current catalogue entry) is not downloaded again (``--force`` re-imports
it), so an interrupted run resumes where it stopped when it is started
again. A run over the whole catalogue also removes the acts that left it
(repealed since the catalogue was generated), at most ``--max-pruned`` (25)
of them: more is what a partial catalogue looks like. ``--stale`` only
imports the acts and languages that are missing, incomplete, expired, or
older than the latest version Fedlex lists for the act (one query per first
digit of the SR number, which also catches a new version of an act indexed
without an end date), without asking Fedlex about the others: the daily
cron run.

``--recreate`` rebuilds everything into a new index and moves the alias to
it at the end, so the API keeps serving the previous index during the
rebuild; it is the way to apply a mapping change and to replace an index
created before aliases were used. The alias moves when every curated act
imported, at most ``--max-failures`` percent of the imports failed, the new
index has the current mapping and holds at least 90% of the served index's
acts and articles (``--allow-shrink`` lifts the last check). A rebuild that
stops (interrupted, or refused) keeps its index: ``--recreate --resume``
continues filling it, while a new ``--recreate`` deletes it first. While a
rebuild runs, its index carries a lock with a heartbeat (see
``literev.libs.statutes``): another ``--recreate`` refuses to delete or
resume it until the heartbeat is 15 minutes old.

An act and language for which Fedlex publishes no Akoma Ntoso version (no
file at all, or PDF only; checked by a second query, see
``lr_fedlex.import_act``)
is "not published", not a failure: the summary counts it apart, with a few
examples, and the index's mapping records it (``_meta.lr_fedlex_unpublished``,
read by ``fedlex_status``). ``--stale`` does not ask Fedlex about such a
pair again until Fedlex lists a newer version of the act; the other runs
check it again. A curated act must be published: one that is not fails.

A failed act never stops the run; the failures are listed at the end. A run
over the whole catalogue fails (exits non-zero) only when a curated act
failed or more than ``--max-failures`` percent of the act/language pairs it
considered did, the pairs not published left out (with ``--stale``, the
pairs found up to date count too: an ordinance that never imports is due
every day, and must not fail the daily run alone); a run with ``--acts``
fails on any failure.

Examples
--------
Preview the Criminal Procedure Code and the ECHR without writing anything::

    python manage.py import_fedlex --acts CPP,CEDH --dry-run

Update the whole catalogue in French, German and Italian::

    python manage.py import_fedlex

Import what is missing, expired or superseded (daily)::

    python manage.py import_fedlex --stale

Rebuild the index from scratch (whole catalogue only), and resume it::

    python manage.py import_fedlex --recreate
    python manage.py import_fedlex --recreate --resume
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import socket
import time
import uuid

from typing import Any

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from literev.libs.coverage import refresh_statute_coverage
from literev.libs.statutes import (
    check_mapping,
    create_versioned_index,
    describe_catalogue,
    elasticsearch_client,
    index_act_import,
    prune_acts,
    rebuild_lock,
    release_rebuild_lock,
    unpublished_versions,
    write_rebuild_lock,
    write_unpublished_versions,
)
from lr_fedlex import (
    LANGUAGES,
    MAX_PRUNED_ACTS,
    ActImport,
    FedlexAct,
    FedlexClient,
    IndexedVersion,
    act_entry,
    catalogue_source,
    import_act,
    index_size,
    indexed_versions,
    latest_versions,
    obsolete_srs,
    prune_refusal,
    rebuild_refusal,
    resolve_acts,
    settled_version,
    shrink_refusal,
    version_status,
    versions_by_act,
)
from lr_search import (
    alias_state,
    detached_versions,
    swap_alias,
    swap_refusal,
)

#: Acts in a row whose import raised before the run gives up (the cluster
#: or Fedlex is down, not one act failing).
MAX_CONSECUTIVE_ERRORS = 10
#: Failures listed in the final error message.
MAX_LISTED_FAILURES = 50
#: Acts named as examples of the pairs not published on Fedlex.
MAX_UNPUBLISHED_EXAMPLES = 5
#: Seconds between two heartbeats of a rebuild's lock.
REBUILD_HEARTBEAT_S = 60.0


def _split(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


@dataclasses.dataclass
class _Target:
    """The index the run writes to and what it already holds.

    ``owner`` is set while the run holds the rebuild lock of ``index``
    (last renewed at ``beat``, a ``time.monotonic()`` value); ``latest`` is
    Fedlex's latest version date per SR number (``--stale``), ``None`` when
    it was not asked or could not be read. ``unpublished`` maps the pairs
    not published on Fedlex to the act's latest version then: what the
    index recorded (``recorded``), updated by the run.
    """

    es: Any = None
    index: str = ""
    fresh: bool = False
    pending_swap: bool = False
    indexed: dict[tuple[str, str], list[IndexedVersion]] = dataclasses.field(
        default_factory=dict
    )
    owner: str = ""
    beat: float = 0.0
    latest: dict[str, str] | None = None
    unpublished: dict[tuple[str, str], str] = dataclasses.field(
        default_factory=dict
    )
    recorded: dict[tuple[str, str], str] = dataclasses.field(
        default_factory=dict
    )


class _LockLost(CommandError):
    """Another run took over the rebuild lock: this run stops."""


@dataclasses.dataclass
class _Tally:
    """What a run did, for the summary and the swap decision.

    ``considered`` is the act/language pairs of the run (acts times
    languages), ``attempted`` those it asked Fedlex about. ``unpublished``
    are the pairs Fedlex publishes no Akoma Ntoso version of, ``known`` of
    them recorded by an earlier run and not asked again (``--stale``).
    """

    total: int = 0
    considered: int = 0
    articles: int = 0
    imported: int = 0
    unchanged: int = 0
    attempted: int = 0
    failed: list[tuple[FedlexAct, str]] = dataclasses.field(
        default_factory=list
    )
    messages: list[str] = dataclasses.field(default_factory=list)
    unpublished: list[tuple[FedlexAct, str]] = dataclasses.field(
        default_factory=list
    )
    known: int = 0
    not_pruned: str = ""

    def fail(self, act: FedlexAct, lang: str, message: str) -> None:
        self.failed.append((act, lang))
        self.messages.append(f"{act.label(lang)} {lang}: {message}")

    def refusal(self, max_failures: float) -> str:
        """Why the run failed as a whole (:func:`rebuild_refusal`), or ``""``.

        The share of failures is taken over every pair the run considered,
        except the pairs not published on Fedlex (nothing to import): a
        ``--stale`` run asks Fedlex only about the pairs that are due, and
        one ordinance that never imports would otherwise be 100% of the
        daily run.
        """
        return rebuild_refusal(
            self.failed,
            max(self.attempted, self.considered) - len(self.unpublished),
            max_share=max_failures / 100,
        )

    def unpublished_summary(self) -> str:
        """The pairs not published on Fedlex: count and a few acts."""
        languages: dict[FedlexAct, list[str]] = {}
        for act, lang in self.unpublished:
            languages.setdefault(act, []).append(lang)
        examples = ", ".join(
            f"{act.label(langs[0])} ({', '.join(langs)})"
            for act, langs in list(languages.items())[
                :MAX_UNPUBLISHED_EXAMPLES
            ]
        )
        more = len(languages) - MAX_UNPUBLISHED_EXAMPLES
        known = (
            f"; {self.known} recorded by an earlier run, not asked again"
            if self.known
            else ""
        )
        return (
            f"{len(self.unpublished)} act/language pair(s) of {len(languages)} "
            "act(s) not published on Fedlex (no Akoma Ntoso version; not "
            f"counted as failures{known}): {examples}"
            + (f" and {more} more act(s)" if more > 0 else "")
            + "."
        )


def _listed(messages: list[str]) -> str:
    shown = messages[:MAX_LISTED_FAILURES]
    more = len(messages) - len(shown)
    return "\n".join(shown) + (f"\n... and {more} more" if more else "")


def _owner() -> str:
    """Identifies this run in a rebuild lock."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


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
                "alias to it at the end (not with --acts)."
            ),
        )
        parser.add_argument(
            "--resume",
            action="store_true",
            help=(
                "With --recreate: continue the newest rebuild that did not "
                "finish instead of starting a new one."
            ),
        )
        parser.add_argument(
            "--stale",
            action="store_true",
            help=(
                "Only import acts and languages that are missing, incomplete, "
                "expired or older than Fedlex's latest version."
            ),
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Re-import acts whose current version is already indexed.",
        )
        parser.add_argument(
            "--max-failures",
            type=float,
            default=5.0,
            help=(
                "Percent of failed imports a run over the whole catalogue "
                "may have and still succeed, and a rebuild still replace the "
                "served index (default 5; curated acts must never fail). "
                "Acts and languages Fedlex publishes no Akoma Ntoso version "
                "of are not imports and count neither way."
            ),
        )
        parser.add_argument(
            "--max-pruned",
            type=int,
            default=MAX_PRUNED_ACTS,
            help=(
                "Most acts that left the catalogue a run removes from the "
                f"index (default {MAX_PRUNED_ACTS}); above, none is removed."
            ),
        )
        parser.add_argument(
            "--allow-shrink",
            action="store_true",
            help=(
                "With --recreate: replace the served index even when the "
                "rebuild holds fewer than 90%% of its acts or articles."
            ),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Download and parse, print the summary, write nothing.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        self._check_options(options)
        source = catalogue_source()
        self.stdout.write(describe_catalogue(source))
        names = _split(options["acts"])
        if source.path and source.packaged and not names:
            # The packaged acts alone would shrink the index.
            state = f"unusable ({source.error})" if source.error else "missing"
            raise CommandError(
                f"catalogue file {source.path} is {state}; run `manage.py "
                "build_fedlex_catalogue`, or import single acts with --acts"
            )
        try:
            acts = resolve_acts(names, source.catalogue)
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
        target = _Target()
        tally = _Tally(total=len(acts), considered=len(acts) * len(languages))
        try:
            if not options["dry_run"]:
                self._target(alias, options, target)
            self._run(alias, acts, languages, target, tally, options)
            self._finish(alias, languages, target, tally, options)
        finally:
            self._unlock(target)

    @staticmethod
    def _check_options(options: dict[str, Any]) -> None:
        acts = _split(options["acts"])
        if options["recreate"] and acts:
            raise CommandError(
                "--recreate rebuilds the whole index; it cannot be combined "
                "with --acts (an incremental import updates single acts)"
            )
        if options["resume"] and not options["recreate"]:
            raise CommandError("--resume continues a --recreate rebuild")
        if options["stale"] and (options["recreate"] or options["force"]):
            raise CommandError(
                "--stale updates the served index; it cannot be combined "
                "with --recreate or --force"
            )
        if options["dry_run"] and (options["stale"] or options["resume"]):
            raise CommandError(
                "--dry-run does not read the index; it cannot be combined "
                "with --stale or --resume"
            )
        if not 0 <= options["max_failures"] <= 100:
            raise CommandError("--max-failures must be between 0 and 100")
        if options["max_pruned"] < 0:
            raise CommandError("--max-pruned must not be negative")

    def _target(
        self, alias: str, options: dict[str, Any], target: _Target
    ) -> None:
        """Set the index to write to: the served one, or a (resumed)
        rebuild, locked."""
        es = elasticsearch_client()
        state = alias_state(es, alias)
        target.es = es
        if options["recreate"] or not state.exists:
            # A legacy concrete statute index is replaced; any other index
            # behind the alias is not deleted.
            refusal = swap_refusal(state, replace_concrete=True)
            if refusal:
                raise CommandError(refusal)
            unfinished = detached_versions(es, alias)
            self._refuse_busy(es, unfinished)
            if options["resume"]:
                if not unfinished:
                    raise CommandError(
                        f"no unfinished rebuild of '{alias}' to resume; "
                        "start one with --recreate"
                    )
                target.index = unfinished.pop()
                problem = check_mapping(es, target.index)
                if problem:
                    raise CommandError(problem)
            for index in unfinished:
                es.indices.delete(index=index)
                self.stdout.write(f"Deleted unfinished rebuild '{index}'.")
            if target.index:
                self.stdout.write(f"Resuming index '{target.index}'.")
            else:
                target.index = create_versioned_index(es, alias)
                target.fresh = True
                self.stdout.write(f"Created index '{target.index}'.")
            if state.exists:
                # A rebuild that replaces an index swaps the alias at the end.
                target.pending_swap = True
                self._lock(alias, target)
            else:
                # First import: nothing to protect, serve as it fills.
                swap_alias(es, alias, target.index)
                self.stdout.write(
                    f"Alias '{alias}' points to '{target.index}'."
                )
        else:
            if len(state.indices) != 1:
                raise CommandError(
                    f"alias '{alias}' points to several indexes "
                    f"({', '.join(state.indices)}); rebuild with --recreate"
                )
            target.index = state.indices[0]
            problem = check_mapping(es, target.index)
            if problem:
                raise CommandError(problem)
        if not target.fresh:
            target.indexed = versions_by_act(
                indexed_versions(es, target.index)
            )
            target.recorded = unpublished_versions(es, target.index)
            target.unpublished = dict(target.recorded)

    @staticmethod
    def _refuse_busy(es: Any, unfinished: list[str]) -> None:
        """Refuse to touch an unfinished rebuild another run is filling."""
        for index in unfinished:
            lock = rebuild_lock(es, index)
            if lock is not None and lock.fresh():
                raise CommandError(
                    f"'{index}' is being rebuilt by {lock.owner} (last "
                    f"heartbeat {lock.heartbeat.isoformat()}); wait for that "
                    "run to finish, or, if it was killed, until its heartbeat "
                    "is 15 minutes old"
                )

    def _lock(self, alias: str, target: _Target) -> None:
        """Take the rebuild lock of ``target.index``.

        Two rebuilds started at the same moment both see no lock; the one
        whose index is newer gives way (its index is deleted when it created
        it), so the older one continues alone.
        """
        target.owner = _owner()
        write_rebuild_lock(target.es, target.index, target.owner)
        target.beat = time.monotonic()
        for index in detached_versions(target.es, alias):
            if index >= target.index:
                continue
            lock = rebuild_lock(target.es, index)
            if lock is None or not lock.fresh() or lock.owner == target.owner:
                continue
            owner, target.owner = target.owner, ""
            if target.fresh:
                target.es.indices.delete(index=target.index)
            else:
                release_rebuild_lock(target.es, target.index, owner)
            raise CommandError(
                f"another rebuild started at the same time ({lock.owner}, "
                f"index '{index}'); this one stops"
            )

    def _beat(self, target: _Target) -> None:
        """Renew the rebuild lock; stop when another run took it over.

        Called before each act and before each request to Fedlex (one act
        can take many minutes of retries); it does something once every
        :data:`REBUILD_HEARTBEAT_S`. A read or write of the lock that fails
        (the cluster briefly unavailable) is retried on the next call: it
        never stops the rebuild, and the swap checks the lock again.
        """
        if (
            not target.owner
            or time.monotonic() - target.beat < REBUILD_HEARTBEAT_S
        ):
            return
        try:
            lock = rebuild_lock(target.es, target.index)
        except Exception as exc:
            self.stderr.write(
                self.style.WARNING(f"Rebuild lock not read: {exc}")
            )
            return
        if lock is None or lock.owner != target.owner:
            holder = lock.owner if lock else "nobody"
            target.owner = ""
            raise _LockLost(
                f"'{target.index}' is no longer this run's rebuild (its lock "
                f"is held by {holder}); stopping"
            )
        try:
            write_rebuild_lock(target.es, target.index, target.owner)
        except Exception as exc:
            self.stderr.write(
                self.style.WARNING(f"Rebuild lock not renewed: {exc}")
            )
            return
        target.beat = time.monotonic()

    def _unlock(self, target: _Target) -> None:
        """Release the rebuild lock, so ``--resume`` can continue at once."""
        if not target.owner:
            return
        owner, target.owner = target.owner, ""
        try:
            release_rebuild_lock(target.es, target.index, owner)
        except Exception as exc:
            self.stderr.write(
                self.style.WARNING(
                    f"Rebuild lock of '{target.index}' not released ({exc}); "
                    "it lapses 15 minutes after the last heartbeat."
                )
            )

    def _run(
        self,
        alias: str,
        acts: list[FedlexAct],
        languages: list[str],
        target: _Target,
        tally: _Tally,
        options: dict[str, Any],
    ) -> None:
        """Import, prune and refresh; say what is kept when it stops."""
        try:
            fedlex = FedlexClient()
            if options["stale"]:
                target.latest = self._latest(fedlex)
            self._import(fedlex, acts, languages, target, tally, options)
            if target.es is not None:
                whole = not _split(options["acts"])
                self._record_unpublished(acts if whole else None, target)
                if whole and not target.fresh:
                    self._prune(acts, target, tally, options["max_pruned"])
                target.es.indices.refresh(index=target.index)
        except BaseException:
            if target.pending_swap:
                self.stderr.write(
                    f"Stopped; '{alias}' still serves the previous index. "
                    f"'{target.index}' is kept: continue it with "
                    "`import_fedlex --recreate --resume`."
                )
            raise

    def _latest(self, fedlex: FedlexClient) -> dict[str, str] | None:
        """Fedlex's latest version date per SR number, ``None`` on failure
        (``--stale`` then goes by the end dates alone)."""
        try:
            return latest_versions(fedlex)
        except Exception as exc:
            self.stderr.write(
                self.style.WARNING(
                    "Latest versions not read from Fedlex "
                    f"({type(exc).__name__}: {exc}); importing the missing, "
                    "incomplete and expired versions only."
                )
            )
            return None

    @staticmethod
    def _wanted(
        act: FedlexAct,
        languages: list[str],
        target: _Target,
        stale: bool,
    ) -> tuple[list[str], list[str]]:
        """Languages of ``act`` to import (``--stale`` keeps those due: missing,
        incomplete, expired, older than Fedlex's latest version, or built
        from another catalogue entry), and those ``--stale`` leaves out as
        not published: recorded so by an
        earlier run, and Fedlex lists no newer version of the act since
        (or its latest versions could not be read)."""
        if not stale:
            return languages, []
        today = dt.date.today()
        latest = (target.latest or {}).get(act.sr, "")
        entry = act_entry(act)
        due: list[str] = []
        unpublished: list[str] = []
        for lang in languages:
            version = settled_version(
                target.indexed.get((act.sr, lang), []), entry
            )
            if version is None:
                checked = target.unpublished.get((act.sr, lang))
                if (
                    checked is not None
                    and act.kind != "core"
                    and latest <= checked
                ):
                    unpublished.append(lang)
                else:
                    due.append(lang)
            elif (
                version_status(version.valid_until, today, 0) == "expired"
                or latest > version.version_date
            ):
                due.append(lang)
        return due, unpublished

    @staticmethod
    def _held(
        act: FedlexAct, languages: list[str], target: _Target, force: bool
    ) -> dict[str, tuple[str, str]]:
        """Version and end date indexed whole from the act's current
        catalogue entry, per language (none with ``--force``): those
        languages are not downloaded again."""
        if force:
            return {}
        entry = act_entry(act)
        held = {}
        for lang in languages:
            version = settled_version(
                target.indexed.get((act.sr, lang), []), entry
            )
            if version is not None:
                held[lang] = (version.version_date, version.valid_until)
        return held

    def _import(
        self,
        fedlex: FedlexClient,
        acts: list[FedlexAct],
        languages: list[str],
        target: _Target,
        tally: _Tally,
        options: dict[str, Any],
    ) -> None:
        """Import every act and language; failures go to ``tally``."""
        consecutive_errors = 0
        for position, act in enumerate(acts, start=1):
            self._beat(target)
            wanted, known = self._wanted(
                act, languages, target, options["stale"]
            )
            tally.unpublished.extend((act, lang) for lang in known)
            tally.known += len(known)
            tally.unchanged += len(languages) - len(wanted) - len(known)
            if not wanted:
                continue
            tally.attempted += len(wanted)
            progress = f"[{position}/{len(acts)}]"
            errors: list[Exception] = []
            try:
                results = import_act(
                    fedlex,
                    act,
                    wanted,
                    indexed=self._held(act, wanted, target, options["force"]),
                    before_request=lambda: self._beat(target),
                )
            except _LockLost:
                raise
            except Exception as exc:
                self._error(exc, act, wanted, tally, progress)
                errors.append(exc)
                results = []
            for result in results:
                try:
                    self._write(result, target, tally, progress, options)
                except Exception as exc:
                    self._error(exc, act, [result.lang], tally, progress)
                    errors.append(exc)
            consecutive_errors = consecutive_errors + 1 if errors else 0
            if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                raise CommandError(
                    f"{consecutive_errors} acts in a row failed with an "
                    f"error, the last: {errors[-1]}; giving up (run the "
                    "command again to resume)"
                ) from errors[-1]

    def _error(
        self,
        exc: Exception,
        act: FedlexAct,
        languages: list[str],
        tally: _Tally,
        progress: str,
    ) -> None:
        """Record an import or write that raised; the run goes on."""
        message = f"{type(exc).__name__}: {exc}"
        for lang in languages:
            tally.fail(act, lang, message)
            self.stderr.write(
                self.style.ERROR(
                    f"{progress} {act.label(lang)} {lang}: {message}"
                )
            )

    def _write(
        self,
        result: ActImport,
        target: _Target,
        tally: _Tally,
        progress: str,
        options: dict[str, Any],
    ) -> None:
        """Report one act/language import and write it to the index."""
        label = f"{progress} {result.act.label(result.lang)} {result.lang}"
        pair = (result.act.sr, result.lang)
        if result.url:
            # Fedlex lists an Akoma Ntoso version: no longer unpublished.
            target.unpublished.pop(pair, None)
        if result.unpublished and result.act.kind != "core":
            tally.unpublished.append((result.act, result.lang))
            target.unpublished[pair] = result.version_date
            self.stdout.write(f"{label}: not published: {result.unpublished}")
            return
        if not result.ok:
            error = result.error or (
                f"{result.unpublished}; a curated act must be published"
            )
            tally.fail(result.act, result.lang, error)
            self.stderr.write(self.style.ERROR(f"{label}: {error}"))
            return
        if result.unchanged:
            tally.unchanged += 1
            if options["verbosity"] > 1:
                self.stdout.write(
                    f"{label}: version {result.version_date} is up to date"
                )
            return
        for warning in result.warnings:
            self.stdout.write(self.style.WARNING(f"{label}: {warning}"))
        if options["verbosity"] > 1:
            for repair in result.repairs:
                self.stdout.write(f"{label}: repaired {repair}")
        articles = len(result.documents)
        tally.articles += articles
        details = (
            f"{articles} articles of version {result.version_date}"
            f" (valid until {result.valid_until or 'further notice'};"
            f" {result.repealed} repealed articles and "
            f"{result.skipped} other provisions left out; "
            f"{len(result.repairs)} words repaired from the HTML)"
        )
        if target.es is None:
            self.stdout.write(f"{label}: would index {details}")
            if tally.imported == 0:
                sample = json.dumps(
                    result.documents[0], ensure_ascii=False, indent=2
                )
                self.stdout.write(sample)
            tally.imported += 1
            return
        written = index_act_import(
            target.es, target.index, result, fresh=target.fresh
        )
        if written.refused:
            tally.fail(result.act, result.lang, written.refused)
            self.stderr.write(
                self.style.ERROR(f"{label}: not updated, {written.refused}")
            )
            return
        if written.errors:
            tally.fail(
                result.act,
                result.lang,
                f"{len(written.errors)} bulk errors",
            )
            self.stderr.write(
                self.style.ERROR(
                    f"{label}: {len(written.errors)} bulk errors, "
                    f"first: {written.errors[0]}"
                )
            )
        else:
            tally.imported += 1
        self.stdout.write(
            f"{label}: indexed {written.indexed} of {details}; "
            f"removed {written.deleted} stale"
        )

    def _record_unpublished(
        self, acts: list[FedlexAct] | None, target: _Target
    ) -> None:
        """Write the pairs not published on Fedlex into the index's mapping.

        ``acts`` is the whole catalogue (pairs of acts that left it are
        dropped), ``None`` for an ``--acts`` run. A failed write only warns:
        ``fedlex_status`` then reports those pairs as missing, and the next
        run asks Fedlex about them again.
        """
        if acts is not None:
            known = {act.sr for act in acts}
            target.unpublished = {
                pair: version
                for pair, version in target.unpublished.items()
                if pair[0] in known
            }
        if target.unpublished == target.recorded:
            return
        try:
            write_unpublished_versions(
                target.es, target.index, target.unpublished
            )
        except Exception as exc:
            self.stderr.write(
                self.style.WARNING(
                    f"Pairs not published on Fedlex not recorded: {exc}"
                )
            )
            return
        target.recorded = dict(target.unpublished)

    def _prune(
        self,
        acts: list[FedlexAct],
        target: _Target,
        tally: _Tally,
        max_pruned: int,
    ) -> None:
        """Delete the acts of the index that left the catalogue."""
        indexed_srs = {sr for sr, _ in target.indexed}
        obsolete = obsolete_srs(indexed_srs, acts)
        if not obsolete:
            return
        refusal = prune_refusal(
            obsolete, len(indexed_srs), max_acts=max_pruned
        )
        if refusal:
            tally.not_pruned = refusal
            self.stderr.write(self.style.ERROR(f"Not pruned: {refusal}"))
            return
        deleted = prune_acts(target.es, target.index, obsolete)
        self.stdout.write(
            f"Removed {deleted} articles of {len(obsolete)} acts that left "
            f"the catalogue (SR {', '.join(obsolete)})."
        )

    def _swap_refusal(
        self,
        alias: str,
        target: _Target,
        tally: _Tally,
        options: dict[str, Any],
    ) -> str:
        """Why the rebuilt index must not replace the served one, or ``""``."""
        refusal = tally.refusal(options["max_failures"])
        if refusal:
            return refusal
        problem = check_mapping(target.es, target.index)
        if problem:
            return problem
        lock = rebuild_lock(target.es, target.index)
        if lock is None or lock.owner != target.owner:
            holder = lock.owner if lock else "nobody"
            target.owner = ""
            return (
                f"'{target.index}' is no longer this run's rebuild (its lock "
                f"is held by {holder})"
            )
        if options["allow_shrink"]:
            return ""
        shrink = shrink_refusal(
            index_size(target.es, target.index), index_size(target.es, alias)
        )
        return f"{shrink}; --allow-shrink replaces it anyway" if shrink else ""

    def _refresh_coverage(self, es: Any) -> None:
        """Count the index for the coverage page now, not when its next
        visitor asks; the import is done whether or not it can."""
        try:
            refresh_statute_coverage(es)
        except Exception as error:
            self.stderr.write(
                self.style.WARNING(
                    "Coverage page not refreshed "
                    f"({type(error).__name__}): it counts the index again "
                    "within a day."
                )
            )

    def _finish(
        self,
        alias: str,
        languages: list[str],
        target: _Target,
        tally: _Tally,
        options: dict[str, Any],
    ) -> None:
        """Swap the alias after a rebuild, print the summary, fail on
        failures beyond the threshold."""
        if target.pending_swap:
            refusal = self._swap_refusal(alias, target, tally, options)
            if refusal:
                raise CommandError(
                    f"{refusal}; '{alias}' still serves the previous index. "
                    f"'{target.index}' is kept: fix or wait for the failures "
                    "and continue it with `import_fedlex --recreate "
                    "--resume`.\n" + _listed(tally.messages)
                )
            swap_alias(target.es, alias, target.index, replace_concrete=True)
            self.stdout.write(
                f"Alias '{alias}' now points to '{target.index}'."
            )
        if target.es is not None and alias == settings.FEDLEX_INDEX:
            self._refresh_coverage(target.es)
        verb = "Would index" if target.es is None else "Indexed"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb} {tally.articles} articles of {tally.total} acts "
                f"({', '.join(languages)}) into '{alias}'."
            )
        )
        self.stdout.write(
            f"{tally.imported} act versions imported, {tally.unchanged} up "
            f"to date, {len(tally.unpublished)} not published, "
            f"{len(tally.failed)} failed."
        )
        if tally.unpublished:
            self.stdout.write(tally.unpublished_summary())
        if tally.messages:
            failures = f"{len(tally.messages)} import(s) failed:\n" + _listed(
                tally.messages
            )
            whole = not _split(options["acts"])
            refusal = tally.refusal(options["max_failures"]) if whole else ""
            if whole and not refusal:
                self.stderr.write(
                    self.style.WARNING(
                        f"{failures}\n(within --max-failures "
                        f"{options['max_failures']:g}%: the run succeeds)"
                    )
                )
            else:
                raise CommandError(
                    f"{refusal}; {failures}" if refusal else failures
                )
        if tally.not_pruned:
            raise CommandError(f"Not pruned: {tally.not_pruned}")
