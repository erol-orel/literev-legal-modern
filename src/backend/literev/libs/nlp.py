"""LLM description of project clusters: a short label and a summary.

Each cluster gets one description call (plus the search-query call that picks
the passages it reads). The label and summary are written in the language of
the cluster's decisions and the prompts name the courts the project searched;
the framework-free prompts and the reply parser live in
``lr_clustering.description``.
"""

from __future__ import annotations

import json
import logging

from typing import Any, Sequence, cast

import joblib
import numpy as np
import openai
import requests
import tiktoken

from django.conf import settings
from rago.augmented import AugmentedBase, OpenAIAug
from rago.augmented.db import FaissDB
from rago.extensions.cache import CacheFile
from rago.retrieval import StringRet

from literev.libs.openai_chat import chat_model_request
from literev.libs.openai_client import openai_client
from literev.libs.rag_classes import HactarAug
from literev.libs.rag_pdf import prepare_chunks
from literev.libs.research.llm import LLMServiceError, context_window
from literev.libs.sources import source_info
from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    Project,
)
from lr_clustering import (
    LANGUAGE_NAMES,
    ClusterDescription,
    build_description_prompt,
    build_query_prompt,
    dominant_language,
    parse_description_reply,
)
from lr_preprocessing import detect_language

EMBEDDING_MODEL = "text-embedding-3-large"

logger = logging.getLogger(__name__)

CACHE_DIR = settings.LITEREV_CACHE_DIR / "rago"

MODULE_NAME = "hactar" if settings.USE_HACTAR_LLM else "openai"

AUG_CACHE = CacheFile(target_dir=CACHE_DIR / f"aug_nlp_{MODULE_NAME}")

USE_HACTAR_LLM = settings.USE_HACTAR_LLM
HACTAR_VERIFY_SSL = settings.HACTAR_VERIFY_SSL


def get_top_documents_from_cluster(
    cluster: Cluster, n: int = 10
) -> list[Document]:
    """
    Get the n most relevant documents from a cluster based on HDBSCAN probabilities.

    Parameters
    ----------
    cluster : Cluster
        The cluster to analyze
    n : int, optional
        Number of documents to return, by default 10

    Returns
    -------
    list[Document]
        List of the n most relevant Document objects
    """
    try:
        # Load saved HDBSCAN scores and document IDs
        hdbscan_scores = joblib.load(
            settings.ARTICLE_DATA
            / f"hdbscan_scores_project_{cluster.project.id}.pkl"
        )
        list_id_docs = joblib.load(
            settings.ARTICLE_DATA / f"id_list_project_{cluster.project.id}.pkl"
        )

        # Get documents in this cluster
        cluster_elements = ClusterElement.objects.filter(cluster=cluster)
        cluster_doc_ids = [elem.document.id for elem in cluster_elements]

        # Get indices of documents in this cluster
        cluster_indices = [
            list_id_docs.index(doc_id) for doc_id in cluster_doc_ids
        ]

        # Get probabilities for documents in this cluster
        cluster_probs = hdbscan_scores[cluster_indices]

        # Sort by probability and get top n
        top_indices = np.argsort(cluster_probs)[-n:][::-1]
        top_doc_ids = [cluster_doc_ids[i] for i in top_indices]

        # Get Document objects
        top_documents = Document.objects.filter(id__in=top_doc_ids)

        # Sort documents by their probability
        prob_dict = dict(zip(top_doc_ids, cluster_probs[top_indices]))
        sorted_documents = sorted(
            top_documents, key=lambda x: prob_dict[x.id], reverse=True
        )

        logger.info(
            f"Found {len(sorted_documents)} relevant documents for cluster {cluster.id}"
        )
        return sorted_documents

    except FileNotFoundError as e:
        logger.error(
            f"Could not load HDBSCAN data for project {cluster.project.id}"
        )
        logger.error(e)
        return list(
            Document.objects.filter(clusterelement__cluster=cluster)[:n]
        )


# Available models from hactar.unige.ch
MODEL_SPECS = {
    # Current model to consider across LiteRev
    "mistral-small3.1:24b": {
        "context_size": 128000,
        "encoding": "cl100k_base",
    },
    "qwen2.5:32b": {
        "context_size": 128000,
        "encoding": "cl100k_base",
    },
    "gemma3:27b": {
        "context_size": 128000,
        "encoding": "cl100k_base",
    },
    "yi:34b": {
        "context_size": 128000,
        "encoding": "cl100k_base",
    },
    "phi3:14b": {
        "context_size": 128000,
        "encoding": "cl100k_base",
    },
}

# Prompt budget of the description on the OpenAI route (CHAT_MODEL).
GPT_MODEL_MAX_TOKENS = 128000
LLM_MODEL = "mistral-small3.1:24b"
# Output budget of the search-query call.
MAX_TOKENS_RESPONSE = 250
# Output budget of the description call: a 4-6 sentence summary plus the
# label, as JSON (German and Italian need more tokens per word than English).
DESCRIPTION_MAX_TOKENS = 700
# Characters of a decision read to guess its language when the source feed
# gave none (the Geneva chambers).
LANGUAGE_SAMPLE_CHARS = 2000

# Get model specs with fallback values
current_model = MODEL_SPECS.get(
    LLM_MODEL, {"context_size": 128000, "encoding": "cl100k_base"}
)
LLM_MODEL_MAX_TOKENS = (
    cast(int, current_model["context_size"])
    if USE_HACTAR_LLM
    else GPT_MODEL_MAX_TOKENS
)
TOKEN_LIMIT = LLM_MODEL_MAX_TOKENS - DESCRIPTION_MAX_TOKENS - 400
# Largest Ollama ``num_ctx`` a Hactar request may ask for: LLM_MODEL's window.
HACTAR_MAX_CONTEXT = cast(int, current_model["context_size"])
RELEVANT_K = 10  # Number of relevant documents to consider when asking RAG
# Characters of a decision whose chunks are searched for its passage (about
# 30,000 tokens): the embedding API takes at most 300,000 tokens a request,
# and a decision of a competition authority can be ten times longer.
PASSAGE_SOURCE_CHARS = 120_000

_LEVEL_NAMES = {
    "federal": "Swiss federal court",
    "international": "international court",
    "administrative": "administrative authority, not a court",
    "arbitration": "private arbitral tribunal, not a state court",
}


def call_model(
    prompt: str,
    api_key: str,
    max_tokens: int = MAX_TOKENS_RESPONSE,
    json_reply: bool = False,
    timeout_s: float | None = None,
) -> str:
    """
    Call the Hactar LLM through its Ollama chat endpoint.

    The request goes to ``{HACTAR_BASE_URL}/ollama/api/chat``, like the
    research assistant and the RAG generator: Open WebUI's
    ``/api/chat/completions`` drops a top-level ``temperature`` and
    ``max_tokens`` for Ollama models, while ``options`` reach the model.
    ``num_ctx`` is sized from the prompt, since Ollama's default window
    (2k to 4k tokens) would silently cut its start.

    Parameters
    ----------
    prompt : str
        Input text prompt for the LLM.
    api_key : str
        The Hactar API key (Bearer token).
    max_tokens : int, optional
        Cap on the reply length, in tokens (``num_predict``).
    json_reply : bool, optional
        Ask Ollama for a JSON reply (``format: "json"``); the prompt must
        describe the object.
    timeout_s : float or None, optional
        Seconds to wait for the reply; ``None``: ``RESEARCH_LLM_TIMEOUT_S``.

    Returns
    -------
    str
        Response generated by the LLM, or ``""`` when the call fails.
    """
    try:
        num_ctx = context_window("", prompt, max_tokens, HACTAR_MAX_CONTEXT)
    except LLMServiceError:
        return ""  # logged by context_window

    url = f"{str(settings.HACTAR_BASE_URL).rstrip('/')}/ollama/api/chat"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    data: dict[str, Any] = {
        "model": LLM_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {
            "temperature": 0.0,
            "num_predict": max_tokens,
            "num_ctx": num_ctx,
        },
    }
    if json_reply:
        data["format"] = "json"

    try:
        response = requests.post(
            url,
            headers=headers,
            json=data,
            verify=HACTAR_VERIFY_SSL,
            timeout=timeout_s or settings.RESEARCH_LLM_TIMEOUT_S,
        )
        response.raise_for_status()
        result = response.json()
    except requests.exceptions.RequestException as e:
        logger.error("API request failed (%s).", type(e).__name__)
        return ""
    except json.JSONDecodeError as e:
        logger.error("Failed to decode API response (%s).", type(e).__name__)
        return ""

    message = result.get("message") if isinstance(result, dict) else None
    if not isinstance(message, dict):
        logger.error(
            "Unexpected API response format (keys %s).",
            sorted(map(str, result)) if isinstance(result, dict) else "-",
        )
        return ""
    return str(message.get("content") or "")


def call_chatgpt(
    prompt: str,
    max_tokens: int = MAX_TOKENS_RESPONSE,
    json_reply: bool = False,
    timeout_s: float | None = None,
) -> str:
    """
    Call ``CHAT_MODEL`` via the OpenAI Python package.

    The shared ``openai_client`` is configured from ``OPENAI_API_KEY``; the
    request's model-dependent options come from
    :func:`literev.libs.openai_chat.chat_model_request`.

    Parameters
    ----------
    prompt : str
        Input text prompt for ChatGPT.
    max_tokens : int, optional
        Cap on the visible reply, in tokens (a reasoning model gets its
        reasoning headroom on top).
    json_reply : bool, optional
        Ask for a JSON object (OpenAI JSON mode); the prompt must mention
        JSON.
    timeout_s : float or None, optional
        Seconds to wait for the reply, with no retry (a web request's call);
        ``None``: the client's defaults.

    Returns
    -------
    str
        Response generated by ChatGPT, or ``""`` when the call fails.

    References
    ----------
    More on ChatGPT: https://platform.openai.com/docs/guides/chat/introduction
    """

    request: dict[str, Any] = {
        "messages": [{"role": "user", "content": prompt}],
        **chat_model_request(max_tokens=max_tokens, temperature=0),
    }
    if json_reply:
        request["response_format"] = {"type": "json_object"}

    try:
        logger.info("Sending request to OpenAI ChatGPT API")
        client = (
            openai_client.with_options(timeout=timeout_s, max_retries=0)
            if timeout_s
            else openai_client
        )
        response = client.chat.completions.create(**request)
    except openai.RateLimitError as e:
        if settings.DEBUG:
            logger.debug("RateLimitError in dev mode (%s).", type(e).__name__)
            return "RateLimit Error devmode dummy text"
        else:
            # if not in dev mode, log error and return empty string
            logger.error("OpenAI API RateLimitError (%s).", type(e).__name__)
            return ""
    except openai.OpenAIError as e:
        # all other OpenAI api errors will fall here and return an empty string
        logger.error("OpenAI API error (%s).", type(e).__name__)
        return ""

    return cast(str, response.choices[0].message.content or "")


def call_llm(
    prompt: str,
    max_tokens: int = MAX_TOKENS_RESPONSE,
    json_reply: bool = False,
    timeout_s: float | None = None,
) -> str:
    """Send ``prompt`` to the configured backend (Hactar or OpenAI).

    Parameters
    ----------
    prompt : str
        The prompt.
    max_tokens : int, optional
        Cap on the reply length, in tokens.
    json_reply : bool, optional
        Ask for a JSON reply (OpenAI JSON mode, Ollama ``format: "json"``).
    timeout_s : float or None, optional
        Seconds to wait for the reply, for a call made in a web request
        (see ``WEB_REQUEST_LLM_BUDGET_S``); ``None``: the backend's default.

    Returns
    -------
    str
        The reply, or ``""`` when the call fails.
    """
    if settings.USE_HACTAR_LLM:
        return call_model(
            prompt,
            settings.HACTAR_API_KEY,
            max_tokens,
            json_reply=json_reply,
            timeout_s=timeout_s,
        )
    return call_chatgpt(
        prompt,
        max_tokens=max_tokens,
        json_reply=json_reply,
        timeout_s=timeout_s,
    )


def project_courts(project: Project) -> list[str]:
    """Name the courts a project searched, for the cluster prompts.

    Parameters
    ----------
    project : Project
        The project; ``selected_indices`` holds its source keys.

    Returns
    -------
    list[str]
        One name per source, from the source registry, with its canton or
        level (``"Chambre Penale (canton of GE)"``; a body that is not a
        court says so: ``"Lucerne — Conseil d'État (Regierungsrat)
        (administrative authority, not a court, canton of LU)"``); an
        unknown key is kept as is.
    """
    courts: list[str] = []
    for key in project.selected_indices or []:
        info = source_info(str(key))
        if info is None:
            courts.append(str(key))
        elif info.level == "cantonal":
            courts.append(f"{info.label} (canton of {info.canton})")
        elif info.level == "administrative" and info.canton != "CH":
            courts.append(
                f"{info.label} ({_LEVEL_NAMES[info.level]}, "
                f"canton of {info.canton})"
            )
        else:
            courts.append(f"{info.label} ({_LEVEL_NAMES[info.level]})")
    return courts


def documents_language(documents: Sequence[Document]) -> str:
    """Return the dominant language of ``documents``.

    Parameters
    ----------
    documents : Sequence[Document]
        The cluster's most representative decisions, most representative
        first.

    Returns
    -------
    str
        ``fr``, ``de``, ``it`` or ``en``. Each decision counts with the
        language its source feed gave (``Document.language``), else the one
        detected from the start of its text; French when nothing is known.
    """
    languages: list[str | None] = []
    for document in documents:
        code = (document.language or "").strip().lower()[:2]
        if code not in LANGUAGE_NAMES:
            sample = (document.raw_document_text or "")[:LANGUAGE_SAMPLE_CHARS]
            code = (detect_language(sample) if sample.strip() else None) or ""
        languages.append(code)
    return dominant_language(languages)


def _augmenter() -> AugmentedBase:
    """Embedding search over one decision's chunks (top 5).

    With an index of its own: rago's default is one object shared by the
    whole process, which a job in another thread fills with another
    decision's chunks between this one's indexing and its search.
    """
    if settings.USE_HACTAR_LLM:
        return cast(
            AugmentedBase,
            HactarAug(
                api_key=settings.HACTAR_API_KEY,
                top_k=5,
                model_name="mxbai-embed-large:latest",
                cache=AUG_CACHE,
                db=FaissDB(),
            ),
        )
    return cast(
        AugmentedBase,
        OpenAIAug(
            api_key=settings.OPENAI_API_KEY,
            top_k=5,
            model_name="text-embedding-ada-002",
            cache=AUG_CACHE,
            db=FaissDB(),
        ),
    )


def build_cluster_prompt(
    cluster: Cluster,
    language: str = "",
    other_themes: Sequence[str] = (),
    timeout_s: float | None = None,
) -> str:
    """
    Build the prompt that asks for a cluster's label and summary.

    An LLM call first turns the cluster's keywords into a search query, which
    picks the best passage of each of the cluster's most representative
    decisions (at most ``RELEVANT_K``). Passages are added until the prompt
    reaches ``TOKEN_LIMIT``.

    Parameters
    ----------
    cluster : Cluster
        The cluster to describe; ``topic`` holds its TF-IDF keywords.
    language : str
        The language to write in; ``""``: the decisions' own.
    other_themes : Sequence[str]
        The keywords of the project's other clusters, so the label tells
        this one apart from them.
    timeout_s : float or None
        Seconds to wait for the query call (see :func:`call_llm`).

    Returns
    -------
    str
        The prompt (see ``lr_clustering.build_description_prompt``), in the
        language of the cluster's decisions and naming the project's courts.
    """
    enc = tiktoken.get_encoding(
        cast(
            str, MODEL_SPECS.get(LLM_MODEL, {}).get("encoding", "cl100k_base")
        )
    )
    keywords = cluster.topic
    courts = project_courts(cluster.project)

    cluster_size = Document.objects.filter(
        clusterelement__cluster=cluster
    ).count()
    documents = get_top_documents_from_cluster(
        cluster, n=min(RELEVANT_K, cluster_size)
    )
    language = language or documents_language(documents)

    # A query written from the keywords picks the passages; the keywords
    # themselves serve when the call fails.
    rag_query = (
        call_llm(
            build_query_prompt(keywords, language, courts), timeout_s=timeout_s
        ).strip()
        or keywords
    )
    logger.info(
        "Cluster %s: retrieval query of %d characters.",
        cluster.id,
        len(rag_query),
    )

    augmented = _augmenter()
    excerpts: list[str] = []
    for document in documents:
        chunks = prepare_chunks(
            (document.raw_document_text or "")[:PASSAGE_SOURCE_CHARS]
        )
        if not chunks:
            continue
        try:
            document_context = augmented.search(
                rag_query, StringRet(chunks).get(rag_query)
            )
        except Exception:  # one decision must not leave the theme untitled
            logger.warning(
                "Cluster %s: no passage from document %s.",
                cluster.id,
                document.pk,
                exc_info=True,
            )
            continue
        if not document_context:
            continue
        # For now only get the chunk which got the best score
        excerpts.append(" ".join(document_context[-1].split()))

        prompt = build_description_prompt(
            keywords, excerpts, language, courts, other_themes
        )
        if len(enc.encode(prompt)) > TOKEN_LIMIT:
            logger.warning(
                "Reached token limit; stopping addition of further documents."
            )
            excerpts.pop()
            break

    full_prompt = build_description_prompt(
        keywords, excerpts, language, courts, other_themes
    )
    logger.info("Full prompt: %d tokens.", len(enc.encode(full_prompt)))
    return full_prompt


def nlp_topic_description(
    cluster: Cluster,
    language: str = "",
    other_themes: Sequence[str] = (),
    timeout_s: float | None = None,
) -> ClusterDescription:
    """
    Describe a cluster with a short label and a summary, in one LLM call.

    Parameters
    ----------
    cluster : Cluster
        A Cluster model instance.
    language : str
        The language to write in (the dossier's); ``""``: the language of
        the cluster's decisions.
    other_themes : Sequence[str]
        The keywords of the project's other clusters (see
        ``build_cluster_prompt``).
    timeout_s : float or None
        Seconds both LLM calls (the retrieval query, the description) may
        take together, for a description asked in a web request; ``None``:
        the backend's default for each.

    Returns
    -------
    ClusterDescription
        ``label`` (3-6 words, ``""`` when the model gave none) and
        ``summary`` (``""`` when the call failed), in the language of the
        cluster's decisions.

    Notes
    -----
    In development mode (``DEBUG``) without a key for the configured backend,
    a dummy summary is returned and no LLM is called.
    """
    api_key = (
        settings.HACTAR_API_KEY
        if settings.USE_HACTAR_LLM
        else settings.OPENAI_API_KEY
    )
    if settings.DEBUG and not api_key:
        return ClusterDescription(
            summary=(
                "This is a dev mode dummy summary text for topic keywords: "
                f"{cluster.topic}."
            )
        )

    call_timeout_s = timeout_s / 2 if timeout_s else None
    prompt = build_cluster_prompt(
        cluster, language, other_themes, timeout_s=call_timeout_s
    )
    reply = call_llm(
        prompt,
        max_tokens=DESCRIPTION_MAX_TOKENS,
        json_reply=True,
        timeout_s=call_timeout_s,
    )
    return parse_description_reply(reply)
