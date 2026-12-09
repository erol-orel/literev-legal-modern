"""Elasticsearch bodies to find the decisions citing a decision.

"Cité par" needs no citation graph: a decision is cited by the phrases that
name it (``143 IV 339`` for ``ATF/BGE/DTF 143 IV 339``, its docket number
``6B_478/2016``, a cantonal case number ``ARMP.2023.167``), and a
``match_phrase`` over ``document_text`` across the case-law indexes finds
the citing decisions in tens of milliseconds. The highlighted fragment
around the phrase is the citing passage.

A statute article is cited the same way (``art. 429 al. 1 let. c CPP``):
:func:`article_citing_query` finds the decisions that apply it.

Pure dict builders and a highlight parser, unit-tested without a cluster.
The application layer supplies the client, the index names, the phrases,
the treatment cues and the appeal-clause words (``lr_legal``), and runs the
bodies in one ``msearch``.
"""

from __future__ import annotations

from typing import Any, Sequence

__all__ = [
    "HIGHLIGHT_POST",
    "HIGHLIGHT_PRE",
    "MAX_CITING_WINDOW",
    "appeal_candidates_body",
    "article_citing_query",
    "cited_by_body",
    "cited_by_count_body",
    "citing_query",
    "negative_treatment_body",
    "published_version_body",
    "published_version_filter",
    "references_body",
    "split_highlight",
]

TEXT_FIELD = "document_text"
# The docket numbers a leading decision publishes, when the importer
# stored them ("6B_478/2016"); text or keyword, so matched as a phrase.
DOCKETS_FIELD = "dockets"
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


def _any_of(values: Sequence[str]) -> dict[str, Any]:
    """Intervals matching one of ``values``, each as a phrase."""
    return {
        "any_of": {
            "intervals": [
                {"match": {"query": value, "ordered": True, "max_gaps": 0}}
                for value in values
            ]
        }
    }


def _exclusions(query: dict[str, Any]) -> dict[str, Any]:
    must_not = (query.get("bool") or {}).get("must_not")
    return {"must_not": must_not} if must_not else {}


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


def cited_by_count_body(query: dict[str, Any]) -> dict[str, Any]:
    """The number of citing decisions only, for a tab's badge."""
    return {"size": 0, "track_total_hits": True, "query": query}


def negative_treatment_body(
    phrases: Sequence[str],
    cues: Sequence[str],
    *,
    query: dict[str, Any],
    source_fields: Sequence[str],
    size: int = 30,
    max_gaps: int = 60,
) -> dict[str, Any]:
    """Citing decisions with a negative cue near the citation.

    The decisions that overrule or criticise the cited one may be anywhere
    in a long list sorted by date; this finds the candidates across all
    citing decisions: one of ``phrases`` and one of ``cues`` at most
    ``max_gaps`` words apart, in either order. The window is wide (the cue
    may be in the next sentence: "… ATF 128 IV 3. Cette jurisprudence est
    critiquée par …") and the caller keeps only the hits whose text it
    classifies as negative around the citation, so ``size`` is several
    times the number of signals shown. The full text is returned: a
    highlighted fragment may start at the citation and lose the words
    before it ("die frühere Rechtsprechung (vgl. BGE …)").

    Parameters
    ----------
    phrases
        Phrases naming the cited decision.
    cues
        Words of the negative treatments, analysed like the text
        (``lr_legal.treatment_cues``).
    query
        From :func:`citing_query`; its exclusions apply.
    source_fields
        Metadata fields returned with each hit, besides the text.
    size
        Candidates returned.
    max_gaps
        Largest number of words between the citation and the cue.
    """
    near = {
        "intervals": {
            TEXT_FIELD: {
                "all_of": {
                    "ordered": False,
                    "max_gaps": max_gaps,
                    "intervals": [_any_of(phrases), _any_of(cues)],
                }
            }
        }
    }
    return {
        "size": size,
        "query": {"bool": {"filter": [near], **_exclusions(query)}},
        "sort": CITING_SORT,
        "_source": list(dict.fromkeys([*source_fields, TEXT_FIELD])),
    }


def appeal_candidates_body(
    phrases: Sequence[str],
    *,
    nouns: Sequence[str],
    prepositions: Sequence[str],
    query: dict[str, Any],
    decision_date: str,
    source_fields: Sequence[str],
    size: int = 5,
    max_gaps: int = 60,
) -> dict[str, Any]:
    """Later decisions whose appeal clause may name the cited decision.

    "recours contre l'arrêt … du 22 janvier 2024 (ARMP.2023.167/sk)",
    "Beschwerde gegen das Urteil … vom 29. September 2021 (GPR 2021 8)": an
    appeal noun, a preposition within four words, then one of ``phrases``
    within ``max_gaps`` words, in a decision taken on or after
    ``decision_date``, oldest first. The caller reads each hit's header
    and operative part (``lr_legal.appeal_ruling``), so the full text is
    returned.

    Parameters
    ----------
    phrases
        Phrases naming the cited decision.
    nouns, prepositions
        Words of the appeal clause (``lr_legal.APPEAL_NOUNS``,
        ``lr_legal.APPEAL_PREPOSITIONS``).
    query
        From :func:`citing_query`; its exclusions apply.
    decision_date
        The cited decision's date (``YYYY-MM-DD``).
    source_fields
        Metadata fields returned with each hit, besides the text.
    size
        Candidates returned.
    max_gaps
        Largest number of words between the clause and the phrase.
    """
    clause = {
        "all_of": {
            "ordered": True,
            "max_gaps": 4,
            "intervals": [_any_of(nouns), _any_of(prepositions)],
        }
    }
    named = {
        "intervals": {
            TEXT_FIELD: {
                "all_of": {
                    "ordered": True,
                    "max_gaps": max_gaps,
                    "intervals": [clause, _any_of(phrases)],
                }
            }
        }
    }
    return {
        "size": size,
        "query": {
            "bool": {
                "filter": [
                    named,
                    {"range": {"decision_date": {"gte": decision_date}}},
                ],
                **_exclusions(query),
            }
        },
        "sort": [
            {
                "decision_date": {
                    "order": "asc",
                    "missing": "_last",
                    "unmapped_type": "date",
                }
            },
            CITING_SORT[1],
        ],
        "_source": list(dict.fromkeys([*source_fields, TEXT_FIELD])),
    }


def _sequence(*rules: dict[str, Any]) -> dict[str, Any]:
    """Intervals that follow one another, no word between them."""
    return {
        "all_of": {"ordered": True, "max_gaps": 0, "intervals": list(rules)}
    }


def article_citing_query(
    articles: Sequence[str],
    acts: Sequence[str],
    *,
    paragraph_markers: Sequence[str] = (),
    paragraphs: Sequence[str] = (),
    letter_markers: Sequence[str] = (),
    letters: Sequence[str] = (),
    following: Sequence[str] = (),
    bare_paragraphs: bool = False,
    cantonal_suffixes: Sequence[str] = (),
    designations: Sequence[str] = (),
    designation_free_indices: Sequence[str] = (),
    since: str = "",
    excluded_indices: Sequence[str] = (),
) -> dict[str, Any]:
    """Decisions citing one statute article (``art. 429 al. 1 let. c CPP``).

    A citation is the article, optionally a paragraph (and a letter) or
    the following articles, then the act, each part one of its values and
    the parts adjacent: a phrase without slop, whose parts are lists, as
    ``intervals`` (``lr_fedlex.article_citation_forms`` gives the values).
    A citation followed by one of ``cantonal_suffixes`` (``art. 36
    Cst./GE``) does not count; a decision citing the article both ways
    still does.

    Parameters
    ----------
    articles
        The article as cited (``art. 429``).
    acts
        The act's abbreviations (``CPP``, ``StPO``).
    paragraph_markers, paragraphs
        ``al.`` / ``Abs.`` ... and the article's paragraphs.
    letter_markers, letters
        ``let.`` / ``lit.`` ... and the article's letters.
    following
        ``ss`` / ``ff.``: the article and the following ones.
    bare_paragraphs
        A paragraph may follow the article without a marker (``§``).
    cantonal_suffixes
        Words that make the act before them a canton's.
    designations
        When set, a decision outside ``designation_free_indices`` counts
        only when its text also contains one of these phrases (the SR
        number or a title of the act).
    designation_free_indices
        Indexes (or aliases) whose decisions need no designation.
    since
        Decisions taken before this date (``YYYY-MM-DD``) do not count.
    excluded_indices
        Indexes (or aliases) whose decisions do not count (the ECtHR's for
        a Swiss act: its English « Article 6 or Article 13 » would match
        ``art. 6 OR``).

    Returns
    -------
    dict
        An Elasticsearch ``bool`` query; ``{"match_none": {}}`` without an
        article or an act.
    """
    if not articles or not acts:
        return {"match_none": {}}
    article = _any_of(articles)
    act = _any_of(acts)
    if cantonal_suffixes:
        # An act followed by a canton is a canton's act. Each form of the
        # act is filtered on itself followed by a canton: one filter over
        # all forms excludes nothing once a form has several words
        # (« Cst. féd. »). Filtering the act's own intervals keeps the
        # query fast: filtering the whole citation would match it twice.
        canton = _any_of(cantonal_suffixes)
        for form in act["any_of"]["intervals"]:
            form["match"]["filter"] = {
                "not_contained_by": _sequence(
                    {"match": dict(form["match"])}, canton
                )
            }
    forms = [_sequence(article, act)]
    if paragraphs and paragraph_markers:
        numbered = (_any_of(paragraph_markers), _any_of(paragraphs))
        forms.append(_sequence(article, *numbered, act))
        if letters and letter_markers:
            lettered = (_any_of(letter_markers), _any_of(letters))
            forms.append(_sequence(article, *numbered, *lettered, act))
    if paragraphs and bare_paragraphs:
        forms.append(_sequence(article, _any_of(paragraphs), act))
    if following:
        forms.append(_sequence(article, _any_of(following), act))
    citation = {"any_of": {"intervals": forms}}
    filters: list[dict[str, Any]] = [{"intervals": {TEXT_FIELD: citation}}]
    if since:
        filters.append({"range": {"decision_date": {"gte": since}}})
    if designations:
        should: list[dict[str, Any]] = [
            {"match_phrase": {TEXT_FIELD: phrase}} for phrase in designations
        ]
        if designation_free_indices:
            should.insert(
                0, {"terms": {"_index": list(designation_free_indices)}}
            )
        filters.append({"bool": {"should": should, "minimum_should_match": 1}})
    query: dict[str, Any] = {"filter": filters}
    if excluded_indices:
        query["must_not"] = [{"terms": {"_index": list(excluded_indices)}}]
    return {"bool": query}


def published_version_filter(
    docket: str, indices: Sequence[str], decision_date: str
) -> dict[str, Any]:
    """The leading decisions (ATF) of ``indices`` publishing ``docket``.

    A leading decision is a Federal Court judgment, published: its head
    carries the judgment's docket number, so it matches the docket phrase
    without citing the judgment. It is recognised by its ``dockets`` field
    when the importer stored one, otherwise by its date (the judgment's)
    and the docket in its text.
    """
    return {
        "bool": {
            "filter": [{"terms": {"_index": list(indices)}}],
            "should": [
                {"match_phrase": {DOCKETS_FIELD: docket}},
                {
                    "bool": {
                        "filter": [
                            {"term": {"decision_date": decision_date}},
                            {"match_phrase": {TEXT_FIELD: docket}},
                        ],
                        "must_not": [{"exists": {"field": DOCKETS_FIELD}}],
                    }
                },
            ],
            "minimum_should_match": 1,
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
        "query": published_version_filter(docket, indices, decision_date),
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
