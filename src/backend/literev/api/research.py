"""Legal research assistant API views (docs/legal-research.md, "REST API").

Thin views: request validation and response shaping only; the logic lives in
``literev.libs.research``. A research is visible to its creator only: another
user's research answers 404, exactly like a missing one. Every successful
access is recorded in the research access log: ``record_access`` here, and
the ``pre_delete`` signal for deletions.
"""

from __future__ import annotations

from typing import Any, cast

from django.contrib.auth.models import User
from django.http import HttpResponse
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from literev.libs.research.access_log import deleting_as, record_access
from literev.libs.research.case_law import CaseLawUnavailable, fetch_decision
from literev.libs.research.report import build_research_docx, report_filename
from literev.libs.research.service import (
    MAX_LANGUAGES_PER_REQUEST,
    MAX_SOURCES_PER_REQUEST,
    QUESTION_MAX_LENGTH,
    QUESTION_MIN_LENGTH,
    ResearchBusy,
    create_research,
    delete_user_research,
    find_parent,
    get_user_research,
    normalize_languages,
    normalize_question,
    normalize_sources,
    research_options_payload,
    user_research,
)
from literev.models import LegalResearch, ResearchAccessLog

_DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
_NOT_FOUND = {"detail": "Research not found."}


class BoundedListField(serializers.ListField):
    """``ListField`` that rejects an oversized list before validating items.

    DRF checks ``max_length`` only after validating every element, so a
    huge list would cost time and produce a huge error.
    """

    def to_internal_value(self, data: Any) -> list[Any]:
        if (
            self.max_length is not None
            and isinstance(data, list)
            and len(data) > self.max_length
        ):
            self.fail("max_length", max_length=self.max_length)
        return super().to_internal_value(data)


class ResearchCreateSerializer(serializers.Serializer):
    """Validate ``POST /api/project/research/``."""

    question = serializers.CharField(
        min_length=QUESTION_MIN_LENGTH, max_length=QUESTION_MAX_LENGTH
    )
    sources = BoundedListField(
        child=serializers.CharField(max_length=128),
        max_length=MAX_SOURCES_PER_REQUEST,
        required=False,
        allow_null=True,
        allow_empty=True,
        default=list,
    )
    languages = BoundedListField(
        child=serializers.CharField(max_length=8),
        max_length=MAX_LANGUAGES_PER_REQUEST,
        required=False,
        allow_null=True,
        allow_empty=True,
        default=list,
    )
    # DRF pops declared fields off the class, so this does not shadow
    # ``Field.parent`` at runtime; the stubs cannot tell.
    parent = serializers.IntegerField(  # type: ignore[assignment]
        required=False, allow_null=True, min_value=1, default=None
    )

    def validate_question(self, value: str) -> str:
        try:
            return normalize_question(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_sources(self, value: list[str] | None) -> list[str]:
        try:
            return normalize_sources(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_languages(self, value: list[str] | None) -> list[str]:
        try:
            return normalize_languages(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_parent(self, value: int | None) -> LegalResearch | None:
        if value is None:
            return None
        try:
            return find_parent(cast(User, self.context["user"]), value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class ResearchSummarySerializer(serializers.ModelSerializer):
    """List item: the research summary of the contract."""

    class Meta:
        model = LegalResearch
        fields = ["id", "question", "title", "status", "created_at", "parent"]
        read_only_fields = fields


class ResearchSerializer(serializers.ModelSerializer):
    """The full research object of the contract."""

    options = serializers.SerializerMethodField()

    class Meta:
        model = LegalResearch
        fields = [
            "id",
            "question",
            "title",
            "status",
            "stage",
            "progress",
            "message",
            "error",
            "parent",
            "options",
            "created_at",
            "updated_at",
            "result",
        ]
        read_only_fields = fields

    def get_options(self, obj: LegalResearch) -> dict[str, Any]:
        return research_options_payload(obj)


class ResearchListCreateAPIView(APIView):
    """List the user's research (newest first) or start a new one."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        user = cast(User, request.user)
        research = user_research(user).only(
            "id", "question", "title", "status", "created_at", "parent_id"
        )
        data = ResearchSummarySerializer(research, many=True).data
        record_access(user, None, ResearchAccessLog.ACTION_LIST)
        return Response(data)

    def post(self, request: Request) -> Response:
        user = cast(User, request.user)
        serializer = ResearchCreateSerializer(
            data=request.data, context={"user": user}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            research = create_research(
                user,
                question=data["question"],
                sources=data["sources"],
                languages=data["languages"],
                parent=data["parent"],
            )
        except ResearchBusy as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS
            )
        record_access(user, research.pk, ResearchAccessLog.ACTION_CREATE)
        return Response(
            ResearchSerializer(research).data, status=status.HTTP_201_CREATED
        )


class ResearchDetailAPIView(APIView):
    """Read or delete one of the user's research."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, research_id: int) -> Response:
        user = cast(User, request.user)
        research = get_user_research(user, research_id)
        if research is None:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        record_access(user, research.pk, ResearchAccessLog.ACTION_VIEW)
        return Response(ResearchSerializer(research).data)

    def delete(self, request: Request, research_id: int) -> Response:
        user = cast(User, request.user)
        # The deletion signal logs it; name the actor explicitly, as DRF's
        # user is not the one the middleware saw for every authentication.
        with deleting_as(user):
            deleted = delete_user_research(user, research_id)
        if not deleted:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ResearchReportDocxAPIView(APIView):
    """Export a completed research memo as a Word (.docx) file."""

    permission_classes = [IsAuthenticated]

    def get(
        self, request: Request, research_id: int
    ) -> Response | HttpResponse:
        user = cast(User, request.user)
        research = get_user_research(user, research_id)
        if research is None:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        if research.status != LegalResearch.STATUS_COMPLETED or not isinstance(
            research.result, dict
        ):
            return Response(
                {"detail": "The research has no memo yet."},
                status=status.HTTP_409_CONFLICT,
            )
        content = build_research_docx(
            research.result,
            question=research.question,
            created_at=research.created_at,
        )
        response = HttpResponse(content, content_type=_DOCX_CONTENT_TYPE)
        filename = report_filename(research.title or research.question)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        record_access(user, research.pk, ResearchAccessLog.ACTION_EXPORT)
        return response


class DecisionAPIView(APIView):
    """Full text and metadata of one decision of a registered source."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, source: str, record_key: str) -> Response:
        try:
            decision = fetch_decision(source, record_key)
        except CaseLawUnavailable:
            return Response(
                {"detail": "The case-law search service is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if decision is None:
            return Response(
                {"detail": "Decision not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(decision)
