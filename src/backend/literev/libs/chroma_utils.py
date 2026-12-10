import logging

from datetime import datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

import requests

from chromadb import PersistentClient
from chromadb.errors import NotFoundError
from django.conf import settings
from openai import OpenAI

from literev.libs.openai_chat import chat_model_request

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "text-embedding-3-large"
OPENAI_API_KEY = settings.OPENAI_API_KEY

# Timeout for Hactar embedding requests (large batches can be slow).
HACTAR_EMBED_TIMEOUT_S = 120

N_TOP_CHUNKS = 8
CACHE_DIR = settings.LITEREV_CACHE_DIR
CHROMA_DIR = CACHE_DIR / "chroma_db"


class _LazyOpenAIClient:
    """Construct the OpenAI client on first use rather than at import.

    The openai SDK raises when instantiated without an API key, so building
    the client at module load broke imports — and therefore test collection —
    in environments without ``OPENAI_API_KEY`` (e.g. CI). Deferring the
    construction keeps imports side-effect free while behaving identically
    once an attribute (``chat``, ``embeddings``, …) is actually used. The
    module-level ``openai_client`` name is preserved so existing
    ``from ... import openai_client`` call sites keep working unchanged.
    """

    __slots__ = ("_client",)

    def __init__(self) -> None:
        self._client: OpenAI | None = None

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            # Only the client's public names are delegated. Probes such as
            # mock.patch's « __func__ » and « _is_coroutine » must not build
            # the client: without a key, the SDK raises.
            raise AttributeError(name)
        if self._client is None:
            self._client = OpenAI(api_key=OPENAI_API_KEY)
        return getattr(self._client, name)


# Typed as OpenAI so existing call sites keep their exact typing; at runtime it
# is the lazy proxy above, which builds the real client on first attribute use.
openai_client: OpenAI = cast(OpenAI, _LazyOpenAIClient())
chroma_client = PersistentClient(path=str(CHROMA_DIR))


def hactar_embed(
    texts: list[str], *, timeout: float = HACTAR_EMBED_TIMEOUT_S
) -> list[list[float]]:
    """Embed ``texts`` through Hactar's Ollama gateway.

    POSTs to ``{HACTAR_BASE_URL}/ollama/api/embed`` with the
    ``HACTAR_EMBED_MODEL`` (``mxbai-embed-large`` by default, ~1024-dim). The
    returned vectors live in a *different* space than OpenAI
    ``text-embedding-3-large`` (3072-dim), so a collection built with this
    engine must also be queried with it.
    """
    base_url = str(settings.HACTAR_BASE_URL).rstrip("/")
    response = requests.post(
        f"{base_url}/ollama/api/embed",
        headers={
            "Authorization": f"Bearer {settings.HACTAR_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": settings.HACTAR_EMBED_MODEL,
            "input": texts,
        },
        verify=settings.HACTAR_VERIFY_SSL,  # nosec B501 - self-signed Hactar
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    embeddings = payload.get("embeddings")
    if embeddings is None:
        raise ValueError(f"Unexpected Hactar embed response: {payload!r}")
    return cast("list[list[float]]", embeddings)


def get_section_embed_engine(source: str) -> str:
    """Return the embedding engine ("openai" | "hactar") for ``source``.

    Driven by ``settings.SECTION_EMBED_ENGINE``; anything not listed defaults
    to OpenAI so existing (Geneva) collections keep their behaviour.
    """
    engines = getattr(settings, "SECTION_EMBED_ENGINE", {}) or {}
    return engines.get(source, "openai")


def embed_texts(
    texts: list[str], engine: str, *, timeout: float | None = None
) -> list[list[float]]:
    """Embed ``texts`` with the requested engine ("openai" | "hactar").

    ``timeout`` bounds each request, in seconds; ``None`` keeps the engine's
    default (``HACTAR_EMBED_TIMEOUT_S``, or the OpenAI client's own).
    """
    if not texts:
        return []
    if engine == "hactar":
        if timeout is None:
            return hactar_embed(texts)
        return hactar_embed(texts, timeout=timeout)
    client = (
        openai_client
        if timeout is None
        else openai_client.with_options(timeout=timeout)
    )
    response = client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [record.embedding for record in response.data]


def embed_query(question: str, source: str) -> list[float]:
    """Embed a single query for ``source`` using that source's engine.

    Keeps query-time embedding consistent with how the source's Chroma
    collection was built (``SECTION_EMBED_ENGINE``: OpenAI for the Geneva
    chambers, and for the federal courts unless ``FEDERAL_EMBED_ENGINE`` is
    set to Hactar).
    """
    engine = get_section_embed_engine(source)
    return embed_texts([question], engine)[0]


# Some Chroma deployments still hold the legacy English collection names
# (`civil_court`, `penal_court`, `administrative_court`) while the application
# now identifies chambers by the French names used in `Project.selected_indices`.
CHAMBER_COLLECTION_FALLBACKS = {
    "chambre_civile": "civil_court",
    "chambre_penale": "penal_court",
    "chambre_administrative": "administrative_court",
}


def get_chamber_collection(client: Any, chamber_name: str) -> Any:
    try:
        return client.get_collection(name=chamber_name)
    except NotFoundError:
        fallback = CHAMBER_COLLECTION_FALLBACKS.get(chamber_name)
        if not fallback:
            raise
        return client.get_collection(name=fallback)


def has_section_collection(source: str) -> bool:
    """Whether a non-empty section-embedded Chroma collection exists.

    The section-based ``CustomRagAnswersGenerator`` needs a per-source Chroma
    collection whose chunks carry ``section`` metadata. Geneva chambers always
    ship one; federal sources only once their section embeddings are built. When
    the collection is missing or empty, callers fall back to the generic
    ``RagAnswersManager`` so a federal project still yields answers.

    A genuinely missing collection (``NotFoundError``) is an expected, quiet
    condition. Any *other* error is logged at WARNING rather than silently
    swallowed: a transient Chroma failure must not masquerade as "no
    embeddings" and downgrade a chamber project to the generic pipeline without
    a trace (see ``literev.tasks._section_source_for``).

    With ``HYBRID_RETRIEVAL_ENABLED`` the section worker reads Elasticsearch
    and never Chroma, so the answer comes from the ``<source>_sections`` index
    instead (:func:`literev.libs.es_section_retrieval.has_section_index`).
    """
    if getattr(settings, "HYBRID_RETRIEVAL_ENABLED", False):
        from literev.libs.es_section_retrieval import has_section_index

        return has_section_index(source)
    try:
        collection = get_chamber_collection(chroma_client, source)
    except NotFoundError:
        logger.debug("No section Chroma collection for %r.", source)
        return False
    except Exception:
        logger.warning(
            "Error resolving section Chroma collection for %r; treating as "
            "unavailable and using the generic RAG pipeline.",
            source,
            exc_info=True,
        )
        return False

    try:
        return collection.count() > 0
    except Exception:
        logger.warning(
            "Error counting section Chroma collection for %r; treating as "
            "unavailable and using the generic RAG pipeline.",
            source,
            exc_info=True,
        )
        return False


DOCUMENT_SECTIONS = [
    "Majeure",
    "Mineure-Faits",
    "Mineure-Subsommation",
    "Conclusion",
]
# Get Geneva local date and time
geneva_dt = datetime.now(ZoneInfo("Europe/Zurich"))

# Date string, e.g.: "7 juin 2024, 11:34 (heure locale de Genève)"
date_str = geneva_dt.strftime("%-d %B %Y, %H:%M (heure locale de Genève)")

STRICT_GUARD = """
Date de la réponse : {date}
Vous etes un expert du droit suisse specialise dans la jurisprudence.
Vous devez fonder votre raisonnement uniquement sur le contexte fourni.
Si quelque chose ne peut pas etre deduit strictement de celui-ci, repondez: "L'information requise n'est pas indiquee dans le contexte".
N'ajoutez jamais de connaissances generales ni d'hypotheses.
Distinguez toujours qui affirme quoi :
- ce que la juridiction retient, juge ou constate (« la Cour retient », « la Chambre juge ») ;
- ce qu'une partie allègue, soutient ou conclut (« le recourant soutient », « l'autorité intimée fait valoir ») ;
- ce que l'autorité ou l'instance précédente a décidé (« la décision attaquée », « le premier juge »).
Ne présentez jamais un argument, une allégation ou une conclusion d'une partie, ni la décision attaquée, comme une constatation de la juridiction.
Si la juridiction laisse une question ouverte, ne la tranche pas ou la renvoie à une autre autorité, dites-le expressément et ne la présentez pas comme établie.
N'énoncez un droit ou une règle que si la juridiction l'énonce ou l'applique elle-même dans le contexte.
Veuillez répondre strictement en français.
""".format(date=date_str)

PROMPTS = [
    {
        "name": "A_strict_context",
        "system": STRICT_GUARD,
        "user_template": """
        Question: {question}

        Contexte: {context}

        **Instruction** : Réponds à la question ci-dessus en te basant uniquement sur le contexte fourni.

        Structure ta réponse **strictement** en un objet JSON où chaque clé ("Examen des faits", "Analyse juridique (subsomption)", "Décision finale") a pour valeur une unique chaîne de caractères résumant la section concernée. N'utilise ni listes, ni dictionnaires imbriqués. Si tu veux séparer des éléments, utilise des points, des puces, ou des retours à la ligne dans la chaîne, mais jamais d'autres structures.

        Exemple attendu :
        {{
            "Examen des faits": "Résumé des faits ici, sous forme de texte.",
            "Analyse juridique (subsomption)": "Résumé de l'analyse ici, sous forme de texte.",
            "Décision finale": "Résumé de la décision finale ici, sous forme de texte."
        }}

        Dans « Examen des faits », rapporte les faits tels que la juridiction les constate et signale les faits seulement allégués par une partie.
        Dans « Analyse juridique (subsomption) », attribue chaque argument à son auteur et ne présente comme motif de la juridiction que ce qu'elle retient elle-même ; indique les questions qu'elle laisse ouvertes.
        Dans « Décision finale », reprends l'issue telle que la juridiction la prononce (admis, rejeté, irrecevable, renvoi), sans l'étendre.

        Retourne uniquement ce JSON, sans ajout d'explications ni de texte supplémentaire.
        """,
        "max_tokens": 2400,
        "temperature": 0.1,
    },
]


# Keeping ROUTING_HINTS to future implementation

ROUTING_HINTS = {
    "majeure": [
        "règle",
        "base légale",
        "article",
        "jurisprudence",
        "quelle règle",
        "fondement",
    ],
    "faits": [
        "faits",
        "que s'est-il passé",
        "chronologie",
        "où",
        "quand",
        "qui",
    ],
    "subsommation": [
        "application",
        "pourquoi",
        "comment",
        "motivation",
        "raison",
        "analyse",
    ],
    "conclusion": [
        "décision",
        "dispositif",
        "issue",
        "remède",
        "recours",
        "résultat",
        "a-t-il gagné",
    ],
    "metadata": ["tribunal", "date", "référence", "numéro", "section"],
}

SECTION_MAP = {
    "majeure": ["Majeure"],
    "faits": ["Mineure-Faits"],
    "subsommation": ["Mineure-Subsommation"],
    "conclusion": ["Conclusion"],
    "metadata": ["Metadata"],
}


def route_question(question: str) -> list[str]:
    q = question.lower()
    scores = {k: 0 for k in ROUTING_HINTS}
    for k, hints in ROUTING_HINTS.items():
        for h in hints:
            if h in q:
                scores[k] += 1
    # pick top scoring; if tie or none, return all
    top = [k for k, v in scores.items() if v == max(scores.values()) and v > 0]
    if not top:
        return [
            "Majeure",
            "Mineure-Faits",
            "Mineure-Subsommation",
            "Conclusion",
            "Metadata",
        ]
    # Map to sections
    sections = []
    for k in top:
        sections.extend(SECTION_MAP[k])
    return sections or [
        "Majeure",
        "Mineure-Faits",
        "Mineure-Subsommation",
        "Conclusion",
        "Metadata",
    ]


FRENCH_ONLY = "Veuillez répondre strictement en français."
# The language a section answer is written in, named in French because the
# section prompt is in French; a decision in French keeps the prompt as is.
_SECTION_ANSWER_LANGUAGES = {
    "de": "allemand",
    "it": "italien",
    "en": "anglais",
}


def section_system_prompt(system: str, context: str) -> str:
    """The section prompt asking for the decision's language.

    Parameters
    ----------
    system
        The section system prompt, which asks for French.
    context
        The decision's chunks shown to the model.

    Returns
    -------
    str
        ``system`` unchanged for a French (or undetected) decision, else
        with the French-only line replaced by the decision's language; the
        JSON keys stay in French, which the answer parsers read.
    """
    try:
        from lr_preprocessing import detect_language

        language = detect_language(context[:4000]) or "fr"
    except Exception:
        language = "fr"
    name = _SECTION_ANSWER_LANGUAGES.get(language)
    if name is None:
        return system
    return system.replace(
        FRENCH_ONLY,
        f"Veuillez répondre strictement en {name}, la langue de la décision ; "
        "les clés de l'objet JSON restent en français.",
    )


def llm_answer(question: str, blocks: dict[str, list[str]]) -> str:
    # building structured context
    parts = []
    for sec, items in blocks.items():
        if (
            sec == "Majeure"
        ):  # Adding this to avoid retrieving answers from majeure section
            continue
        if items:
            parts.append(f"## {sec}\n" + "\n".join(f"{i}" for i in items))
    ctx = "\n\n".join(parts)

    if not ctx.strip():
        return "No relevant context was found for this document."

    # getting the ans
    prompt = PROMPTS[0]
    temperature = cast(float, prompt["temperature"])

    # Prepare messages for the API
    system_message = cast(
        dict[str, str],
        {
            "role": "system",
            "content": section_system_prompt(str(prompt["system"]), ctx),
        },
    )
    user_template = cast(str, prompt["user_template"])
    user_message = {
        "role": "user",
        "content": user_template.format(question=question, context=ctx),
    }

    # Call the OpenAI ChatCompletion endpoint with CHAT_MODEL
    response = openai_client.chat.completions.create(  # type: ignore[call-overload]
        messages=[system_message, user_message],
        response_format={"type": "json_object"},
        **chat_model_request(temperature=temperature),
    )

    answer = response.choices[0].message.content

    return answer if answer else ""


def get_best_section_chunks(record_key, embedded_question, collection):
    # Single query for all sections of this record_key; group by section in
    # Python afterward. Avoids the compound `$and` filter, which returns empty
    # results at scale (e.g. chambre_administrative at ~2.2M chunks) and was
    # also 4x slower than necessary (one query per section).
    results = collection.query(
        query_embeddings=embedded_question,
        where={"record_key": record_key},
        include=["documents", "metadatas"],
    )

    blocks: dict[str, list[str]] = {
        section: [] for section in DOCUMENT_SECTIONS
    }

    documents = results.get("documents") or []
    metadatas = results.get("metadatas") or []
    if not documents or not metadatas:
        return blocks

    for doc, meta in zip(documents[0], metadatas[0]):
        section = meta.get("section")
        if section in blocks:
            blocks[section].append(doc)

    for section in blocks:
        blocks[section] = blocks[section][:N_TOP_CHUNKS]

    return blocks
