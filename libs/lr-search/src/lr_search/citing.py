"""Elasticsearch bodies to find the decisions citing a decision.

"Cité par" needs no citation graph: a decision is cited by the phrases that
name it (``143 IV 339`` for ``ATF/BGE/DTF 143 IV 339``, its docket number
``6B_478/2016``, a cantonal case number ``ARMP.2023.167``), and a
``match_phrase`` over ``document_text`` across the case-law indexes finds
the citing decisions in tens of milliseconds. The highlighted fragment
around the phrase is the citing passage.

Pure dict builders and a highlight parser, unit-tested without a cluster.
The application layer supplies the client, the index names, the phrases and
the treatment cues (``lr_legal``), and runs the bodies in one ``msearch``.
"""

from __future__ import annotations

from typing import Any, Sequence

__all__ = [
    "HIGHLIGHT_POST",
    "HIGHLIGHT_PRE",
    "MAX_CITING_WINDOW",
    "cited_by_body",
    "citing_query",
    "negative_treatment_body",
    "published_version_body",
    "published_version_filter",
    "references_body",
    "split_highlight",
]

TEXT_FIELD = "document_text"
# Private-use characters mark the highlighted phrase; they never occur in a
# decision and are removed by :func:`split_highlight`.
HIGHLIGHT_PRE = "\ue000"
HIGHLIGHT_POST = "\ue001"
# Highlighting stops after this many characters of a decision instead of
# erroring on very long texts (index.highlight.max_analyzed_offset).
MAX_HIGHLIGHT_OFFSET = 500_000
# Deepest result reachable by paging (from + size), well under
# index.max_result_window.
MAX_CITING_WINDOW = 1000
# Most recent first; decisions without a date last, then a stable order.
CITING_SORT: list[dict[str, Any]] = [
    {
        "decision_date": {
            "order": "desc",
            "missing": "_last",
            "unmapped_type": "date",
        }
    },
    {"record_key.keyword": {"order": "asc", "unmapped_type": "keyword"}},
]
REFERENCE_FIELDS: tuple[str, ...] = (
    "citation.keyword",
    "decision_type.keyword",
)


def citing_query(
    phrases: Sequence[str],
    *,
    exclude_ids: Sequence[str] = (),
    own_references: Sequence[str] = (),
    published_version: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The query matching decisions whose text contains one of ``phrases``.

    Parameters
    ----------
    phrases
        Phrases naming the cited decision.
    exclude_ids
        Document ids to leave out (the cited decision itself).
    own_references
        The cited decision's own citation and case numbers: a document
        whose ``citation`` or ``decision_type`` is one of them is the same
        decision (its other twin, e.g. the Federal Court judgment of a
        published ATF), not a citing one.
    published_version
        A filter matching the published version of the decision (see
        :func:`published_version_body`), also left out.

    Returns
    -------
    dict
        An Elasticsearch ``bool`` query.
    """
    must_not: list[dict[str, Any]] = []
    if exclude_ids:
        must_not.append({"ids": {"values": list(exclude_ids)}})
    if own_references:
        must_not.extend(
            {"terms": {field: list(own_references)}}
            for field in REFERENCE_FIELDS
        )
    if published_version is not None:
        must_not.append(published_version)
    query: dict[str, Any] = {
        "should": [
            {"match_phrase": {TEXT_FIELD: phrase}} for phrase in phrases
        ],
        "minimum_should_match": 1,
    }
    if must_not:
        query["must_not"] = must_not
    return {"bool": query}


def _highlight(fragment_chars: int, fragments: int) -> dict[str, Any]:
    return {
        "pre_tags": [HIGHLIGHT_PRE],
        "post_tags": [HIGHLIGHT_POST],
        "max_analyzed_offset": MAX_HIGHLIGHT_OFFSET,
        "fields": {
            TEXT_FIELD: {
                "fragment_size": fragment_chars,
                "number_of_fragments": fragments,
                "order": "score",
            }
        },
    }


def cited_by_body(
    query: dict[str, Any],
    *,
    source_fields: Sequence[str],
    offset: int = 0,
    size: int = 20,
    fragment_chars: int = 300,
    fragments: int = 3,
) -> dict[str, Any]:
    """One page of citing decisions, most recent first, with passages.

    Parameters
    ----------
    query
        From :func:`citing_query`.
    source_fields
        Metadata fields returned with each hit.
    offset, size
        The page; ``offset + size`` is capped at :data:`MAX_CITING_WINDOW`.
    fragment_chars, fragments
        Size and number of the highlighted passages per hit; the
        highlighter cuts them at sentence boundaries.
    """
    offset = max(0, min(int(offset), MAX_CITING_WINDOW))
    size = max(0, min(int(size), MAX_CITING_WINDOW - offset))
    return {
        "from": offset,
        "size": size,
        "track_total_hits": True,
        "query": query,
        "sort": CITING_SORT,
        "_source": list(source_fields),
        "highlight": _highlight(fragment_chars, fragments),
    }


def negative_treatment_body(
    phrases: Sequence[str],
    cues: Sequence[str],
    *,
    query: dict[str, Any],
    source_fields: Sequence[str],
    size: int = 10,
    max_gaps: int = 25,
    fragment_chars: int = 300,
) -> dict[str, Any]:
    """Citing decisions with a negative cue close to the citation.

    The decisions that call the cited one into question (``revirement de
    jurisprudence``, ``Praxisänderung``, ``critiquable``…) may be anywhere in
    a long list sorted by date; this finds them across all citing
    decisions: one of ``phrases`` and one of ``cues`` at most ``max_gaps``
    words apart, in either order. The caller confirms each hit by
    classifying its passages.

    Parameters
    ----------
    phrases
        Phrases naming the cited decision.
    cues
        Phrases of the negative treatments.
    query
        From :func:`citing_query`; its exclusions apply.
    source_fields, size, fragment_chars
        As in :func:`cited_by_body`.
    max_gaps
        Largest number of words between the citation and the cue.
    """

    def any_of(values: Sequence[str]) -> dict[str, Any]:
        return {
            "any_of": {
                "intervals": [
                    {
                        "match": {
                            "query": value,
                            "ordered": True,
                            "max_gaps": 0,
                        }
                    }
                    for value in values
                ]
            }
        }

    near = {
        "intervals": {
            TEXT_FIELD: {
                "all_of": {
                    "ordered": False,
                    "max_gaps": max_gaps,
                    "intervals": [any_of(phrases), any_of(cues)],
                }
            }
        }
    }
    bool_query = dict(query.get("bool") or {})
    return {
        "size": size,
        "query": {
            "bool": {
                "filter": [near],
                **(
                    {"must_not": bool_query["must_not"]}
                    if bool_query.get("must_not")
                    else {}
                ),
            }
        },
        "sort": CITING_SORT,
        "_source": list(source_fields),
        "highlight": _highlight(fragment_chars, 3),
    }


def published_version_filter(
    indices: Sequence[str], decision_date: str
) -> dict[str, Any]:
    """Documents of ``indices`` decided on ``decision_date``.

    A leading decision (ATF) is the Federal Court judgment of the same day,
    published: its header carries the judgment's docket number, so it
    matches the docket phrase without citing the judgment.
    """
    return {
        "bool": {
            "filter": [
                {"terms": {"_index": list(indices)}},
                {"term": {"decision_date": decision_date}},
            ]
        }
    }


def published_version_body(
    docket: str,
    *,
    indices: Sequence[str],
    decision_date: str,
    source_fields: Sequence[str],
) -> dict[str, Any]:
    """The leading decision (ATF) that publishes a Federal Court judgment.

    Parameters
    ----------
    docket
        The judgment's docket number (``6B_478/2016``).
    indices
        The leading-decision indexes.
    decision_date
        The judgment's date (``YYYY-MM-DD``).
    source_fields
        Metadata fields returned with the hit.
    """
    return {
        "size": 1,
        "query": {
            "bool": {
                "must": [{"match_phrase": {TEXT_FIELD: docket}}],
                "filter": [published_version_filter(indices, decision_date)],
            }
        },
        "_source": list(source_fields),
    }


def references_body(
    references: Sequence[str], *, source_fields: Sequence[str], size: int
) -> dict[str, Any]:
    """Decisions whose citation or case number is one of ``references``.

    Resolves the decisions a text cites (``ATF 143 IV 339``,
    ``BGE 143 IV 339``, ``6B_478/2016``) to indexed documents with exact
    ``keyword`` matches.
    """
    return {
        "size": size,
        "query": {
            "bool": {
                "should": [
                    {"terms": {field: list(references)}}
                    for field in REFERENCE_FIELDS
                ],
                "minimum_should_match": 1,
            }
        },
        "_source": list(source_fields),
    }


def split_highlight(fragment: str) -> tuple[str, list[tuple[int, int]]]:
    """Remove the highlight markers from a fragment.

    Returns
    -------
    tuple[str, list[tuple[int, int]]]
        The plain passage and the ``[start, end)`` character offsets of the
        highlighted parts in it. Adjacent highlights (the words of one
        phrase) are merged.
    """
    plain: list[str] = []
    spans: list[tuple[int, int]] = []
    position = 0
    start: int | None = None
    for char in fragment:
        if char == HIGHLIGHT_PRE:
            start = position
        elif char == HIGHLIGHT_POST:
            if start is not None:
                if spans and _only_spaces(plain, spans[-1][1], start):
                    spans[-1] = (spans[-1][0], position)
                else:
                    spans.append((start, position))
            start = None
        else:
            plain.append(char)
            position += 1
    return "".join(plain), spans


def _only_spaces(chars: list[str], start: int, end: int) -> bool:
    return all(char.isspace() for char in chars[start:end])
