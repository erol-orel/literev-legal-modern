"""Opening a decision from its reference: « ATF 143 IV 339 », « 6b 1160/2022 »,
« caph/38/2022 », as a lawyer types it in the search box."""

from __future__ import annotations

import re

from typing import Any

from elasticsearch import ApiError, TransportError

from literev.libs.research.case_law import (
    HIT_SOURCE_FIELDS,
    CaseLawUnavailable,
    describe_error,
    hit_to_case_law,
)
from literev.libs.research.decision_links import citation_references
from literev.libs.research.es_client import elasticsearch_client
from literev.libs.sources import SOURCES
from lr_legal import extract_citations
from lr_search import references_body

MAX_RESULTS = 5
MAX_REFERENCE_CHARS = 80
# A Federal Court docket typed with a space, a hyphen or in lower case.
_DOCKET_RE = re.compile(r"^(\d[a-z]{1,2})[\s_.-]+(\d{1,5})[/_-](\d{4})$", re.I)


def typed_references(query: str) -> list[str]:
    """The forms under which the reference ``query`` may be indexed.

    Empty for a text without a digit, or too long to be a reference.
    """
    text = " ".join(query.replace("\x00", " ").split()).strip(" .,;")
    if (
        not text
        or len(text) > MAX_REFERENCE_CHARS
        or not re.search(r"\d", text)
    ):
        return []
    forms = [text, text.upper()]
    docket = _DOCKET_RE.match(text)
    if docket:
        forms.append(
            f"{docket[1].upper()}_{docket[2]}/{docket[3]}",
        )
    for form in list(forms):
        for citation in extract_citations(form):
            forms += citation_references(citation)
    return list(dict.fromkeys(forms))


def lookup_decisions(
    query: str, *, client: Any | None = None
) -> list[dict[str, Any]]:
    """The indexed decisions the reference ``query`` names.

    Parameters
    ----------
    query
        What the user typed.
    client
        Elasticsearch client, the configured one by default.

    Returns
    -------
    list[dict[str, Any]]
        At most ``MAX_RESULTS`` records (``source``, ``record_key``,
        ``citation``, ``court``, ``decision_date``, ``title``); exact
        references only, so an unknown one gives an empty list.

    Raises
    ------
    CaseLawUnavailable
        When Elasticsearch does not answer.
    """
    references = typed_references(query)
    if not references:
        return []
    es = client if client is not None else elasticsearch_client()
    try:
        response = es.search(
            index=",".join(source.key for source in SOURCES),
            body=references_body(
                references, source_fields=HIT_SOURCE_FIELDS, size=MAX_RESULTS
            ),
            ignore_unavailable=True,
            allow_no_indices=True,
        )
    except (ApiError, TransportError) as exc:
        raise CaseLawUnavailable(describe_error(exc)) from exc
    found = [hit_to_case_law(hit) for hit in response["hits"]["hits"]]
    return [
        {
            "source": hit.source,
            "record_key": hit.record_key,
            "citation": hit.citation,
            "court": hit.court,
            "decision_date": hit.decision_date,
            "title": hit.title,
        }
        for hit in found
        if hit is not None
    ]
