"""Federal statute API: one article of a federal act, from Fedlex."""

from __future__ import annotations

from elasticsearch import ApiError, TransportError
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from literev.libs.statutes import get_statute_store, statute_payload
from lr_fedlex import LANGUAGES, StatuteIndexError


class StatuteArticleAPIView(APIView):
    """``GET /api/project/statutes/<act>/<article>/?lang=fr``.

    ``act`` is an abbreviation in any language (``CPP``, ``StPO``) or an SR
    number and may contain a slash (``LPA/GE`` answers 404 like any act
    outside the federal catalogue); ``article`` is the article number
    (``429``, ``5a``). When the article is not available in ``lang``,
    another language is returned (see the ``lang`` field of the response).
    503 when the statute index is missing or failing.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, act: str, article: str) -> Response:
        lang = (request.query_params.get("lang") or LANGUAGES[0]).lower()
        if lang not in LANGUAGES:
            return Response(
                {"detail": f"lang must be one of {', '.join(LANGUAGES)}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            statute = get_statute_store().get(act, article, lang=lang)
        except (ApiError, TransportError, StatuteIndexError):
            return Response(
                {"detail": "The statute index is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if statute is None:
            return Response(
                {"detail": "Statute article not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(statute_payload(statute), status=status.HTTP_200_OK)
