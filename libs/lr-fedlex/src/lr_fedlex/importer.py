"""Download, parse and turn an act into ``fedlex_articles`` documents."""

from __future__ import annotations

import datetime as dt

from dataclasses import dataclass, replace
from typing import Any, Callable, Mapping, Sequence

from .catalogue import ActCatalogue, FedlexAct, default_catalogue
from .client import FedlexClient, FedlexError, PublishedFormats, eli_order
from .htmlcheck import repair_articles
from .index import act_entry, article_doc_id, article_document
from .parser import FedlexParseError, parse_act

__all__ = [
    "ActImport",
    "import_act",
    "rebuild_refusal",
    "resolve_acts",
]


@dataclass(frozen=True, slots=True)
class ActImport:
    """Outcome of importing one act in one language.

    ``documents`` are ready for :func:`lr_fedlex.iter_bulk_actions`.
    ``repealed`` counts the repealed articles and ``skipped`` the other
    provisions left out (separately numbered transitional blocks, articles
    nested in another one by a Fedlex defect); see
    :class:`lr_fedlex.ParsedAct`. ``valid_until`` is the last day of the
    version (empty when open-ended) and ``repairs`` lists the words split
    again from the HTML. ``error`` is set when nothing could be imported.
    ``unchanged`` is set, without documents, when the index already holds
    the current version (see ``indexed`` in :func:`import_act`).
    ``unpublished`` says why, when Fedlex publishes no Akoma Ntoso version
    of the act in that language, or one without any article (a fact, not a
    failure: there is nothing to import); ``version_date`` is then the act's
    latest version on Fedlex.
    """

    act: FedlexAct
    lang: str
    version_date: str = ""
    url: str = ""
    documents: tuple[dict[str, Any], ...] = ()
    repealed: int = 0
    skipped: int = 0
    warnings: tuple[str, ...] = ()
    error: str = ""
    valid_until: str = ""
    repairs: tuple[str, ...] = ()
    unchanged: bool = False
    unpublished: str = ""

    @property
    def ok(self) -> bool:
        """Whether the act was imported (or found up to date)."""
        return not self.error and not self.unpublished

    @property
    def doc_ids(self) -> list[str]:
        """Document ids of :attr:`documents`."""
        return [
            article_doc_id(doc["sr"], doc["lang"], doc["article"])
            for doc in self.documents
        ]


def resolve_acts(
    names: Sequence[str] | None, catalogue: ActCatalogue | None = None
) -> list[FedlexAct]:
    """Catalogue acts for abbreviations or SR numbers (all when empty).

    ``catalogue`` defaults to :func:`lr_fedlex.default_catalogue`; with no
    name, every act of it is returned, curated acts first.

    Raises
    ------
    ValueError
        When a name is not in the catalogue, or is an abbreviation the
        catalogue does not resolve (several acts use it: give the SR
        number).
    """
    source = catalogue or default_catalogue()
    cleaned = [name.strip() for name in names or () if name and name.strip()]
    if not cleaned:
        return list(source.acts)
    acts: list[FedlexAct] = []
    unknown: list[str] = []
    ambiguous: list[str] = []
    for name in cleaned:
        act = source.find(name)
        if act is None:
            (ambiguous if source.ambiguous(name) else unknown).append(name)
        elif act not in acts:
            acts.append(act)
    problems = []
    if unknown:
        problems.append(
            "not in the Fedlex catalogue: " + ", ".join(sorted(unknown))
        )
    if ambiguous:
        problems.append(
            "abbreviation of several acts or withheld, give the SR number: "
            + ", ".join(sorted(ambiguous))
        )
    if problems:
        raise ValueError("; ".join(problems))
    return acts


def rebuild_refusal(
    failed: Sequence[tuple[FedlexAct, str]],
    attempted: int,
    *,
    max_share: float = 0.05,
) -> str:
    """Why a rebuilt index must not replace the served one, or ``""``.

    A rebuild of the whole catalogue meets acts whose file cannot be
    downloaded or does not parse in some language; refusing the whole index
    for one such ordinance would keep the served index, and its expired
    versions, in service. The rebuilt index replaces the served one unless a
    curated act (``kind == "core"``) failed, or more than ``max_share`` of
    the ``attempted`` act/language imports failed.

    Parameters
    ----------
    failed
        ``(act, lang)`` of each failed import.
    attempted
        Number of act/language imports of the run, failed ones included. A
        pair Fedlex publishes no Akoma Ntoso version of
        (:attr:`ActImport.unpublished`) is not an import: it counts neither
        here nor in ``failed``.
    max_share
        Share of failed imports above which the rebuild is refused.

    Returns
    -------
    str
        The reason to refuse, or ``""``.
    """
    core = sorted(
        {f"{act.label(lang)} {lang}" for act, lang in failed if act.is_curated}
    )
    if core:
        return "curated act(s) failed: " + ", ".join(core)
    if failed and len(failed) > attempted * max_share:
        return (
            f"{len(failed)} of {attempted} imports failed, more than "
            f"{max_share:.0%}"
        )
    return ""


def _without_akn(
    act: FedlexAct, lang: str, published: PublishedFormats | str
) -> ActImport:
    """The outcome for a language the versions query listed no Akoma Ntoso
    file in, given the answer of the formats query (or why it failed)."""
    if isinstance(published, str):
        return ActImport(
            act=act,
            lang=lang,
            error=(
                f"no Akoma Ntoso file listed in {lang}; checking what Fedlex "
                f"publishes failed: {published}"
            ),
        )
    if not published.found:
        return ActImport(
            act=act,
            lang=lang,
            error=(
                f"Fedlex lists no version of SR {act.sr} in force (repealed "
                "since the catalogue was built?)"
            ),
        )
    formats = published.formats.get(lang, ())
    if "xml" in formats:
        return ActImport(
            act=act,
            lang=lang,
            version_date=published.version_date,
            error=(
                f"Fedlex lists an Akoma Ntoso file in {lang} that the "
                "versions query did not return"
            ),
        )
    files = f"only {', '.join(formats)}" if formats else f"no file in {lang}"
    return ActImport(
        act=act,
        lang=lang,
        version_date=published.version_date,
        unpublished=f"no Akoma Ntoso version in {lang} on Fedlex ({files})",
    )


def _other_act(fedlex_eli: str, catalogue_eli: str) -> bool:
    """Whether Fedlex consolidates another act under the SR number than the
    catalogue lists, one the catalogue should have chosen: not enacted after
    it (a total revision since the catalogue was built is, see
    :func:`lr_fedlex.eli_order`)."""
    return (
        bool(fedlex_eli)
        and fedlex_eli != catalogue_eli
        and eli_order(fedlex_eli) <= eli_order(catalogue_eli)
    )


def import_act(
    client: FedlexClient,
    act: FedlexAct,
    languages: Sequence[str],
    *,
    on: dt.date | None = None,
    indexed: Mapping[str, tuple[str, str]] | None = None,
    before_request: Callable[[], None] | None = None,
) -> list[ActImport]:
    """Import ``act`` in each of ``languages`` from its current version.

    One SPARQL query finds the current version in every language, then each
    language's Akoma Ntoso file is downloaded and parsed, and words the XML
    glued together are split again using the HTML manifestation of the same
    version (see :mod:`lr_fedlex.htmlcheck`; an HTML download failure only
    produces a warning). Failures are reported per language in
    :attr:`ActImport.error`, never raised.

    A language the versions query lists no Akoma Ntoso file in is checked
    with a second query (:meth:`FedlexClient.published_formats`): it comes
    back :attr:`ActImport.unpublished` only when that query answered, lists
    a version of the act in force and no ``xml`` file in that language;
    otherwise (the query failed, no version of the act, or an ``xml`` file
    after all) it is an :attr:`ActImport.error`. A Fedlex outage is
    therefore never taken for an act that is not published. A language whose
    Akoma Ntoso file holds no article (no ``<body>``) comes back
    :attr:`ActImport.unpublished` too.

    When Fedlex's current version belongs to another act than the
    catalogue entry's (another ELI), the language is an
    :attr:`ActImport.error` (the catalogue chose the wrong act of the SR
    number: its title and abbreviations would label another act's text),
    unless that act was enacted after the catalogue's (a total revision
    since the catalogue was built): it is then imported, with a warning, and
    its links use Fedlex's ELI.

    ``indexed`` maps a language to the ``(version_date, valid_until)`` the
    index holds for the act: a language whose current version has the same
    dates is not downloaded and comes back :attr:`ActImport.unchanged`.

    ``before_request`` is called before each request to Fedlex (the SPARQL
    queries, each download): a caller renews a lock there, since one act can
    take many minutes when Fedlex needs retries. What it raises propagates.
    """
    ready = before_request or (lambda: None)
    day = on or dt.date.today()
    ready()
    try:
        files = client.current_files(act.sr, on=day)
    except FedlexError as exc:
        return [
            ActImport(act=act, lang=lang, error=str(exc)) for lang in languages
        ]
    versions = {
        lang: formats["xml"]
        for lang, formats in files.items()
        if "xml" in formats
    }
    published: PublishedFormats | str = ""
    if any(lang not in versions for lang in languages):
        ready()
        try:
            published = client.published_formats(act.sr, on=day)
        except FedlexError as exc:
            published = str(exc)
    latest = max((v.version_date for v in versions.values()), default="")
    results = []
    for lang in languages:
        manifestation = versions.get(lang)
        if manifestation is None:
            results.append(_without_akn(act, lang, published))
            continue
        held = (indexed or {}).get(lang)
        if held == (manifestation.version_date, manifestation.valid_until):
            results.append(
                ActImport(
                    act=act,
                    lang=lang,
                    version_date=manifestation.version_date,
                    url=manifestation.url,
                    valid_until=manifestation.valid_until,
                    unchanged=True,
                )
            )
            continue
        if _other_act(manifestation.eli, act.eli):
            results.append(
                ActImport(
                    act=act,
                    lang=lang,
                    version_date=manifestation.version_date,
                    url=manifestation.url,
                    error=(
                        f"Fedlex's act under SR {act.sr} is "
                        f"{manifestation.eli}, the catalogue lists "
                        f"{act.eli}: rebuild the catalogue "
                        "(build_fedlex_catalogue)"
                    ),
                )
            )
            continue
        warnings: list[str] = []
        ready()
        try:
            parsed = parse_act(
                client.download(manifestation.url), annexes=act.annexes
            )
        except (FedlexError, FedlexParseError) as exc:
            results.append(
                ActImport(
                    act=act,
                    lang=lang,
                    version_date=manifestation.version_date,
                    url=manifestation.url,
                    error=str(exc),
                )
            )
            continue
        error = ""
        if parsed.sr and parsed.sr != act.sr:
            error = f"file is SR {parsed.sr}, expected {act.sr}"
        elif parsed.lang and parsed.lang != lang:
            error = f"file is in {parsed.lang}, expected {lang}"
        elif not parsed.articles:
            # Nothing to index in this version (a regulation published as
            # its approval only): recorded like a version without Akoma
            # Ntoso, so --stale asks again only for a newer version.
            results.append(
                ActImport(
                    act=act,
                    lang=lang,
                    version_date=latest,
                    url=manifestation.url,
                    unpublished=(
                        "no article in the Akoma Ntoso file of version "
                        f"{manifestation.version_date}"
                    ),
                )
            )
            continue
        if error:
            results.append(
                ActImport(
                    act=act,
                    lang=lang,
                    version_date=manifestation.version_date,
                    url=manifestation.url,
                    error=error,
                )
            )
            continue
        linked = act
        if manifestation.eli and manifestation.eli != act.eli:
            warnings.append(
                f"Fedlex ELI {manifestation.eli} differs from the catalogue "
                f"({act.eli}): an act enacted since the catalogue was built "
                "(rebuild it); links use the Fedlex one"
            )
            linked = replace(act, eli=manifestation.eli)
        if manifestation.version_date < latest:
            warnings.append(
                f"{lang} text is the version of {manifestation.version_date}; "
                f"the version of {latest} is not published in {lang}"
            )
        if parsed.version_date and parsed.version_date != (
            manifestation.version_date
        ):
            warnings.append(
                f"file says version {parsed.version_date}, Fedlex metadata "
                f"says {manifestation.version_date}"
            )
        articles = parsed.articles
        repairs: list[str] = []
        html = files.get(lang, {}).get("html")
        if html is None or html.version_date != manifestation.version_date:
            warnings.append("no HTML of this version to check the XML text")
        else:
            ready()
            try:
                articles, repairs = repair_articles(
                    articles, client.download(html.url)
                )
            except FedlexError as exc:
                warnings.append(f"HTML check skipped: {exc}")
        documents = tuple(
            article_document(
                linked,
                lang,
                article,
                version_date=manifestation.version_date,
                valid_until=manifestation.valid_until,
                version_articles=len(articles),
                # The catalogue entry's fingerprint, whatever ELI the links
                # use: the next run finds the act settled (_held).
                entry=act_entry(act),
            )
            for article in articles
        )
        results.append(
            ActImport(
                act=act,
                lang=lang,
                version_date=manifestation.version_date,
                url=manifestation.url,
                documents=documents,
                repealed=len(parsed.repealed),
                skipped=len(parsed.skipped),
                warnings=tuple(warnings),
                valid_until=manifestation.valid_until,
                repairs=tuple(repairs),
            )
        )
    return results
