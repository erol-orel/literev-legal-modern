"""Import the acts in force of the cantons other than Geneva into the
cantonal statute index.

The cantons publish their systematic collections on several platforms
(``lr_fedlex.CANTONAL_SOURCES``): LexWork (19 cantons: Aargau, Bern,
Fribourg, Valais, ...), the BLV of Vaud, the RSN of Neuchâtel, the RL of
Ticino, the LS of Zurich and the RSJU of Jura (PDF). For each canton — all
of them, or those given with ``--cantons`` — the list of the acts in force
is read, then each act with a text is downloaded (every language the canton
publishes it in), split into articles and written as one document per
article and language to the cantonal statute index (``settings.CANTONAL_INDEX``, an alias, ``cantonal_articles`` by
default, with the mapping of the federal index; ``sr`` is the canton and
the act's number, ``BE 161.1``). Requests are made one at a time,
``--delay`` seconds apart (1 by default), with a User-Agent that names the
application only. An act LexWork publishes as a PDF only is skipped and counted.

Documents have stable ids (``BE 161.1:fr:10a``): a run updates articles in
place and deletes those no longer in the act, unless the act is older than
the indexed version or would lose more than a few percent of its articles
(the act then keeps its text and counts as failed). The acts of a canton
the index holds but the canton no longer lists in force (repealed) are
deleted, once its list was read. The first import creates the index and
serves it as it fills; ``--recreate`` fills a new index and moves the alias
to it at the end, only when every act imported. ``--remove`` deletes acts
and does nothing else. A failed act never stops the run; the failures are
listed at the end and make the run exit non-zero. The coverage page counts
the index again as the run ends. A weekly run keeps the index current.

Examples
--------
Preview two Bern acts without writing::

    python manage.py import_cantonal_statutes --cantons BE --acts "161.1,155.21" --dry-run

Update every canton (weekly)::

    python manage.py import_cantonal_statutes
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

from literev.libs.coverage import refresh_cantonal_statute_coverage
from literev.libs.statutes import (
    create_versioned_index,
    elasticsearch_client,
    index_documents,
    index_mapping_version,
    prune_acts,
)
from lr_fedlex import (
    CANTONAL_SOURCES,
    MAPPING_VERSION,
    CantonalListing,
    CantonalNoArticle,
    CantonalParseError,
    CantonalSource,
    CantonalSourceError,
    cantonal_sources,
    cantonal_sr,
    import_cantonal_act,
    indexed_versions,
    split_cantonal_sr,
)
from lr_search import alias_state, swap_alias

#: Failures listed in the final error message.
MAX_LISTED_FAILURES = 50


def _split(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def resolve_cantons(names: list[str]) -> list[str]:
    """The cantons ``names`` names (all of them when empty).

    Raises
    ------
    CommandError
        When a name is not the code of a canton of the cantonal index.
    """
    if not names:
        return sorted(CANTONAL_SOURCES)
    cantons = [name.upper() for name in names]
    unknown = [code for code in cantons if code not in CANTONAL_SOURCES]
    if unknown:
        raise CommandError(
            f"not a canton of the cantonal index: {', '.join(unknown)} "
            f"(one of {', '.join(sorted(CANTONAL_SOURCES))})"
        )
    return list(dict.fromkeys(cantons))


def resolve_removed(names: list[str]) -> list[str]:
    """The ``sr`` of the acts to remove: ``BE 161.1`` (canton and number).

    Raises
    ------
    CommandError
        When a name is not a canton code followed by a number.
    """
    srs: list[str] = []
    for name in names:
        canton, _, number = name.strip().partition(" ")
        located = split_cantonal_sr(f"{canton.upper()} {number}")
        if located is None:
            raise CommandError(
                f"not a canton and an act number (e.g. 'BE 161.1'): {name}"
            )
        srs.append(cantonal_sr(*located))
    return srs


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
    removed: int = 0
    pdf_only: int = 0
    failures: list[str] = dataclasses.field(default_factory=list)
    skipped: list[str] = dataclasses.field(default_factory=list)


class Command(BaseCommand):
    help = (
        "Import the acts in force of the cantons other than Geneva into the "
        "cantonal statute index."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--cantons",
            default="",
            help=(
                "Comma-separated canton codes, e.g. 'BE,VD,ZH'. Default: "
                "every canton of the cantonal index."
            ),
        )
        parser.add_argument(
            "--acts",
            default="",
            help=(
                "Comma-separated act numbers of the one canton given with "
                "--cantons, e.g. '161.1,155.21'. Default: every act in force."
            ),
        )
        parser.add_argument(
            "--index",
            default="",
            help="Index alias (default settings.CANTONAL_INDEX).",
        )
        parser.add_argument(
            "--recreate",
            action="store_true",
            help=(
                "Import every act into a new index and switch the alias to "
                "it at the end, when every act imported (not with --cantons "
                "or --acts)."
            ),
        )
        parser.add_argument(
            "--remove",
            default="",
            help=(
                "Comma-separated acts to delete from the index, each a canton "
                "and a number ('BE 161.1'); nothing else is done."
            ),
        )
        parser.add_argument(
            "--delay",
            type=float,
            default=1.0,
            help="Seconds between two requests (default 1).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Download and parse, print the summary, write nothing.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        cantons = resolve_cantons(_split(options["cantons"]))
        acts = _split(options["acts"])
        removed = _split(options["remove"])
        self._check_options(options, cantons, acts, removed)
        alias = options["index"] or settings.CANTONAL_INDEX
        if removed:
            self._remove(alias, resolve_removed(removed))
            return
        target = _Target()
        held: dict[str, set[str]] = {}
        if not options["dry_run"]:
            held = self._target(alias, options, target)
        sources = cantonal_sources(delay=options["delay"])
        tally = _Tally()
        try:
            for canton in cantons:
                self._canton(
                    sources[canton], canton, acts, held, target, tally
                )
        except BaseException:
            self._abandon(alias, target)
            raise
        self._finish(alias, target, tally)

    @staticmethod
    def _check_options(
        options: dict[str, Any],
        cantons: list[str],
        acts: list[str],
        removed: list[str],
    ) -> None:
        if acts and (not options["cantons"] or len(cantons) != 1):
            raise CommandError("--acts needs exactly one canton (--cantons)")
        if options["recreate"] and (options["cantons"] or acts):
            raise CommandError(
                "--recreate rebuilds the whole index; it cannot be combined "
                "with --cantons or --acts"
            )
        if removed and (acts or options["recreate"] or options["dry_run"]):
            raise CommandError(
                "--remove only deletes acts; it cannot be combined with "
                "--acts, --recreate or --dry-run"
            )
        if options["delay"] < 0:
            raise CommandError("--delay must not be negative")

    def _target(
        self, alias: str, options: dict[str, Any], target: _Target
    ) -> dict[str, set[str]]:
        """Set the index to write to; return the acts the served index
        holds, by canton."""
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
        held: dict[str, set[str]] = {}
        if state.exists:
            for indexed in indexed_versions(es, alias):
                located = split_cantonal_sr(indexed.sr)
                if located is not None:
                    held.setdefault(located[0], set()).add(indexed.sr)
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
            return {} if target.pending_swap else held
        target.index = state.indices[0]
        version = index_mapping_version(es, target.index)
        if version != MAPPING_VERSION:
            raise CommandError(
                f"index '{target.index}' has mapping version {version}, the "
                f"code expects {MAPPING_VERSION}; rebuild it with "
                "`manage.py import_cantonal_statutes --recreate`"
            )
        return held

    def _canton(
        self,
        source: CantonalSource,
        canton: str,
        acts: list[str],
        held: dict[str, set[str]],
        target: _Target,
        tally: _Tally,
    ) -> None:
        """Import the acts of one canton; delete those it no longer lists."""
        try:
            listing = source.fetch_index(canton)
        except (CantonalSourceError, CantonalParseError) as exc:
            tally.failures.append(f"{canton}: list of acts not read ({exc})")
            self.stderr.write(
                self.style.WARNING(f"{canton}: list of acts not read: {exc}")
            )
            return
        structured = [entry for entry in listing if entry.structured]
        tally.pdf_only += len(listing) - len(structured)
        entries = structured
        if acts:
            by_number = {entry.number: entry for entry in listing}
            entries = [
                by_number.get(number) or CantonalListing(number, "")
                for number in acts
            ]
        self.stdout.write(
            f"{canton}: {len(listing)} acts in force, "
            f"{len(structured)} with a text"
            + (f", {len(entries)} asked" if acts else "")
        )
        for position, entry in enumerate(entries, start=1):
            self._act(
                source, canton, entry, position, len(entries), target, tally
            )
        in_force = {cantonal_sr(canton, entry.number) for entry in listing}
        gone = sorted(held.get(canton, set()) - in_force)
        if gone and not acts and target.es is not None and listing:
            deleted = prune_acts(target.es, target.index, gone)
            tally.removed += len(gone)
            self.stdout.write(
                f"{canton}: {len(gone)} acts no longer in force removed "
                f"({deleted} articles): {', '.join(gone[:20])}"
            )

    def _act(
        self,
        source: CantonalSource,
        canton: str,
        entry: CantonalListing,
        position: int,
        total: int,
        target: _Target,
        tally: _Tally,
    ) -> None:
        """Download, parse and write one act."""
        sr = cantonal_sr(canton, entry.number)
        prefix = f"[{position}/{total}] {sr}"
        try:
            result = import_cantonal_act(source, canton, entry)
        except CantonalNoArticle:
            tally.skipped.append(sr)
            self.stdout.write(f"{prefix}: no article (skipped)")
            return
        except Exception as exc:
            tally.failures.append(f"{sr}: {exc}")
            self.stderr.write(self.style.WARNING(f"{prefix}: {exc}"))
            return
        articles = sum(len(documents) for _, documents in result.documents)
        line = (
            f"{prefix} {result.act.abbreviation('') or '-'}: {articles} "
            f"articles ({', '.join(lang for lang, _ in result.documents)}), "
            f"version {result.version_date or '?'}"
        )
        if result.repealed:
            line += f", {len(result.repealed)} repealed"
        if target.es is not None:
            for lang, documents in result.documents:
                write = index_documents(
                    target.es,
                    target.index,
                    sr=sr,
                    lang=lang,
                    documents=documents,
                    version_date=result.version_date,
                    fresh=target.fresh,
                )
                if write.refused or write.errors:
                    reason = write.refused or (
                        f"{len(write.errors)} documents not written"
                    )
                    tally.failures.append(f"{sr} ({lang}): {reason}")
                    self.stderr.write(self.style.WARNING(f"{line}: {reason}"))
                    return
                if write.deleted:
                    line += f", {write.deleted} removed ({lang})"
        tally.imported += 1
        tally.articles += articles
        tally.repealed += len(result.repealed)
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

    def _finish(self, alias: str, target: _Target, tally: _Tally) -> None:
        summary = (
            f"Imported {tally.imported} acts, {tally.articles} articles "
            f"({tally.repealed} repealed articles left out); "
            f"{tally.pdf_only} acts without a text (PDF only on LexWork)"
        )
        if tally.removed:
            summary += f"; {tally.removed} acts no longer in force removed"
        if tally.skipped:
            summary += (
                f"; {len(tally.skipped)} acts without articles skipped: "
                + ", ".join(tally.skipped[:MAX_LISTED_FAILURES])
            )
        summary += "."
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
            refresh_cantonal_statute_coverage(target.es)
            self.stdout.write(summary)
        if tally.failures:
            listed = "; ".join(tally.failures[:MAX_LISTED_FAILURES])
            more = len(tally.failures) - MAX_LISTED_FAILURES
            if more > 0:
                listed += f" (+{more})"
            raise CommandError(f"{len(tally.failures)} acts failed: {listed}")

    def _remove(self, alias: str, srs: list[str]) -> None:
        """Delete every document of the acts ``srs``."""
        es = elasticsearch_client()
        state = alias_state(es, alias)
        if not state.exists:
            raise CommandError(f"'{alias}' does not exist")
        deleted = prune_acts(es, alias, srs)
        refresh_cantonal_statute_coverage(es)
        self.stdout.write(f"Removed {deleted} articles of {', '.join(srs)}.")
