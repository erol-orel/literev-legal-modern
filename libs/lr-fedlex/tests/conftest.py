"""Shared fixtures: statute documents from real Fedlex files, a fake ES.

``FakeElasticsearch`` is a minimal in-memory stand-in for the Elasticsearch
client used by the store. It implements ``mget`` by id and the two
``search`` shapes the store sends: the term lookup on ``act_abbrs`` +
``article`` and a naive full-text search (documents containing all query
words, scored by occurrences), which is enough to test the store's request
building and result mapping.
"""

from __future__ import annotations

import re

from pathlib import Path
from typing import Any, Callable

import pytest

from lr_fedlex import article_doc_id, article_document, find_act, parse_act
from lr_fedlex.catalogue import normalize_act_key

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_documents(name: str) -> list[dict[str, Any]]:
    """Index documents built from one fixture file."""
    parsed = parse_act((FIXTURES / name).read_bytes())
    act = find_act(parsed.sr)
    assert act is not None
    return [
        article_document(
            act, parsed.lang, article, version_date=parsed.version_date
        )
        for article in parsed.articles
    ]


@pytest.fixture(scope="session")
def statute_documents() -> list[dict[str, Any]]:
    """CPP (fr, de) and ECHR (fr) documents from the real fixtures."""
    return [
        *fixture_documents("cpp_fr_title10.xml"),
        *fixture_documents("cpp_de_title10.xml"),
        *fixture_documents("cedh_fr_art5.xml"),
    ]


@pytest.fixture
def make_es() -> Callable[..., "FakeElasticsearch"]:
    return FakeElasticsearch


class NotFoundError(Exception):
    """Mimics ``elasticsearch.NotFoundError`` (``meta.status == 404``)."""

    class _Meta:
        status = 404

    meta = _Meta()


class FakeElasticsearch:
    """Answers like Elasticsearch 8: on a missing index ``mget`` returns 200
    with a per-document ``index_not_found_exception`` and ``search`` raises
    a 404; ``failed_shards`` makes searches report failed shards."""

    def __init__(
        self,
        documents: list[dict[str, Any]] | None = None,
        *,
        missing: bool = False,
        failed_shards: int = 0,
    ) -> None:
        self.docs = {
            article_doc_id(doc["sr"], doc["lang"], doc["article"]): doc
            for doc in documents or []
        }
        self.missing = missing
        self.failed_shards = failed_shards
        self.searches: list[dict[str, Any]] = []
        self.mgets: list[list[str]] = []

    def mget(self, *, index: str, ids: list[str]) -> dict[str, Any]:
        self.mgets.append(list(ids))
        if self.missing:
            return {
                "docs": [
                    {
                        "_index": index,
                        "_id": doc_id,
                        "error": {
                            "type": "index_not_found_exception",
                            "reason": f"no such index [{index}]",
                        },
                    }
                    for doc_id in ids
                ]
            }
        return {
            "docs": [
                {"_id": doc_id, "found": True, "_source": self.docs[doc_id]}
                if doc_id in self.docs
                else {"_id": doc_id, "found": False}
                for doc_id in ids
            ]
        }

    def search(self, *, index: str, **body: Any) -> dict[str, Any]:
        if self.missing:
            raise NotFoundError(index)
        self.searches.append(body)
        query = body["query"]["bool"]
        filters = {
            field: value
            for clause in query.get("filter", [])
            for field, value in clause.get("term", {}).items()
        }
        prefixes = {
            field: value
            for clause in query.get("filter", [])
            for field, value in clause.get("prefix", {}).items()
        }
        hits = []
        for doc in self.docs.values():
            if any(
                not str(doc[field]).startswith(value)
                for field, value in prefixes.items()
            ):
                continue
            if "lang" in filters and doc["lang"] != filters["lang"]:
                continue
            if "article" in filters and doc["article"] != filters["article"]:
                continue
            if "act_abbrs" in filters:
                wanted = normalize_act_key(filters["act_abbrs"])
                keys = {normalize_act_key(a) for a in doc["act_abbrs"]}
                if wanted not in keys:
                    continue
            score = 1.0
            if query.get("must"):
                text = query["must"][0]["combined_fields"]["query"].lower()
                haystack = f"{doc['heading_full']} {doc['text']}".lower()
                words = re.findall(r"\w+", text)
                if not all(word in haystack for word in words):
                    continue
                score = float(sum(haystack.count(word) for word in words))
            hits.append({"_score": score, "_source": doc})
        hits.sort(key=lambda hit: hit["_score"], reverse=True)
        return {
            "_shards": {"total": 1, "failed": self.failed_shards},
            "hits": {"hits": hits[: body.get("size", 10)]},
        }
