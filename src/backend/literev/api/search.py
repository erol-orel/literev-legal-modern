"""Search domain API views."""

from __future__ import annotations

import logging

from typing import cast

from django.conf import settings
from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from literev.libs.search import (
    SearchPayload,
    build_search_payload,
    build_search_preview,
    convert_natural_language_query,
    create_and_launch_search_project,
    get_source_status,
    validate_selected_indices,
)
from literev_core.boolean_query import ConceptQueryError

logger = logging.getLogger(__name__)


class SearchSourcesAPIView(APIView):
    """``GET /api/project/search/sources/``: the sources and their freshness.

    The source options of the search page with, per source, ``documents``
    (number of decisions) and ``latest_decision_date``, both ``None`` when
    unknown. Cached for an hour; never fails because Elasticsearch is down.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response(
            {"sources": get_source_status()}, status=status.HTTP_200_OK
        )


class SearchRequestSerializer(serializers.Serializer):
    """Validate search payloads submitted by the React search page."""

    project_name = serializers.CharField(max_length=256)
    selected_indices = serializers.ListField(
        child=serializers.CharField(max_length=128),
        allow_empty=False,
    )
    natural_language_query = serializers.CharField(
        max_length=4096,
        allow_blank=True,
        required=False,
        default="",
    )
    query = serializers.CharField(max_length=4096)
    range_begin_date = serializers.DateField(
        input_formats=["%Y/%m/%d", "%Y-%m-%d"]
    )
    range_end_date = serializers.DateField(
        input_formats=["%Y/%m/%d", "%Y-%m-%d"]
    )

    def validate(self, attrs: dict[str, object]) -> SearchPayload:
        try:
            payload = build_search_payload(attrs)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

        # The corpus query collects whole sources into a project every user
        # can read: only staff may start one (``is_corpus_project``).
        request = self.context.get("request")
        is_staff = bool(request and request.user.is_staff)
        if (
            payload["query"] == settings.PROCESS_ALL_CORPUS_QUERY
            and not is_staff
        ):
            raise serializers.ValidationError("This query is reserved.")
        return payload


class NaturalLanguageQuerySerializer(serializers.Serializer):
    """Validate natural-language boolean-query conversion requests.

    The selected sources decide the languages of the query's terms.
    """

    natural_language_query = serializers.CharField(
        max_length=4096,
        allow_blank=False,
        trim_whitespace=True,
    )
    selected_indices = serializers.ListField(
        child=serializers.CharField(max_length=128),
        allow_empty=False,
    )

    def validate_selected_indices(self, value: list[str]) -> list[str]:
        try:
            return validate_selected_indices(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class ConvertToBooleanQueryAPIView(APIView):
    """Convert a natural-language question into a boolean query."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        serializer = NaturalLanguageQuerySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            result = convert_natural_language_query(
                cast(str, data["natural_language_query"]),
                cast(list[str], data["selected_indices"]),
            )
        except ConceptQueryError as exc:
            logger.warning(
                "Unusable boolean-query reply (%s).", type(exc).__name__
            )
            return Response(
                {
                    "detail": "Could not generate a Boolean query. "
                    f"{exc} Try again, or write the query yourself."
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except RuntimeError as exc:
            logger.error(
                "Error generating boolean query (%s).", type(exc).__name__
            )
            return Response(
                {
                    "detail": "The language model could not be reached. "
                    "Try again, or write the Boolean query yourself."
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(
            {"query": result.query, "languages": list(result.languages)},
            status=status.HTTP_200_OK,
        )


class SearchValidationAPIView(APIView):
    """Validate search input and return the normalized payload."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        serializer = SearchRequestSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        payload = cast(SearchPayload, serializer.validated_data)

        return Response(
            {
                "project_name": payload["project_name"],
                "selected_indices": payload["selected_indices"],
                "natural_language_query": payload["natural_language_query"],
                "query": payload["query"],
                "range_begin_date": payload["range_begin_date"].isoformat(),
                "range_end_date": payload["range_end_date"].isoformat(),
            },
            status=status.HTTP_200_OK,
        )


class SearchPreviewAPIView(APIView):
    """Preview the total number of documents for a validated search."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        serializer = SearchRequestSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        payload = cast(SearchPayload, serializer.validated_data)

        preview = build_search_preview(
            payload,
            settings.CLUSTERING_MIN_DOCUMENTS,
        )
        return Response(preview, status=status.HTTP_200_OK)


class SearchProjectAPIView(APIView):
    """Create a project from a validated search payload and launch processing."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        serializer = SearchRequestSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        payload = cast(SearchPayload, serializer.validated_data)

        preview = build_search_preview(
            payload,
            settings.CLUSTERING_MIN_DOCUMENTS,
        )
        if not preview["can_continue"]:
            return Response(
                {"detail": "No documents were found for this query."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        project, process_started = create_and_launch_search_project(
            cast(User, request.user),
            payload,
            total_documents=preview["total_documents"],
        )

        if not process_started:
            return Response(
                {
                    "detail": "Project creation failed while starting the workflow."
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {
                "id": project.id,
                "name": project.name,
                "total_documents": preview["total_documents"],
                "detail": "Your project has been created and is running.",
                "urls": {
                    "running": reverse("running"),
                    "project": reverse("projectpage", args=[project.id]),
                },
            },
            status=status.HTTP_201_CREATED,
        )
