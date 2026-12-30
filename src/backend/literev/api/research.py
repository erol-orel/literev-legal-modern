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

from literev.api.billing import payment_required
from literev.api.search import SearchRequestSerializer
from literev.libs.billing.credits import (
    PaymentRequired,
    charge_question,
    excluded_sources,
    require_balance,
)
from literev.libs.dossier_sharing import shared_by
from literev.libs.research.access_log import deleting_as, record_access
from literev.libs.research.analysis import (
    AnalysisUnavailable,
    analysis_state,
    ensure_themes,
    research_analysis,
    start_analysis,
)
from literev.libs.research.case_law import CaseLawUnavailable, fetch_decision
from literev.libs.research.feedback import (
    COMMENT_MAX_LENGTH,
    feedback_payload,
    get_feedback,
    normalize_not_relevant,
    save_feedback,
)
from literev.libs.research.intake import (
    IntakeLimitExceeded,
    IntakeUnavailable,
    suggest_key_questions,
)
from literev.libs.research.report import (
    MODES,
    build_research_docx,
    report_filename,
)
from literev.libs.research.report_pdf import (
    RETRY_AFTER_S,
    PdfConversionError,
    PdfConverterBusy,
    build_research_pdf,
)
from literev.libs.research.service import (
    LIST_MAX_PAGE_SIZE,
    LIST_PAGE_SIZE,
    MAX_FACTS,
    MAX_LANGUAGES_PER_REQUEST,
    MAX_SOURCES_PER_REQUEST,
    QUESTION_MAX_LENGTH,
    QUESTION_MIN_LENGTH,
    LawyerSelection,
    ResearchBusy,
    ResearchStillRunning,
    create_research,
    delete_user_research,
    find_parent,
    get_user_research,
    normalize_facts,
    normalize_languages,
    normalize_question,
    normalize_sources,
    rerun_research,
    research_facts,
    research_options_payload,
    research_page,
)
from literev.libs.sources import source_info
from literev.libs.utils import SearchUnavailable
from literev.models import LegalResearch, ResearchAccessLog, ResearchFeedback
from lr_research.quantum import memo_without_calculation_steps
from lr_research.verifying import memo_with_rate_check

_DOCX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
_NOT_FOUND = {"detail": "Research not found."}
_NO_MEMO = {"detail": "The research has no memo yet."}
_BAD_MODE = {"detail": "mode must be 'note' or 'full'."}
_NO_PDF = {"detail": "The PDF export is unavailable; try the Word export."}
_PDF_BUSY = {
    "detail": "The PDF export is busy; try again in a moment, or use the "
    "Word export."
}
# Most decisions a lawyer can flag on one memo (far above a memo's size).
MAX_FLAGGED_DECISIONS = 200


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
    # The lawyer's answers to the key questions: ``{"question", "answer"}``.
    facts = BoundedListField(
        child=serializers.DictField(),
        max_length=MAX_FACTS,
        required=False,
        allow_null=True,
        allow_empty=True,
        default=list,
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

    def validate_facts(
        self, value: list[dict[str, Any]] | None
    ) -> list[dict[str, str]]:
        try:
            return normalize_facts(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_parent(self, value: int | None) -> LegalResearch | None:
        if value is None:
            return None
        try:
            return find_parent(cast(User, self.context["user"]), value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class ResearchIntakeSerializer(serializers.Serializer):
    """Validate ``POST /api/project/research/intake/``."""

    question = serializers.CharField(
        min_length=QUESTION_MIN_LENGTH, max_length=QUESTION_MAX_LENGTH
    )

    def validate_question(self, value: str) -> str:
        try:
            return normalize_question(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


def _shared_by(
    serializer: serializers.Serializer, obj: LegalResearch
) -> str | None:
    """The owner's username on research shared with the user (``DossierShare``),
    ``None`` on the user's own."""
    user = serializer.context.get("user")
    return shared_by(user, obj.user) if user is not None else None


class ResearchSummarySerializer(serializers.ModelSerializer):
    """List item: the research summary of the contract."""

    shared_by = serializers.SerializerMethodField()

    class Meta:
        model = LegalResearch
        fields = [
            "id",
            "question",
            "title",
            "status",
            "stage",
            "progress",
            "created_at",
            "parent",
            "shared_by",
        ]
        read_only_fields = fields

    def get_shared_by(self, obj: LegalResearch) -> str | None:
        return _shared_by(self, obj)


class ResearchSerializer(serializers.ModelSerializer):
    """The full research object of the contract."""

    options = serializers.SerializerMethodField()
    facts = serializers.SerializerMethodField()
    preview = serializers.SerializerMethodField()
    result = serializers.SerializerMethodField()
    analysis = serializers.SerializerMethodField()
    shared_by = serializers.SerializerMethodField()

    class Meta:
        model = LegalResearch
        fields = [
            "id",
            "question",
            "facts",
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
            "preview",
            "result",
            "analysis",
            "shared_by",
        ]
        read_only_fields = fields

    def get_shared_by(self, obj: LegalResearch) -> str | None:
        return _shared_by(self, obj)

    def get_analysis(self, obj: LegalResearch) -> Any:
        """The corpus analysis of the research's decisions, or ``None``."""
        return analysis_state(research_analysis(obj))

    def get_options(self, obj: LegalResearch) -> dict[str, Any]:
        return research_options_payload(obj)

    def get_facts(self, obj: LegalResearch) -> list[dict[str, str]]:
        return research_facts(obj)

    def get_result(self, obj: LegalResearch) -> Any:
        """The memo, with the rates a court lowered before its award as
        other sums in memos read before the engine classified them, and a
        warning for each daily rate it writes for a decision that the
        decision did not award, in memos written before the check."""
        if not isinstance(obj.result, dict):
            return obj.result
        return memo_with_rate_check(memo_without_calculation_steps(obj.result))

    def get_preview(self, obj: LegalResearch) -> Any:
        """The partial results, only while the research runs."""
        if obj.status != LegalResearch.STATUS_RUNNING:
            return None
        return obj.preview


class ResearchFeedbackSerializer(serializers.Serializer):
    """Validate ``PUT /api/project/research/<id>/feedback/``."""

    rating = serializers.ChoiceField(
        choices=[choice for choice, _ in ResearchFeedback.RATING_CHOICES],
        allow_null=True,
        required=False,
        default=None,
    )
    comment = serializers.CharField(
        max_length=COMMENT_MAX_LENGTH,
        allow_blank=True,
        trim_whitespace=True,
        required=False,
        default="",
    )
    not_relevant = BoundedListField(
        child=serializers.CharField(max_length=16),
        max_length=MAX_FLAGGED_DECISIONS,
        required=False,
        allow_empty=True,
        default=list,
    )

    def validate_not_relevant(self, value: list[str]) -> list[str]:
        try:
            return normalize_not_relevant(self.context["research"], value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class ResearchListQuerySerializer(serializers.Serializer):
    """Query parameters of the research list (NUL characters answer 400)."""

    q = serializers.CharField(
        required=False, allow_blank=True, trim_whitespace=False
    )
    before = serializers.IntegerField(required=False, min_value=1)
    page_size = serializers.IntegerField(
        required=False, min_value=1, max_value=LIST_MAX_PAGE_SIZE
    )


class ResearchListCreateAPIView(APIView):
    """List the user's research (newest first, by pages) or start one.

    The list answers ``count`` (research the filter keeps), ``next`` (the
    ``before`` of the next page, or ``null``), ``active`` (the user's
    pending and running research, so a client polls only while something
    runs) and ``results``.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        user = cast(User, request.user)
        query = ResearchListQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        params = query.validated_data
        page = research_page(
            user,
            search=params.get("q", ""),
            before=params.get("before"),
            size=params.get("page_size", LIST_PAGE_SIZE),
        )
        record_access(user, None, ResearchAccessLog.ACTION_LIST)
        return Response(
            {
                "count": page.count,
                "next": page.next_before,
                "active": page.active,
                "results": ResearchSummarySerializer(
                    page.rows, many=True, context={"user": user}
                ).data,
            }
        )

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
                facts=data["facts"],
            )
        except PaymentRequired as exc:
            return payment_required(exc)
        except ResearchBusy as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS
            )
        record_access(user, research.pk, ResearchAccessLog.ACTION_CREATE)
        return Response(
            ResearchSerializer(research, context={"user": user}).data,
            status=status.HTTP_201_CREATED,
        )


class ResearchIntakeAPIView(APIView):
    """The key facts to ask before a research (« Préciser les faits »).

    Answers ``{"questions": [{"question", "why"}]}``: three to five, in the
    question's language. ``429`` past the user's hourly limit, ``502`` when
    the model gives none; the lawyer can always start from the question.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        user = cast(User, request.user)
        serializer = ResearchIntakeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            require_balance(user)
            questions = suggest_key_questions(
                user, serializer.validated_data["question"]
            )
        except PaymentRequired as exc:
            return payment_required(exc)
        except IntakeLimitExceeded as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS
            )
        except IntakeUnavailable as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY
            )
        return Response({"questions": questions})


class ResearchDetailAPIView(APIView):
    """Read or delete one of the user's research."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, research_id: int) -> Response:
        user = cast(User, request.user)
        research = get_user_research(user, research_id)
        if research is None:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        record_access(user, research.pk, ResearchAccessLog.ACTION_VIEW)
        ensure_themes(research)
        return Response(
            ResearchSerializer(research, context={"user": user}).data
        )

    def delete(self, request: Request, research_id: int) -> Response:
        user = cast(User, request.user)
        # The deletion signal logs it; name the actor explicitly, as DRF's
        # user is not the one the middleware saw for every authentication.
        with deleting_as(user):
            deleted = delete_user_research(user, research_id)
        if not deleted:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        return Response(status=status.HTTP_204_NO_CONTENT)


def completed_memo(research: LegalResearch) -> dict[str, Any] | None:
    """The research's memo, or ``None`` until it completed with one."""
    if research.status != LegalResearch.STATUS_COMPLETED:
        return None
    return research.result if isinstance(research.result, dict) else None


# Decisions the lawyer can choose or set aside in one update.
MAX_LAWYER_DECISIONS = 50


class LawyerDecisionField(serializers.Field):
    """A decision the lawyer chose or set aside: ``source`` (a registered
    case-law source), ``record_key`` and, optionally, ``citation``."""

    def to_internal_value(self, data: Any) -> dict[str, str]:
        if not isinstance(data, dict):
            raise serializers.ValidationError("Expected an object.")
        values = {
            key: data.get(key, "")
            for key in ("source", "record_key", "citation")
        }
        if not all(isinstance(value, str) for value in values.values()):
            raise serializers.ValidationError("Expected strings.")
        if source_info(values["source"]) is None:
            raise serializers.ValidationError("Unknown source.")
        if not 0 < len(values["record_key"]) <= 256:
            raise serializers.ValidationError("Invalid record_key.")
        if len(values["citation"]) > 256:
            raise serializers.ValidationError("Citation too long.")
        return values

    def to_representation(self, value: Any) -> Any:
        return value


class ResearchRerunSerializer(serializers.Serializer):
    """Validate ``POST /api/project/research/<id>/rerun/``: optionally, the
    decisions to read first (``read``) and to set aside (``exclude``)."""

    read = BoundedListField(
        child=LawyerDecisionField(),
        max_length=MAX_LAWYER_DECISIONS,
        required=False,
    )
    exclude = BoundedListField(
        child=LawyerDecisionField(),
        max_length=MAX_LAWYER_DECISIONS,
        required=False,
    )


class ResearchRerunAPIView(APIView):
    """Run one of the user's research again (same question and options),
    with the decisions the lawyer chose to read and set aside when given
    (« Mettre à jour avec ma sélection »)."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request, research_id: int) -> Response:
        user = cast(User, request.user)
        research = get_user_research(user, research_id)
        if research is None:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        payload = ResearchRerunSerializer(data=request.data or {})
        if not payload.is_valid():
            return Response(payload.errors, status=status.HTTP_400_BAD_REQUEST)
        data = payload.validated_data
        selection: LawyerSelection | None = (
            {"read": data.get("read", []), "exclude": data.get("exclude", [])}
            if "read" in data or "exclude" in data
            else None
        )
        try:
            created = rerun_research(user, research, selection)
        except PaymentRequired as exc:
            return payment_required(exc)
        except ResearchStillRunning as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_409_CONFLICT
            )
        except ResearchBusy as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS
            )
        record_access(user, research.pk, ResearchAccessLog.ACTION_RERUN)
        record_access(user, created.pk, ResearchAccessLog.ACTION_CREATE)
        return Response(
            ResearchSerializer(created, context={"user": user}).data,
            status=status.HTTP_201_CREATED,
        )


class AnalysisKeywordsSerializer(SearchRequestSerializer):
    """A keyword search to analyse: the search page's payload, named after
    the research instead of by the lawyer."""

    project_name = serializers.CharField(
        max_length=256, required=False, allow_blank=True, default=""
    )


class AnalysisRequestSerializer(serializers.Serializer):
    """Start an analysis: the decisions found, or ``keywords``; ``replace``
    deletes the analysis there is first."""

    keywords = AnalysisKeywordsSerializer(required=False, allow_null=True)
    replace = serializers.BooleanField(required=False, default=False)


class ResearchAnalysisAPIView(APIView):
    """The corpus analysis of one of the user's research: read its state, or
    start it (the decisions found, or a keyword query, collected into a
    project, ADR 0008)."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, research_id: int) -> Response:
        user = cast(User, request.user)
        research = get_user_research(user, research_id)
        if research is None:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        return Response(
            {"analysis": analysis_state(research_analysis(research))}
        )

    def post(self, request: Request, research_id: int) -> Response:
        user = cast(User, request.user)
        research = get_user_research(user, research_id)
        if research is None:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        serializer = AnalysisRequestSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        before = research_analysis(research)
        if (
            serializer.validated_data["replace"]
            and before is not None
            and research.user_id != user.pk
        ):
            # Replacing deletes the analysis with its questions: the owner's
            # alone, like deleting and restarting (ADR 0011).
            return Response(
                {
                    "detail": "Only the dossier's owner may replace its analysis."
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        keywords = serializer.validated_data.get("keywords")
        try:
            if keywords:
                charge_question(user)
            project = start_analysis(
                research.user,
                research,
                keywords=keywords,
                replace=serializer.validated_data["replace"],
            )
        except PaymentRequired as exc:
            return payment_required(exc)
        except AnalysisUnavailable as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_409_CONFLICT
            )
        except SearchUnavailable as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        created = before is None or before.pk != project.pk
        if created:
            record_access(user, research.pk, ResearchAccessLog.ACTION_ANALYSE)
        return Response(
            {"analysis": analysis_state(project)},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ResearchFeedbackAPIView(APIView):
    """Read or replace the user's feedback on a completed memo."""

    permission_classes = [IsAuthenticated]

    def _research(
        self, request: Request, research_id: int
    ) -> LegalResearch | Response:
        research = get_user_research(cast(User, request.user), research_id)
        if research is None:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        if completed_memo(research) is None:
            return Response(_NO_MEMO, status=status.HTTP_409_CONFLICT)
        return research

    def get(self, request: Request, research_id: int) -> Response:
        research = self._research(request, research_id)
        if isinstance(research, Response):
            return research
        user = cast(User, request.user)
        feedback = get_feedback(user, research)
        # The comment may hold client facts: reading it is a view.
        record_access(user, research.pk, ResearchAccessLog.ACTION_VIEW)
        return Response(feedback_payload(feedback))

    def put(self, request: Request, research_id: int) -> Response:
        research = self._research(request, research_id)
        if isinstance(research, Response):
            return research
        serializer = ResearchFeedbackSerializer(
            data=request.data, context={"research": research}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = cast(User, request.user)
        feedback = save_feedback(
            user,
            research,
            rating=data["rating"],
            comment=data["comment"],
            not_relevant=data["not_relevant"],
        )
        record_access(user, research.pk, ResearchAccessLog.ACTION_FEEDBACK)
        return Response(feedback_payload(feedback))


class ResearchReportDocxAPIView(APIView):
    """Export a completed research memo as a Word (.docx) file.

    ``?mode=note`` (the default) or ``?mode=full`` (the full dossier). Each
    decision links to its page in the app, at the host the request names
    (``ALLOWED_HOSTS`` checks it).
    """

    permission_classes = [IsAuthenticated]
    extension = "docx"
    content_type = _DOCX_CONTENT_TYPE

    def render(
        self,
        research: LegalResearch,
        memo: dict[str, Any],
        mode: str,
        app_url: str,
    ) -> bytes:
        return build_research_docx(
            memo,
            question=research.question,
            facts=research_facts(research),
            created_at=research.created_at,
            mode=mode,
            app_url=app_url,
        )

    def get(
        self, request: Request, research_id: int
    ) -> Response | HttpResponse:
        user = cast(User, request.user)
        research = get_user_research(user, research_id)
        if research is None:
            return Response(_NOT_FOUND, status=status.HTTP_404_NOT_FOUND)
        mode = request.query_params.get("mode", "note")
        if mode not in MODES:
            return Response(_BAD_MODE, status=status.HTTP_400_BAD_REQUEST)
        memo = completed_memo(research)
        if memo is None:
            return Response(_NO_MEMO, status=status.HTTP_409_CONFLICT)
        try:
            content = self.render(
                research, memo, mode, request.build_absolute_uri("/")
            )
        except PdfConverterBusy:
            return Response(
                _PDF_BUSY,
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
                headers={"Retry-After": str(RETRY_AFTER_S)},
            )
        except PdfConversionError:
            return Response(
                _NO_PDF, status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        response = HttpResponse(content, content_type=self.content_type)
        filename = report_filename(
            research.title or research.question,
            mode=mode,
            language=memo.get("language"),
            extension=self.extension,
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        record_access(user, research.pk, ResearchAccessLog.ACTION_EXPORT)
        return response


class ResearchReportPdfAPIView(ResearchReportDocxAPIView):
    """Export a completed research memo as PDF (its Word file, converted).

    ``503`` when the converter is missing, fails or takes too long; ``503``
    with ``Retry-After`` when every conversion slot is taken
    (``report_pdf.MAX_CONVERSIONS``).
    """

    extension = "pdf"
    content_type = "application/pdf"

    def render(
        self,
        research: LegalResearch,
        memo: dict[str, Any],
        mode: str,
        app_url: str,
    ) -> bytes:
        return build_research_pdf(
            memo,
            question=research.question,
            facts=research_facts(research),
            created_at=research.created_at,
            mode=mode,
            app_url=app_url,
        )


class DecisionAPIView(APIView):
    """Full text and metadata of one decision of a registered source."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request, source: str, record_key: str) -> Response:
        if source in excluded_sources(cast(User, request.user)):
            return Response(
                {"detail": "This source is not part of your access."},
                status=status.HTTP_403_FORBIDDEN,
            )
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
