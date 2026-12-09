"""Which indexed versions are expired or about to expire.

Fedlex publishes consolidated versions ahead of their applicability date and
gives the current one an end date (``valid_until``) as soon as the next one
is known. An indexed version whose ``valid_until`` has passed no longer
states the law; ``import_fedlex`` must run again. An act that left the
catalogue (repealed since the catalogue was generated) is obsolete: its
articles are pruned by a full incremental import.
"""

from __future__ import annotations

import datetime as dt

from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Mapping, Sequence

from .catalogue import FedlexAct

__all__ = [
    "MAX_PRUNED_ACTS",
    "MIN_KEPT",
    "IndexSize",
    "IndexedVersion",
    "article_count",
    "index_size",
    "indexed_versions",
    "obsolete_srs",
    "prune_refusal",
    "settled_version",
    "shrink_refusal",
    "version_status",
    "versions_by_act",
]

_PAGE = 500
#: Most acts one import run deletes because they left the catalogue.
MAX_PRUNED_ACTS = 25
#: Share of the served index's acts and articles a rebuild must keep to
#: replace it.
MIN_KEPT = 0.9


@dataclass(frozen=True, slots=True)
class IndexedVersion:
    """One act version present in the index, in one language.

    ``articles`` counts its documents and ``version_articles`` the articles
    the version has (0 when the documents do not say); ``act_entry`` is the
    fingerprint of the catalogue entry they were built from
    (:func:`lr_fedlex.act_entry`).
    """

    sr: str
    lang: str
    version_date: str
    valid_until: str
    articles: int
    version_articles: int = 0
    act_entry: str = ""

    @property
    def complete(self) -> bool:
        """Whether every article of the version is indexed."""
        return 0 < self.version_articles == self.articles

    @property
    def incomplete(self) -> bool:
        """Whether articles of the version are known to be missing."""
        return 0 < self.version_articles != self.articles


def version_status(valid_until: str, today: dt.date, days: int) -> str:
    """``expired``, ``expiring`` (within ``days``) or ``current``."""
    if not valid_until:
        return "current"
    try:
        end = dt.date.fromisoformat(valid_until)
    except ValueError:
        return "current"
    if end < today:
        return "expired"
    if end <= today + dt.timedelta(days=days):
        return "expiring"
    return "current"


def _body(response: Any) -> Mapping[str, Any]:
    body = getattr(response, "body", response)
    return body if isinstance(body, Mapping) else {}


def indexed_versions(client: Any, index: str) -> Iterator[IndexedVersion]:
    """Every (act, language, version) of the index with its article count."""
    after: dict[str, Any] | None = None
    while True:
        composite: dict[str, Any] = {
            "size": _PAGE,
            "sources": [
                {"sr": {"terms": {"field": "sr"}}},
                {"lang": {"terms": {"field": "lang"}}},
                {"version_date": {"terms": {"field": "version_date"}}},
                {
                    "valid_until": {
                        "terms": {
                            "field": "valid_until",
                            "missing_bucket": True,
                        }
                    }
                },
                {
                    "version_articles": {
                        "terms": {
                            "field": "version_articles",
                            "missing_bucket": True,
                        }
                    }
                },
                {
                    "act_entry": {
                        "terms": {
                            "field": "act_entry",
                            "missing_bucket": True,
                        }
                    }
                },
            ],
        }
        if after:
            composite["after"] = after
        response = client.search(
            index=index, size=0, aggs={"versions": {"composite": composite}}
        )
        aggregation = (
            _body(response).get("aggregations", {}).get("versions", {})
        )
        buckets = aggregation.get("buckets", [])
        for bucket in buckets:
            key = bucket.get("key", {})
            yield IndexedVersion(
                sr=str(key.get("sr") or ""),
                lang=str(key.get("lang") or ""),
                version_date=str(key.get("version_date") or ""),
                valid_until=str(key.get("valid_until") or ""),
                articles=int(bucket.get("doc_count", 0)),
                version_articles=int(key.get("version_articles") or 0),
                act_entry=str(key.get("act_entry") or ""),
            )
        after = aggregation.get("after_key")
        if not buckets or not after or len(buckets) < _PAGE:
            return


def versions_by_act(
    versions: Iterable[IndexedVersion],
) -> dict[tuple[str, str], list[IndexedVersion]]:
    """Indexed versions grouped by ``(sr, lang)``, newest first."""
    grouped: dict[tuple[str, str], list[IndexedVersion]] = {}
    for version in versions:
        grouped.setdefault((version.sr, version.lang), []).append(version)
    for found in grouped.values():
        found.sort(key=lambda version: version.version_date, reverse=True)
    return grouped


def settled_version(
    found: Sequence[IndexedVersion], entry: str = ""
) -> IndexedVersion | None:
    """The indexed version of one act and language when it is whole.

    ``None`` when the act is missing, when its documents mix versions (an
    update stopped half-way), when articles are missing (a first import
    stopped half-way) or, given the act's current ``entry``
    (:func:`lr_fedlex.act_entry`), when the documents were built from
    another catalogue entry: the act must be imported again.
    """
    if len(found) != 1 or not found[0].complete:
        return None
    if entry and found[0].act_entry != entry:
        return None
    return found[0]


def obsolete_srs(
    indexed: Iterable[str], acts: Iterable[FedlexAct]
) -> list[str]:
    """Indexed SR numbers that are no longer acts of the catalogue."""
    known = {act.sr for act in acts}
    return sorted({sr for sr in indexed if sr and sr not in known})


def prune_refusal(
    obsolete: Sequence[str], indexed: int, *, max_acts: int = MAX_PRUNED_ACTS
) -> str:
    """Why the articles of ``obsolete`` acts must not be deleted, or ``""``.

    ``indexed`` is the number of acts in the index. Repeals come a few at a
    time between two catalogue builds; more than ``max_acts`` acts leaving
    at once is what an outdated, partial or missing catalogue looks like.
    """
    if len(obsolete) > max_acts:
        return (
            f"{len(obsolete)} of {indexed} indexed acts are not in the "
            f"catalogue, more than {max_acts}; is the catalogue file up to "
            "date (`manage.py fedlex_status` names it)? If they really "
            "left it, run again with --max-pruned "
            f"{len(obsolete)}"
        )
    return ""


@dataclass(frozen=True, slots=True)
class IndexSize:
    """Acts (SR numbers) and article documents of a statute index."""

    acts: int
    articles: int


def index_size(client: Any, index: str) -> IndexSize:
    """The :class:`IndexSize` of ``index`` (an index or an alias)."""
    srs: set[str] = set()
    articles = 0
    for version in indexed_versions(client, index):
        srs.add(version.sr)
        articles += version.articles
    return IndexSize(acts=len(srs), articles=articles)


def article_count(versions: Iterable[IndexedVersion]) -> IndexSize:
    """Acts and articles of indexed versions, each article counted once.

    :func:`index_size` counts documents, one per language and version; a
    reader counts articles: those of each act's fullest version and
    language (the coverage page).
    """
    fullest: dict[str, int] = {}
    for version in versions:
        fullest[version.sr] = max(fullest.get(version.sr, 0), version.articles)
    return IndexSize(acts=len(fullest), articles=sum(fullest.values()))


def shrink_refusal(
    rebuilt: IndexSize, served: IndexSize, *, min_share: float = MIN_KEPT
) -> str:
    """Why a rebuilt index must not replace the served one, or ``""``.

    A rebuild that holds fewer than ``min_share`` of the served index's acts
    or articles lost acts on the way (a missing catalogue file is the
    curated acts only), whatever its failure count says.
    """
    problems = [
        f"{new} {what} instead of {old}"
        for what, new, old in (
            ("acts", rebuilt.acts, served.acts),
            ("articles", rebuilt.articles, served.articles),
        )
        if new < old * min_share
    ]
    if not problems:
        return ""
    return (
        "the rebuilt index holds "
        + " and ".join(problems)
        + f" in the served one (less than {min_share:.0%})"
    )
