"""Decision viewer API: the decisions citing a decision (« Cité par »)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from literev.libs.research.case_law import CaseLawUnavailable
from literev.libs.research.cited_by import MAX_PAGE, cited_by


class DecisionCitedByAPIView(APIView):
    """``GET /api/project/decisions/<source>/<record_key>/cited-by/?page=1``.

    The case-law decisions citing one decision, most recent first, 20 per
    page, with the citing passages and their treatment (see the "Cited-by
    object" of docs/legal-research.md). 400 for a page outside 1..50, 404
    when the source or the decision is unknown, 503 when Elasticsearch is
    unavailable.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, source: str, record_key: str) -> Response:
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
        try:
            result = cited_by(source, record_key, page=page)
        except CaseLawUnavailable:
            return Response(
                {"detail": "The case-law search service is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if result is None:
            return Response(
                {"detail": "Decision not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(result, status=status.HTTP_200_OK)
