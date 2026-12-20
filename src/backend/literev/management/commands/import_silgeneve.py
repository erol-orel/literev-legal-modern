"""Import Geneva acts from silgeneve.ch into the Geneva statute index.

For each act — every act of the systematic table of the rsGE on
silgeneve.ch (the acts in force), the Geneva catalogue of ``lr_fedlex.geneva``
(the acts the corpus and the memos cite most, with their aliases) and every
act the index already holds, or the acts given with ``--acts`` (rsGE numbers
or abbreviations) — the act's
page on silgeneve.ch, the official Recueil systématique genevois (the text
in force; silgeneve publishes no structured format), is downloaded, split
into articles and written as one document per article to the Geneva
statute index (``settings.RSGE_INDEX``, an alias, ``rsge_articles`` by
default, with the mapping of the federal index). Pages are asked one at a
time, ``--delay`` seconds apart (2 by default), with a User-Agent that names
the application only.

An import writes into the index behind the alias: documents have stable
ids (``E 4 10:fr:10a``), so a run updates articles in place and deletes
those no longer in the act, unless the page is older than the indexed
version or would remove more than a few percent of the act's articles (a
partial parse looks like that): the act then keeps its text and counts as
failed. The first import creates the index and serves it as it fills.
``--recreate`` fills a new index and moves the alias to it at the end, only
when every act imported; otherwise the new index is deleted and the alias
keeps serving the previous one. ``--remove`` deletes acts (repealed, or
imported by mistake) and does nothing else.

A failed act never stops the run; the failures are listed at the end and
make the run exit non-zero. An act without articles (a treaty, an
agreement, a historical act written as running text) is skipped and listed,
unless more than ``MAX_SKIPPED_SHARE`` of the acts of a run of at least
``SKIPPED_SHARE_MIN_ACTS`` are. The coverage page counts the index again as
the run ends. silgeneve changes when the Grand Council adopts amendments:
a weekly run keeps the index current.

Examples
--------
Preview the Code pénal application act and the LPA without writing::

    python manage.py import_silgeneve --acts "LaCP,E 5 10" --dry-run

Update every act (weekly)::

    python manage.py import_silgeneve

Rebuild the index from scratch::

    python manage.py import_silgeneve --recreate
"""

from __future__ import annotations

import dataclasses

from typing import Any

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from literev.libs.coverage import refresh_geneva_statute_coverage
from literev.libs.statutes import (
    create_versioned_index,
    elasticsearch_client,
    index_documents,
    index_mapping_version,
    prune_acts,
)
from lr_fedlex import (
    CANTON,
    MAPPING_VERSION,
    GenevaCatalogue,
    SilgeneveClient,
    SilgeneveError,
    SilgeneveNoArticle,
    geneva_catalogue,
    import_geneva_act,
    indexed_versions,
    normalize_rsge_number,
    rsge_table_numbers,
    split_canton,
)
from lr_search import alias_state, swap_alias

#: Failures listed in the final error message.
MAX_LISTED_FAILURES = 50
# Acts without articles (treaties, agreements, historical acts written as
# running text: 27 of the 820 acts of the rsGE table on 20 December 2026)
# are skipped, not failed; more than this share of the acts skipped means
# the parser no longer reads silgeneve's pages, and fails the run.
MAX_SKIPPED_SHARE = 0.1
# The share is measured on runs of at least this many acts (a full run, not
# two acts named on the command line).
SKIPPED_SHARE_MIN_ACTS = 20


def _split(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def resolve_numbers(names: list[str], catalogue: GenevaCatalogue) -> list[str]:
    """The rsGE numbers of ``names``, in order and without repeats.

    A name is an rsGE number (``E 4 10``, any act silgeneve publishes) or
    the abbreviation of an act of the catalogue, bare or with the canton
    (``LaCP``, ``LPA/GE``).

    Raises
    ------
    CommandError
        When a name is neither.
    """
    numbers: list[str] = []
    unknown: list[str] = []
    for name in names:
        number = normalize_rsge_number(name)
        if number is None:
            base, canton = split_canton(name)
            act = (
                catalogue.find(base, marked=canton == CANTON)
                if canton in (None, CANTON)
                else None
            )
            number = act.number if act is not None else None
        if number is None:
            unknown.append(name)
        elif number not in numbers:
            numbers.append(number)
    if unknown:
        raise CommandError(
            f"not an rsGE number or a Geneva act of the catalogue: "
            f"{', '.join(unknown)}"
        )
    return numbers


@dataclasses.dataclass
class _Target:
    """Where the run writes: the served index, or a new one to swap in."""

    es: Any = None
    index: str = ""
    fresh: bool = False
    pending_swap: bool = False


@dataclasses.dataclass
class _Tally:
    imported: int = 0
    articles: int = 0
    repealed: int = 0
    failures: list[str] = dataclasses.field(default_factory=list)
    skipped: list[str] = dataclasses.field(default_factory=list)


class Command(BaseCommand):
    help = (
        "Import Geneva acts from silgeneve.ch into the Geneva statute index."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--acts",
            default="",
            help=(
                "Comma-separated rsGE numbers or abbreviations, e.g. "
                "'LaCP,E 5 10'. Default: every act of the rsGE table, the "
                "Geneva catalogue and every act the index holds."
            ),
        )
        parser.add_argument(
            "--index",
            default="",
            help="Index alias (default settings.RSGE_INDEX).",
        )
        parser.add_argument(
            "--recreate",
            action="store_true",
            help=(
                "Import every act into a new index and switch the alias to "
                "it at the end, when every act imported (not with --acts)."
            ),
        )
        parser.add_argument(
            "--remove",
            default="",
            help=(
                "Comma-separated rsGE numbers or abbreviations of acts to "
                "delete from the index; nothing else is done."
            ),
        )
        parser.add_argument(
            "--delay",
            type=float,
            default=2.0,
            help="Seconds between two requests to silgeneve.ch (default 2).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Download and parse, print the summary, write nothing.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        names = _split(options["acts"])
        removed = _split(options["remove"])
        self._check_options(options, names, removed)
        catalogue = geneva_catalogue()
        alias = options["index"] or settings.RSGE_INDEX
        if removed:
            self._remove(alias, resolve_numbers(removed, catalogue))
            return
        numbers = resolve_numbers(names, catalogue)
        target = _Target()
        held: list[str] = []
        if not options["dry_run"]:
            held = self._target(alias, options, target)
        if not names:
            numbers = [act.number for act in catalogue]
            for number in (*self._table(options), *sorted(held)):
                if number not in numbers:
                    numbers.append(number)
        tally = _Tally()
        try:
            self._import(numbers, catalogue, target, tally, options)
        except BaseException:
            self._abandon(alias, target)
            raise
        self._finish(alias, target, tally, len(numbers))

    def _table(self, options: dict[str, Any]) -> list[str]:
        """The acts of the rsGE table, or none when it cannot be read."""
        try:
            numbers = rsge_table_numbers(
                SilgeneveClient(delay=options["delay"]).fetch_table()
            )
        except SilgeneveError as exc:
            self.stderr.write(f"rsGE table not read ({exc}): its acts skipped")
            return []
        self.stdout.write(f"rsGE table: {len(numbers)} acts")
        return numbers

    @staticmethod
    def _check_options(
        options: dict[str, Any], names: list[str], removed: list[str]
    ) -> None:
        if options["recreate"] and names:
            raise CommandError(
                "--recreate rebuilds the whole index; it cannot be combined "
                "with --acts"
            )
        if removed and (names or options["recreate"] or options["dry_run"]):
            raise CommandError(
                "--remove only deletes acts; it cannot be combined with "
                "--acts, --recreate or --dry-run"
            )
        if options["delay"] < 0:
            raise CommandError("--delay must not be negative")

    def _target(
        self, alias: str, options: dict[str, Any], target: _Target
    ) -> list[str]:
        """Set the index to write to; return the acts the served index
        holds."""
        es = elasticsearch_client()
        target.es = es
        state = alias_state(es, alias)
        if state.concrete:
            raise CommandError(
                f"'{alias}' is an index, not an alias; delete it or choose "
                "another --index"
            )
        if state.exists and len(state.indices) != 1:
            raise CommandError(
                f"alias '{alias}' points to several indexes "
                f"({', '.join(state.indices)})"
            )
        held = (
            sorted({version.sr for version in indexed_versions(es, alias)})
            if state.exists
            else []
        )
        if options["recreate"] or not state.exists:
            target.index = create_versioned_index(es, alias)
            target.fresh = True
            self.stdout.write(f"Created index '{target.index}'.")
            if state.exists:
                target.pending_swap = True
            else:
                # First import: nothing to protect, serve as it fills.
                swap_alias(es, alias, target.index)
                self.stdout.write(
                    f"Alias '{alias}' points to '{target.index}'."
                )
            return held
        target.index = state.indices[0]
        version = index_mapping_version(es, target.index)
        if version != MAPPING_VERSION:
            raise CommandError(
                f"index '{target.index}' has mapping version {version}, the "
                f"code expects {MAPPING_VERSION}; rebuild it with "
                "`manage.py import_silgeneve --recreate`"
            )
        return held

    def _import(
        self,
        numbers: list[str],
        catalogue: GenevaCatalogue,
        target: _Target,
        tally: _Tally,
        options: dict[str, Any],
    ) -> None:
        """Download, parse and write each act, one page at a time."""
        client = SilgeneveClient(delay=options["delay"])
        for position, number in enumerate(numbers, start=1):
            prefix = f"[{position}/{len(numbers)}] rsGE {number}"
            try:
                result = import_geneva_act(client, number, catalogue=catalogue)
            except SilgeneveNoArticle:
                tally.skipped.append(number)
                self.stdout.write(f"{prefix}: no article (skipped)")
                continue
            except Exception as exc:
                tally.failures.append(f"{number}: {exc}")
                self.stderr.write(self.style.WARNING(f"{prefix}: {exc}"))
                continue
            line = (
                f"{prefix} {result.act.abbreviation or '-'}: "
                f"{len(result.documents)} articles, version "
                f"{result.version_date or '?'}"
            )
            if result.parsed.repealed:
                line += f", {len(result.parsed.repealed)} repealed"
            if not result.documents:
                tally.failures.append(f"{number}: no article")
                self.stderr.write(self.style.WARNING(f"{line}: no article"))
                continue
            if target.es is not None:
                write = index_documents(
                    target.es,
                    target.index,
                    sr=result.act.number,
                    lang="fr",
                    documents=result.documents,
                    version_date=result.version_date,
                    fresh=target.fresh,
                )
                if write.refused or write.errors:
                    reason = write.refused or (
                        f"{len(write.errors)} documents not written"
                    )
                    tally.failures.append(f"{number}: {reason}")
                    self.stderr.write(self.style.WARNING(f"{line}: {reason}"))
                    continue
                if write.deleted:
                    line += f", {write.deleted} removed"
            tally.imported += 1
            tally.articles += len(result.documents)
            tally.repealed += len(result.parsed.repealed)
            self.stdout.write(line)

    def _abandon(self, alias: str, target: _Target) -> None:
        """A rebuild that stops is deleted: the alias still serves the
        previous index."""
        if target.pending_swap and target.es is not None:
            target.es.indices.delete(index=target.index)
            self.stderr.write(
                f"Stopped; '{alias}' still serves the previous index, "
                f"'{target.index}' was deleted."
            )

    def _finish(
        self, alias: str, target: _Target, tally: _Tally, total: int
    ) -> None:
        summary = (
            f"Imported {tally.imported}/{total} acts, {tally.articles} "
            f"articles ({tally.repealed} repealed articles left out)."
        )
        if tally.skipped:
            summary += (
                f" {len(tally.skipped)} acts without articles skipped: "
                + ", ".join(tally.skipped[:MAX_LISTED_FAILURES])
                + "."
            )
        if (
            total >= SKIPPED_SHARE_MIN_ACTS
            and len(tally.skipped) > MAX_SKIPPED_SHARE * total
        ):
            tally.failures.append(
                f"{len(tally.skipped)} of {total} acts without articles: "
                "the parser no longer reads silgeneve's pages"
            )
        if target.es is None:
            self.stdout.write(f"{summary} Dry run: nothing written.")
        else:
            target.es.indices.refresh(index=target.index)
            if target.pending_swap:
                if tally.failures:
                    self._abandon(alias, target)
                else:
                    swap_alias(target.es, alias, target.index)
                    self.stdout.write(
                        f"Alias '{alias}' points to '{target.index}'."
                    )
            refresh_geneva_statute_coverage(target.es)
            self.stdout.write(summary)
        if tally.failures:
            listed = "; ".join(tally.failures[:MAX_LISTED_FAILURES])
            more = len(tally.failures) - MAX_LISTED_FAILURES
            if more > 0:
                listed += f" (+{more})"
            raise CommandError(f"{len(tally.failures)} acts failed: {listed}")

    def _remove(self, alias: str, numbers: list[str]) -> None:
        """Delete every document of the acts ``numbers``."""
        es = elasticsearch_client()
        state = alias_state(es, alias)
        if not state.exists:
            raise CommandError(f"'{alias}' does not exist")
        deleted = prune_acts(es, alias, numbers)
        refresh_geneva_statute_coverage(es)
        self.stdout.write(
            f"Removed {deleted} articles of {', '.join(numbers)}."
        )
