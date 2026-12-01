"""Download, parse and turn an act into ``fedlex_articles`` documents."""

from __future__ import annotations

import datetime as dt

from dataclasses import dataclass, replace
from typing import Any, Sequence

from .catalogue import CATALOGUE, FedlexAct, find_act
from .client import FedlexClient, FedlexError
from .index import article_doc_id, article_document
from .parser import FedlexParseError, parse_act

__all__ = ["ActImport", "import_act", "resolve_acts"]


@dataclass(frozen=True, slots=True)
class ActImport:
    """Outcome of importing one act in one language.

    ``documents`` are ready for :func:`lr_fedlex.iter_bulk_actions`.
    ``repealed`` counts the repealed articles and ``skipped`` the other
    provisions left out (separately numbered transitional blocks, articles
    nested in another one by a Fedlex defect); see
    :class:`lr_fedlex.ParsedAct`. ``error`` is set when nothing could be
    imported.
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

    @property
    def ok(self) -> bool:
        """Whether the act was imported."""
        return not self.error

    @property
    def doc_ids(self) -> list[str]:
        """Document ids of :attr:`documents`."""
        return [
            article_doc_id(doc["sr"], doc["lang"], doc["article"])
            for doc in self.documents
        ]


def resolve_acts(names: Sequence[str] | None) -> list[FedlexAct]:
    """Catalogue acts for abbreviations or SR numbers (all when empty).

    Raises
    ------
    ValueError
        When a name is not in the catalogue.
    """
    cleaned = [name.strip() for name in names or () if name and name.strip()]
    if not cleaned:
        return list(CATALOGUE)
    acts: list[FedlexAct] = []
    unknown: list[str] = []
    for name in cleaned:
        act = find_act(name)
        if act is None:
            unknown.append(name)
        elif act not in acts:
            acts.append(act)
    if unknown:
        raise ValueError(
            "not in the Fedlex catalogue: " + ", ".join(sorted(unknown))
        )
    return acts


def import_act(
    client: FedlexClient,
    act: FedlexAct,
    languages: Sequence[str],
    *,
    on: dt.date | None = None,
) -> list[ActImport]:
    """Import ``act`` in each of ``languages`` from its current version.

    One SPARQL query finds the current version in every language, then each
    language's Akoma Ntoso file is downloaded and parsed. Failures are
    reported per language in :attr:`ActImport.error`, never raised.
    """
    try:
        versions = client.current_versions(act.sr, on=on)
    except FedlexError as exc:
        return [
            ActImport(act=act, lang=lang, error=str(exc)) for lang in languages
        ]
    latest = max((v.version_date for v in versions.values()), default="")
    results = []
    for lang in languages:
        manifestation = versions.get(lang)
        if manifestation is None:
            results.append(
                ActImport(
                    act=act,
                    lang=lang,
                    error=f"no Akoma Ntoso version in {lang} on Fedlex",
                )
            )
            continue
        warnings: list[str] = []
        try:
            parsed = parse_act(client.download(manifestation.url))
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
            error = "no article found in the file"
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
                f"({act.eli}); links use the Fedlex one"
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
        documents = tuple(
            article_document(
                linked,
                lang,
                article,
                version_date=manifestation.version_date,
            )
            for article in parsed.articles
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
            )
        )
    return results
