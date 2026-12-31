import logging

from collections.abc import Iterable, Mapping
from typing import Any

import joblib
import numpy as np

from asgiref.sync import sync_to_async
from django.conf import settings
from langchain_core.outputs import Generation, LLMResult
from langchain_core.prompt_values import StringPromptValue
from openai import OpenAI as OpenAIClient
from ragas.dataset_schema import SingleTurnSample
from ragas.metrics import Faithfulness

from literev.libs.data_files import get_es_scores
from literev.libs.openai_chat import chat_request_options
from literev.models import (
    ClusterElement,
    Document,
    Project,
    TableChoice,
)
from lr_refinement import (
    build_topic_scores as build_topic_scores_contract,
)
from lr_refinement import (
    extract_keywords as extract_keywords_contract,
)
from lr_refinement import (
    sort_items_by_score,
)

logging.basicConfig(level=logging.INFO)
# Output cap of one reply of the faithfulness judge.
FAITHFULNESS_MAX_TOKENS = 1024


class FaithfulnessLLM:
    """
    Minimal LLM wrapper for Ragas faithfulness scoring.

    Sends each prompt to an OpenAI-compatible chat endpoint (OpenAI, or
    Hactar's ``/api``) with the request options its model accepts; built by
    :func:`faithfulness_llm`.
    """

    def __init__(
        self, client: Any, model: str, request_options: Mapping[str, Any]
    ):
        self.client = client
        self.model = model
        self.request_options = dict(request_options)

    async def _call(self, prompt: str) -> str:
        # Not « thread sensitive »: asgiref would run the calls of every
        # thread one after the other, in one thread of the whole process.
        resp = await sync_to_async(
            self.client.chat.completions.create, thread_sensitive=False
        )(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            **self.request_options,
        )
        return resp.choices[0].message.content or ""

    async def generate(self, prompts, **_kwargs) -> LLMResult:
        if isinstance(prompts, StringPromptValue):
            text = prompts.text
        elif isinstance(prompts, list):
            text = prompts[0]
        else:
            text = str(prompts)

        content = await self._call(text)
        return LLMResult(
            generations=[[Generation(text=content)]],
            llm_output={},
        )


def faithfulness_llm(
    *, hactar: bool, hactar_model: str | None = None
) -> FaithfulnessLLM:
    """The judge model of faithfulness scoring.

    Parameters
    ----------
    hactar
        ``True`` for Hactar's OpenAI-compatible endpoint
        (``{HACTAR_BASE_URL}/api``, with ``max_tokens`` and ``temperature``
        0, which its models take); ``False`` for ``CHAT_MODEL`` on the OpenAI API
        (the SDK's base URL, which ``OPENAI_BASE_URL`` overrides), with the
        options from :func:`literev.libs.openai_chat.chat_request_options`.
    hactar_model
        The Hactar model; ``RESEARCH_HACTAR_MODEL`` by default.

    Returns
    -------
    FaithfulnessLLM
        The judge, for a Ragas metric.
    """
    if hactar:
        return FaithfulnessLLM(
            OpenAIClient(
                api_key=settings.HACTAR_API_KEY,
                base_url=f"{settings.HACTAR_BASE_URL}/api",
            ),
            hactar_model or str(settings.RESEARCH_HACTAR_MODEL),
            {"max_tokens": FAITHFULNESS_MAX_TOKENS, "temperature": 0.0},
        )
    model = str(settings.CHAT_MODEL)
    return FaithfulnessLLM(
        OpenAIClient(api_key=settings.OPENAI_API_KEY),
        model,
        chat_request_options(
            model, max_tokens=FAITHFULNESS_MAX_TOKENS, temperature=0.0
        ),
    )


async def get_faithfulness_score(
    query: str,
    response: str,
    citation: list[str],
) -> float:
    """
    Faithfulness of an answer to the passages it was given (Ragas). The judge is ``CHAT_MODEL``, or the Hactar
    model when ``USE_HACTAR_LLM`` is set (:func:`faithfulness_llm`).

    Parameters
    ----------
    query : str
        question or query used in RAG.
    response : str
        a string response from rag response
    citation : list[str]
        A portion from document which is used to generate the response
        in RAG.

    Returns
    -------
    float
        The score, 0 to 1.
    """

    llm = faithfulness_llm(hactar=bool(settings.USE_HACTAR_LLM))

    sample = SingleTurnSample(
        user_input=query,
        response=response,
        retrieved_contexts=citation,
    )

    scorer = Faithfulness(llm=llm)

    score = await scorer.single_turn_ascore(sample)

    if not np.isfinite(score):
        logging.warning(
            "Scoring returned NaN (%d-character answer, %d citation "
            "contexts); defaulting to 0.0.",
            len(response or ""),
            len(citation or []),
        )
        return 0.0

    return score


def extract_keywords(expression: str) -> list[str]:
    """Return plain query terms while ignoring boolean operators."""
    return extract_keywords_contract(expression)


def sort_documents_by_es_score(
    project: Project, documents: Iterable[Document]
) -> list[Document]:
    """Sort documents using persisted Elasticsearch scores when available."""
    document_list = list(documents)
    scores = get_es_scores(project)

    if scores:
        return sort_items_by_score(
            document_list, scores, lambda document: document.id
        )

    logging.warning(f"There is no es scores for project : {project.id}")
    return document_list


def sort_by_es_score(
    project: Project, tablechoice: Iterable[TableChoice]
) -> list[TableChoice]:
    """Sort table-choice rows using persisted Elasticsearch scores."""
    tablechoice_list = list(tablechoice)
    scores = get_es_scores(project)

    if scores:
        return sort_items_by_score(
            tablechoice_list,
            scores,
            lambda row: row.document_id,
        )

    logging.warning(f"There is no es scores for project : {project.id}")
    return tablechoice_list


def get_topic_and_hdbscan_score(
    hdbscan_scores: list[float],
    project: Project,
    tablechoice: Iterable[TableChoice],
) -> dict[int, dict[str, str | float]]:
    """Return topic labels and HDBSCAN scores for the selected documents."""
    list_id_docs = joblib.load(
        settings.ARTICLE_DATA / f"id_list_project_{project.id}.pkl"
    )

    selected_document_ids = [tc.document_id for tc in tablechoice]
    cluster_elements = ClusterElement.objects.filter(
        cluster__project=project, document_id__in=selected_document_ids
    ).select_related("cluster")
    cluster_topics_by_document_id = {
        cluster_element.document_id: (
            cluster_element.cluster.order,
            cluster_element.cluster.topic,
        )
        for cluster_element in cluster_elements
    }
    return build_topic_scores_contract(
        list_id_docs,
        hdbscan_scores,
        cluster_topics_by_document_id,
    )
