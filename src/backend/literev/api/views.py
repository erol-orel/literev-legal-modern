"""API views."""

from __future__ import annotations

from typing import cast

from django.db import transaction
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from literev.api.serializers import (
    ProjectDocumentRAGSerializer,
    ProjectRAGSerializer,
)
from literev.libs.billing.credits import PaymentRequired, charge_question
from literev.libs.dossier_sharing import owner_ids
from literev.libs.rag_runs import (
    RagRunConflict,
    accessible_rag_answers,
    accessible_rag_runs,
    documents_belong_to,
    fail_stale_rag_runs,
    parse_document_ids,
    reusable_rag_run,
    start_rag_run,
)
from literev.libs.text_cleaning import clean_text
from literev.libs.utils import get_shared_projects_ids
from literev.models import Project, ProjectDocumentRAG, ProjectRAG, User

# The longest question a project is asked: a search's natural-language query
# (``Project.natural_language_query``) is as long.
RAG_QUERY_MAX_LENGTH = 4096


class ProjectRAGbyProjectIdAPIView(APIView):
    """Handle ProjectRAG by Project ID."""

    permission_classes = [IsAuthenticated]

    def get(
        self, request: Request, project_id: int, rag_id: int = 0
    ) -> Response:
        """Handle GET requests to fetch ProjectRAG data based on project_id or rag_id."""
        project = get_object_or_404(Project, pk=project_id)

        if (
            project.user_id not in owner_ids(cast(User, request.user))
            and project.id not in get_shared_projects_ids()
        ):
            raise PermissionDenied(
                "You do not have permission to access this project."
            )

        fail_stale_rag_runs(project)
        project_rag: ProjectRAG | None
        if rag_id:
            project_rag = get_object_or_404(
                ProjectRAG, project=project, id=rag_id
            )
        else:
            project_rag = ProjectRAG.objects.filter(project=project).last()

        if not project_rag:
            return Response({}, status=status.HTTP_404_NOT_FOUND)

        serializer = ProjectRAGSerializer(project_rag)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request: Request, project_id: int) -> Response:
        """Start a RAG run on documents of the project, or reuse one.

        Answers 400 unless the body has a question and a non-empty list of
        documents that all belong to the project; 200 with a completed run
        that asked the same question of the same documents; 409 (with the
        id of the run in progress) while another run of the project is
        running; 201 with the new run otherwise.
        """
        data = request.data if isinstance(request.data, dict) else {}
        query = data.get("query", "")
        if isinstance(query, str):
            # Text pasted from a PDF can hold characters no database stores.
            query = clean_text(query)
        document_ids = parse_document_ids(data.get("documents_ids"))

        if not isinstance(query, str) or not query.strip() or not document_ids:
            return Response(
                {
                    "error": (
                        "A question and a non-empty list of document ids "
                        "are required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(query.strip()) > RAG_QUERY_MAX_LENGTH:
            return Response(
                {
                    "error": (
                        "The question is too long (at most "
                        f"{RAG_QUERY_MAX_LENGTH} characters)."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        project = get_object_or_404(Project, pk=project_id)
        if (
            project.user_id not in owner_ids(cast(User, request.user))
            and project_id not in get_shared_projects_ids()
        ):
            raise PermissionDenied(
                "You do not have permission to access this project."
            )

        if not documents_belong_to(project, document_ids):
            return Response(
                {"error": "Some documents do not belong to this project."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reused = reusable_rag_run(project, query, document_ids)
        if reused is not None:
            return Response(
                ProjectRAGSerializer(reused).data, status=status.HTTP_200_OK
            )

        user = cast(User, request.user)
        try:
            # Undone with the run: a refused question is not counted.
            with transaction.atomic():
                charge_question(user, len(document_ids))
                project_rag = start_rag_run(project, query, document_ids, user)
        except PaymentRequired as exc:
            # The page of this API reads its errors under ``error``.
            return Response(
                {"error": str(exc)}, status=status.HTTP_402_PAYMENT_REQUIRED
            )
        except RagRunConflict as conflict:
            return Response(
                {
                    "error": (
                        "A question is already running on this project. "
                        "Wait for it to finish or delete it."
                    ),
                    "active_rag_id": conflict.run.id,
                    "status": conflict.run.status,
                },
                status=status.HTTP_409_CONFLICT,
            )

        serializer = ProjectRAGSerializer(project_rag)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class ProjectRAGViewSet(viewsets.ReadOnlyModelViewSet):
    """Read the RAG runs of the user's own and shared projects."""

    permission_classes = [IsAuthenticated]
    serializer_class = ProjectRAGSerializer

    def get_queryset(self) -> QuerySet[ProjectRAG]:
        """Return only the runs the user may read."""
        return accessible_rag_runs(cast(User, self.request.user)).order_by(
            "id"
        )


class ProjectDocumentRAGViewSet(viewsets.ReadOnlyModelViewSet):
    """Read the per-document answers of the runs the user may read."""

    permission_classes = [IsAuthenticated]
    serializer_class = ProjectDocumentRAGSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["project_rag"]

    def get_queryset(self) -> QuerySet[ProjectDocumentRAG]:
        """Return only the answers of runs the user may read."""
        return accessible_rag_answers(cast(User, self.request.user)).order_by(
            "id"
        )
