"""Statute API: one article of a federal act (Fedlex), a Geneva act
(silgeneve) or an act of a canton publishing on LexWork, with the commentaries on a federal article (onlinekommentar.ch),
the decisions that apply a federal article, and the coverage of the statute
and commentary indexes."""

from __future__ import annotations

from elasticsearch import ApiError, TransportError
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from literev.libs.commentaries import article_commentaries
from literev.libs.coverage import (
    cantonal_statute_coverage,
    commentary_coverage,
    geneva_statute_coverage,
    statute_coverage,
)
from literev.libs.research.case_law import CaseLawUnavailable
from literev.libs.research.statute_cited_by import MAX_PAGE, statute_cited_by
from literev.libs.statutes import get_statute_store, statute_payload
from lr_fedlex import LANGUAGES, StatuteIndexError

STATUTES_UNAVAILABLE = "The statute index is unavailable."
CASE_LAW_UNAVAILABLE = "The case-law search service is unavailable."
NOT_FOUND = "Statute article not found."


def _language(request: Request) -> str | None:
    """The ``lang`` parameter (French by default), ``None`` when unknown."""
    lang = (request.query_params.get("lang") or LANGUAGES[0]).lower()
    return lang if lang in LANGUAGES else None


def _bad_language() -> Response:
    return Response(
        {"detail": f"lang must be one of {', '.join(LANGUAGES)}."},
        status=status.HTTP_400_BAD_REQUEST,
    )


class StatuteArticleAPIView(APIView):
    """``GET /api/project/statutes/<act>/<article>/?lang=fr``.

    ``act`` is an abbreviation in any language (``CPP``, ``StPO``), an SR
    number, a Geneva designation: an rsGE number (``E 5 10``) or an
    abbreviation with the canton (``LPA/GE``, ``LPA-GE``), or the
    designation of an act of a canton publishing on LexWork: the canton
    and its number (``BE 161.1``) or its abbreviation with the canton
    (``GSOG/BE``, ``LOJM BE``; ``LPA/VD`` answers 404 like any act outside
    the indexes); ``article`` is the article number (``429``, ``5a``).
    When the article is not available in ``lang``, another language is
    returned (see the ``lang`` field of the response); a cantonal article
    carries its ``canton`` (a Geneva article is French).
    ``commentaries`` lists the commentaries on a federal article
    (onlinekommentar.ch, in ``lang`` when translated, with their
    attribution), empty when there is none, for a cantonal article, or when
    the commentary index is unavailable. 503 when the statute index is
    missing or failing.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, act: str, article: str) -> Response:
        lang = _language(request)
        if lang is None:
            return _bad_language()
        try:
            statute = get_statute_store().get(act, article, lang=lang)
        except (ApiError, TransportError, StatuteIndexError):
            return Response(
                {"detail": STATUTES_UNAVAILABLE},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if statute is None:
            return Response(
                {"detail": NOT_FOUND}, status=status.HTTP_404_NOT_FOUND
            )
        payload = statute_payload(statute)
        payload["commentaries"] = (
            []
            if statute.canton
            else article_commentaries(statute.sr, statute.article, lang)
        )
        return Response(payload, status=status.HTTP_200_OK)


class StatuteCitedByAPIView(APIView):
    """``GET /api/project/statutes/<act>/<article>/cited-by/?lang=fr&page=1``.

    « Décisions qui appliquent cet article »: the case-law decisions citing
    the article, most recent first, 20 per page, with the citing passages
    and the outcome of each decision (see the "Statute cited-by object" of
    docs/legal-research.md); ``count=1`` only counts them. ``act`` and
    ``article`` are as for the article endpoint. 400 for an unknown
    ``lang`` or a page outside 1..50, 404 when the article is not in the
    statute index or is a Geneva article (not searched for yet), 503 when
    the statute index or the case-law search is unavailable.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, act: str, article: str) -> Response:
        lang = _language(request)
        if lang is None:
            return _bad_language()
        raw_page = request.query_params.get("page") or "1"
        try:
            page = int(raw_page)
        except ValueError:
            page = 0
        if not 1 <= page <= MAX_PAGE:
            return Response(
                {"detail": f"page must be an integer from 1 to {MAX_PAGE}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        count_only = request.query_params.get("count") in ("1", "true")
        try:
            result = statute_cited_by(
                act, article, lang=lang, page=page, count_only=count_only
            )
        except (ApiError, TransportError, StatuteIndexError):
            return Response(
                {"detail": STATUTES_UNAVAILABLE},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except CaseLawUnavailable:
            return Response(
                {"detail": CASE_LAW_UNAVAILABLE},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if result is None:
            return Response(
                {"detail": NOT_FOUND}, status=status.HTTP_404_NOT_FOUND
            )
        return Response(result, status=status.HTTP_200_OK)


class StatuteCoverageAPIView(APIView):
    """``GET /api/project/statutes/coverage/``: the size of the statute and
    commentary indexes.

    ``{"statutes": {acts, articles, built_on, latest_version_date,
    catalogue_in_force_on}, "geneva_statutes": {acts, articles, built_on,
    latest_version_date}, "cantonal_statutes": [{canton, acts, articles,
    built_on, latest_version_date}], "commentaries": {commentaries, mapped, acts,
    paragraphs, latest_date, built_on}}`` for the coverage page, each
    ``null`` when its index is missing or unavailable. Cached for a day.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response(
            {
                "statutes": statute_coverage(),
                "geneva_statutes": geneva_statute_coverage(),
                "cantonal_statutes": cantonal_statute_coverage(),
                "commentaries": commentary_coverage(),
            },
            status=status.HTTP_200_OK,
        )
