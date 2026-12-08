"""Import federal acts from Fedlex into the statute index.

For each act of the ``lr_fedlex`` catalogue (the curated acts and every act
of the internal Classified Compilation in force listed in the catalogue
file ``settings.FEDLEX_CATALOGUE_PATH`` that ``build_fedlex_catalogue``
writes, or the acts given with ``--acts``) and each language, the current consolidated version is found through the Fedlex
SPARQL endpoint, its Akoma Ntoso XML is downloaded and split into articles
(words the XML glued together are split again from the HTML of the same
version), and one document per article is written to the statute index
(``settings.FEDLEX_INDEX``, an alias, ``fedlex_articles`` by default).

An incremental import writes into the index behind the alias: documents
have stable ids (``312.0:fr:429``), so re-running updates articles in place,
and articles that are no longer part of the current version are removed -
unless Fedlex returned an older version than the indexed one, or the new
version would remove more than a few percent of the act's articles (a
partial parse looks like that), in which case the act is left untouched and
the command fails. An act whose current version is already indexed whole
(same version and end date, every article present, built from the act's
current catalogue entry) is not downloaded again (``--force`` re-imports
it), so an interrupted run resumes where it stopped when it is started
again. A run over the whole catalogue also removes the
acts that left it (repealed since the catalogue was generated), unless they
are more than a few percent of the index. ``--stale`` only imports the acts
and languages that are missing, incomplete or whose indexed version has
expired, without asking Fedlex about the others: the daily cron run.

``--recreate`` rebuilds everything into a new index and moves the alias to
it at the end, so the API keeps serving the previous index during the
rebuild; it is the way to apply a mapping change and to replace an index
created before aliases were used. The alias moves when every curated act
imported and at most ``--max-failures`` percent of the imports failed; the
failures are listed and the command fails either way. A rebuild that stops
(interrupted, or refused) keeps its index: ``--recreate --resume``
continues filling it, while a new ``--recreate`` deletes it first.

A failed act never stops the run; it is reported at the end.

Examples
--------
Preview the Criminal Procedure Code and the ECHR without writing anything::

    python manage.py import_fedlex --acts CPP,CEDH --dry-run

Update the whole catalogue in French, German and Italian::

    python manage.py import_fedlex

Import what is missing or expired (daily)::

    python manage.py import_fedlex --stale

Rebuild the index from scratch (whole catalogue only), and resume it::

    python manage.py import_fedlex --recreate
    python manage.py import_fedlex --recreate --resume
"""

from __future__ import annotations

import dataclasses
import datetime as dt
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
    describe_catalogue,
    elasticsearch_client,
    index_act_import,
    prune_acts,
)
from lr_fedlex import (
    LANGUAGES,
    ActImport,
    FedlexAct,
    FedlexClient,
    IndexedVersion,
    act_entry,
    catalogue_source,
    import_act,
    indexed_versions,
    obsolete_srs,
    prune_refusal,
    rebuild_refusal,
    resolve_acts,
    settled_version,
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


def _split(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


@dataclasses.dataclass
class _Target:
    """The index the run writes to and what it already holds."""

    es: Any = None
    index: str = ""
    fresh: bool = False
    pending_swap: bool = False
    indexed: dict[tuple[str, str], list[IndexedVersion]] = dataclasses.field(
        default_factory=dict
    )


@dataclasses.dataclass
class _Tally:
    """What a run did, for the summary and the swap decision."""

    total: int = 0
    articles: int = 0
    imported: int = 0
    unchanged: int = 0
    attempted: int = 0
    failed: list[tuple[FedlexAct, str]] = dataclasses.field(
        default_factory=list
    )
    messages: list[str] = dataclasses.field(default_factory=list)
    not_pruned: str = ""

    def fail(self, act: FedlexAct, lang: str, message: str) -> None:
        self.failed.append((act, lang))
        self.messages.append(f"{act.label(lang)} {lang}: {message}")


def _listed(messages: list[str]) -> str:
    shown = messages[:MAX_LISTED_FAILURES]
    more = len(messages) - len(shown)
    return "\n".join(shown) + (f"\n... and {more} more" if more else "")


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
                "Only import acts and languages that are missing, incomplete "
                "or expired in the index."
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
                "Percent of failed imports a rebuild may have and still "
                "replace the served index (default 5; curated acts must "
                "never fail)."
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
        if source.error and not names:
            # The packaged acts alone would shrink the index.
            raise CommandError(
                f"catalogue file {source.path} is unusable ({source.error}); "
                "run `manage.py build_fedlex_catalogue`, or import single "
                "acts with --acts"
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
        target = (
            _Target() if options["dry_run"] else self._target(alias, options)
        )
        tally = _Tally(total=len(acts))
        try:
            self._import(acts, languages, target, tally, options)
            if target.es is not None:
                if not _split(options["acts"]) and not target.fresh:
                    self._prune(acts, target, tally)
                target.es.indices.refresh(index=target.index)
        except BaseException:
            if target.pending_swap:
                self.stderr.write(
                    f"Stopped; '{alias}' still serves the previous index. "
                    f"'{target.index}' is kept: continue it with "
                    "`import_fedlex --recreate --resume`."
                )
            raise
        self._finish(alias, languages, target, tally, options)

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

    def _target(self, alias: str, options: dict[str, Any]) -> _Target:
        """The index to write to: the served one, or a (resumed) rebuild."""
        es = elasticsearch_client()
        state = alias_state(es, alias)
        target = _Target(es=es)
        if options["recreate"] or not state.exists:
            # A legacy concrete statute index is replaced; any other index
            # behind the alias is not deleted.
            refusal = swap_refusal(state, replace_concrete=True)
            if refusal:
                raise CommandError(refusal)
            unfinished = detached_versions(es, alias)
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
        return target

    @staticmethod
    def _wanted(
        act: FedlexAct,
        languages: list[str],
        target: _Target,
        stale: bool,
    ) -> list[str]:
        """Languages of ``act`` to import (``--stale`` keeps those due)."""
        if not stale:
            return languages
        today = dt.date.today()
        due = []
        for lang in languages:
            version = settled_version(target.indexed.get((act.sr, lang), []))
            if (
                version is None
                or version_status(version.valid_until, today, 0) == "expired"
            ):
                due.append(lang)
        return due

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
        acts: list[FedlexAct],
        languages: list[str],
        target: _Target,
        tally: _Tally,
        options: dict[str, Any],
    ) -> None:
        """Import every act and language; failures go to ``tally``."""
        fedlex = FedlexClient()
        consecutive_errors = 0
        for position, act in enumerate(acts, start=1):
            wanted = self._wanted(act, languages, target, options["stale"])
            if not wanted:
                tally.unchanged += len(languages)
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
                )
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
        if not result.ok:
            tally.fail(result.act, result.lang, result.error)
            self.stderr.write(self.style.ERROR(f"{label}: {result.error}"))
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

    def _prune(
        self, acts: list[FedlexAct], target: _Target, tally: _Tally
    ) -> None:
        """Delete the acts of the index that left the catalogue."""
        indexed_srs = {sr for sr, _ in target.indexed}
        obsolete = obsolete_srs(indexed_srs, acts)
        if not obsolete:
            return
        refusal = prune_refusal(obsolete, len(indexed_srs))
        if refusal:
            tally.not_pruned = refusal
            self.stderr.write(self.style.ERROR(f"Not pruned: {refusal}"))
            return
        deleted = prune_acts(target.es, target.index, obsolete)
        self.stdout.write(
            f"Removed {deleted} articles of {len(obsolete)} acts that left "
            f"the catalogue (SR {', '.join(obsolete)})."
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
        failures."""
        if target.pending_swap:
            refusal = rebuild_refusal(
                tally.failed,
                tally.attempted,
                max_share=options["max_failures"] / 100,
            )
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
        verb = "Would index" if target.es is None else "Indexed"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb} {tally.articles} articles of {tally.total} acts "
                f"({', '.join(languages)}) into '{alias}'."
            )
        )
        self.stdout.write(
            f"{tally.imported} act versions imported, {tally.unchanged} up "
            f"to date, {len(tally.failed)} failed."
        )
        if tally.messages:
            raise CommandError(
                f"{len(tally.messages)} import(s) failed:\n"
                + _listed(tally.messages)
            )
        if tally.not_pruned:
            raise CommandError(f"Not pruned: {tally.not_pruned}")
