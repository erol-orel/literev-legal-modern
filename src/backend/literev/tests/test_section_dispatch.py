"""Which run answers a project's question (``tasks._question_run``)."""

from __future__ import annotations

import pytest

from django.contrib.auth.models import User

from literev import tasks
from literev.libs.rag_answers import WholeDecisionRun
from literev.libs.section_rag import ThreePartRun
from literev.models import Project, ProjectRAG


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("sources", "hactar", "expected"),
    [
        (["chambre_penale"], False, ThreePartRun),
        (["atf", "atf"], False, ThreePartRun),
        # Several sources, or another one: one answer per decision.
        (["chambre_penale", "bundesgericht"], False, WholeDecisionRun),
        (["chambre_penale", "chambre_civile"], False, WholeDecisionRun),
        (["bundesgericht"], False, WholeDecisionRun),
        (["echr"], False, WholeDecisionRun),
        ([], False, WholeDecisionRun),
        # Only OpenAI writes in three parts: with Hactar on, no text leaves.
        (["chambre_penale"], True, WholeDecisionRun),
    ],
)
def test_the_run_follows_the_project_s_sources(
    user: User, settings, sources, hactar, expected
) -> None:
    settings.USE_HACTAR_LLM = hactar
    project = Project.objects.create(
        user=user, name="P", query="q", selected_indices=sources
    )
    project_rag = ProjectRAG.objects.create(project=project, query="Q ?")
    assert type(tasks._question_run(project_rag, [])) is expected
