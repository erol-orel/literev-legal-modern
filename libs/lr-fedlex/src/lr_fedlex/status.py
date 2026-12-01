"""Which indexed versions are expired or about to expire.

Fedlex publishes consolidated versions ahead of their applicability date and
gives the current one an end date (``valid_until``) as soon as the next one
is known. An indexed version whose ``valid_until`` has passed no longer
states the law; ``import_fedlex`` must run again.
"""

from __future__ import annotations

import datetime as dt

from dataclasses import dataclass
from typing import Any, Iterator, Mapping

__all__ = ["IndexedVersion", "indexed_versions", "version_status"]

_PAGE = 500


@dataclass(frozen=True, slots=True)
class IndexedVersion:
    """One act version present in the index, in one language."""

    sr: str
    lang: str
    version_date: str
    valid_until: str
    articles: int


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
            )
        after = aggregation.get("after_key")
        if not buckets or not after or len(buckets) < _PAGE:
            return
