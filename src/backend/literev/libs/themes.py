"""A dossier's themes: its decisions grouped by meaning, in the background.

Every dossier's decisions are mapped as soon as they are collected (ADR
0010): one embedding per decision (``HYBRID_EMBED_ENGINE``, cached per
decision so a decision found again by another dossier costs nothing), a 2-D
layout and themes from :func:`lr_clustering.semantic_themes` (each
language's mean vector subtracted, so a French, a German and an Italian
decision on one question share a theme), and one model call per theme for
its title and summary, in the dossier's language, several themes at once.
When the embedding engine fails the vectors come from TF-IDF reduced by a
truncated SVD: a map split more by language, never no map.

The map is stored as before (:class:`~literev.models.Cluster`, one per
theme, ``order`` 1 for the largest; :class:`~literev.models.ClusterElement`,
one point per decision) and drawn by the React interface from those
coordinates.
"""

from __future__ import annotations

import logging
import threading

from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

import distinctipy
import joblib
import numpy as np
import numpy.typing as npt

from django.conf import settings
from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from spacy.lang.de.stop_words import STOP_WORDS as DE_STOP_WORDS
from spacy.lang.en.stop_words import STOP_WORDS as EN_STOP_WORDS
from spacy.lang.fr.stop_words import STOP_WORDS as FR_STOP_WORDS
from spacy.lang.it.stop_words import STOP_WORDS as IT_STOP_WORDS

from literev.libs.embeddings import embed_texts
from literev.libs.research.case_law import CaseLawUnavailable
from literev.libs.research.es_client import elasticsearch_client
from literev.libs.research.similar import ElasticsearchSimilarCaseLaw
from literev.libs.sources import collection_source
from literev.models import Cluster, ClusterElement, Document, Project
from lr_clustering import ClusterDescription, centre_languages, semantic_themes

logger = logging.getLogger(__name__)

# Characters of each decision embedded (about 2,300 tokens): the start of a
# decision names the parties, the issue and, in most courts, the summary of
# the reasoning.
EMBED_CHARS = 8_000
# Decisions per embedding request.
EMBED_BATCH = 64
# How long a decision's vector stays cached (seconds): a decision's text
# does not change.
VECTOR_TTL_S = 90 * 24 * 3600
# Dimensions of the TF-IDF fallback.
FALLBACK_DIMENSIONS = 128
# Keywords stored per theme (``Cluster.topic``): the filter key, and what
# the map shows when the title call failed.
THEME_KEYWORDS = 8
# Themes described at once.
DESCRIBE_WORKERS = 4

_WORD_RE = r"(?u)\b[^\W\d_]{4,}\b"
# Words never a theme's keyword: the function words of the four languages
# (« pour », « dans », « nicht », « that ») and the abbreviations every
# decision uses for its reasons (« consid. », « Erw. »).
_KEYWORD_STOP_WORDS = sorted(
    {*FR_STOP_WORDS, *DE_STOP_WORDS, *IT_STOP_WORDS, *EN_STOP_WORDS}
    | {
        "consid",
        "considérant",
        "considérants",
        "erwägung",
        "erwägungen",
        "considerando",
    }
)


def _vector_key(engine: str, document: Document) -> str:
    """The cache key of a decision's vector: its source and record key, or
    the project document's own id for one without a record key."""
    if document.chamber and document.record_key:
        return f"docvec:v1:{engine}:{document.chamber}:{document.record_key}"
    return f"docvec:v1:{engine}:document:{document.pk}"


class ProjectDeleted(Exception):
    """The project was deleted while its themes were built."""


def decision_vectors(
    documents: Sequence[Document],
    keep_going: Callable[[], bool] | None = None,
    max_missing: int | None = None,
) -> npt.NDArray[np.float64] | None:
    """One embedding per decision, in order, cached per decision; ``None``
    when the engine fails or returns a wrong count, or when more than
    ``max_missing`` decisions are not cached (a web request then does not
    embed a whole project). A decision's text is read only when its vector
    is not cached, so callers can defer the text fields.

    Raises
    ------
    ProjectDeleted
        When ``keep_going``, asked before each batch, answers ``False``.
    """
    engine = str(getattr(settings, "HYBRID_EMBED_ENGINE", "openai"))
    keys = [_vector_key(engine, document) for document in documents]
    cached = cache.get_many(keys)
    missing = [i for i, key in enumerate(keys) if key not in cached]
    if max_missing is not None and len(missing) > max_missing:
        return None
    fresh: dict[str, bytes] = {}
    try:
        for start in range(0, len(missing), EMBED_BATCH):
            if keep_going is not None and not keep_going():
                raise ProjectDeleted
            rows = missing[start : start + EMBED_BATCH]
            texts = [
                (documents[i].raw_document_text or " ")[:EMBED_CHARS]
                for i in rows
            ]
            vectors = embed_texts(texts, engine)
            if len(vectors) != len(rows):
                logger.warning(
                    "The embedding engine returned %d vectors for %d "
                    "decisions.",
                    len(vectors),
                    len(rows),
                )
                return None
            for i, vector in zip(rows, vectors):
                fresh[keys[i]] = np.asarray(vector, dtype=np.float16).tobytes()
    except ProjectDeleted:
        raise
    except Exception:  # the map must not depend on the engine
        logger.warning("Embedding the decisions failed.", exc_info=True)
        return None
    if fresh:
        cache.set_many(fresh, timeout=VECTOR_TTL_S)
    stored = {**cached, **fresh}
    return np.stack(
        [
            np.frombuffer(stored[key], dtype=np.float16).astype(np.float64)
            for key in keys
        ]
    )


def fallback_vectors(texts: Sequence[str]) -> npt.NDArray[np.float64]:
    """TF-IDF reduced to at most ``FALLBACK_DIMENSIONS`` dimensions."""
    matrix = TfidfVectorizer(
        token_pattern=_WORD_RE, max_df=0.6, min_df=2, sublinear_tf=True
    ).fit_transform([text or " " for text in texts])
    dimensions = min(
        FALLBACK_DIMENSIONS, matrix.shape[0] - 1, matrix.shape[1] - 1
    )
    if dimensions < 2:
        return np.asarray(matrix.toarray(), dtype=np.float64)
    reduced = TruncatedSVD(n_components=dimensions, random_state=5)
    return np.asarray(reduced.fit_transform(matrix), dtype=np.float64)


def theme_keywords(
    texts: Sequence[str], themes: npt.NDArray[np.int64], count: int
) -> list[str]:
    """Per theme, its ``THEME_KEYWORDS`` most distinctive words (class-based
    TF-IDF over each theme's texts), comma-separated."""
    joined = [
        " ".join(text for text, theme in zip(texts, themes) if theme == index)
        for index in range(count)
    ]
    vectorizer = TfidfVectorizer(
        token_pattern=_WORD_RE,
        max_df=0.8 if count > 2 else 1.0,
        stop_words=_KEYWORD_STOP_WORDS,
    )
    try:
        matrix = vectorizer.fit_transform(joined)
    except ValueError:  # no word at all
        return [""] * count
    words = np.asarray(vectorizer.get_feature_names_out())
    keywords = []
    for row in range(count):
        scores = matrix[row].toarray().ravel()
        best = [
            words[i]
            for i in np.argsort(-scores)[:THEME_KEYWORDS]
            if scores[i] > 0
        ]
        keywords.append(", ".join(best))
    return keywords


def theme_language(project: Project, documents: Sequence[Document]) -> str:
    """The language a dossier's themes are titled in: its research's memo
    language, else its decisions' most common one."""
    research = project.research
    result = research.result if research is not None else None
    if isinstance(result, dict) and isinstance(result.get("language"), str):
        return str(result["language"])[:2]
    counts = Counter((document.language or "")[:2] for document in documents)
    counts.pop("", None)
    return counts.most_common(1)[0][0] if counts else "fr"


# The theme of the decisions a former clustering left unplaced (projects
# mapped before ADR 0010; every decision has a theme since).
UNCLASSIFIED_PAPERS_TOPIC = "unclassified papers"
UNCLASSIFIED_TOPIC_LABEL = "Unclassified decisions"
UNCLASSIFIED_PAPERS_COLOR = "#9494b8"


def get_color_map(topics: list[str]) -> tuple[list[str], list[str]]:
    """The themes' topics and their colours, in the given order: distinct,
    seeded colours, so a theme keeps its colour on every screen; the former
    unclassified theme last, in grey.

    Parameters
    ----------
    topics
        The project's ``Cluster.topic`` values, by ``order``.

    Returns
    -------
    tuple[list[str], list[str]]
        The topics and one hex colour per topic.
    """
    kept = [topic for topic in topics if topic != UNCLASSIFIED_PAPERS_TOPIC]
    colors = distinctipy.get_colors(n_colors=max(len(kept), 1), rng=5)
    palette = [distinctipy.get_hex(color) for color in colors][: len(kept)]
    if len(kept) < len(topics):
        return [*kept, UNCLASSIFIED_PAPERS_TOPIC], [
            *palette,
            UNCLASSIFIED_PAPERS_COLOR,
        ]
    return kept, palette


# The decision texts the map and the neighbours do not load.
_TEXT_FIELDS = (
    "document__raw_document_text",
    "document__document_html_text",
    "document__prepared_for_ngrams",
    "document__preprocessed_document",
    "document__descriptors",
    "document__standards",
)


class MapPoint(TypedDict):
    """One decision on a project's map."""

    document_id: int
    x: float
    y: float
    cluster_id: int
    source: str
    record_key: str
    citation: str
    language: str
    year: int | None


def theme_map(project: Project) -> list[MapPoint]:
    """The project's map: one point per decision placed in a theme."""
    elements = ClusterElement.objects.filter(cluster__project=project)
    elements = elements.select_related("document").defer(*_TEXT_FIELDS)
    return [
        {
            "document_id": element.document_id,
            "x": round(element.pos_x, 4),
            "y": round(element.pos_y, 4),
            "cluster_id": element.cluster_id,
            "source": collection_source(element.document.chamber or ""),
            "record_key": element.document.record_key or "",
            "citation": element.document.decision_type or "",
            "language": (element.document.language or "")[:2],
            "year": (
                element.document.decision_date.year
                if element.document.decision_date
                else None
            ),
        }
        for element in elements
    ]


NEIGHBOURS = 8
# A request for neighbours embeds at most this many decisions whose vector
# is no longer cached; beyond, the map's coordinates serve.
NEIGHBOURS_EMBED_MAX = 20


class Neighbour(TypedDict):
    """A decision close in meaning to another one of the same project."""

    document_id: int
    source: str
    record_key: str
    citation: str
    year: int | None
    similarity: float


def neighbours(
    project: Project, document_id: int, count: int = NEIGHBOURS
) -> list[Neighbour] | None:
    """The ``count`` decisions of the project closest in meaning to one of
    them, closest first; ``None`` when the decision is not on its map.

    Closeness is the cosine of the decisions' embeddings (cached per
    decision by ``build_themes``), each language's mean taken out as for the
    themes, so a German decision can be the neighbour of a French one. When
    the engine fails, or more than :data:`NEIGHBOURS_EMBED_MAX` decisions
    are no longer cached, the map's coordinates serve instead. The texts are
    not loaded, except those of the decisions embedded again.
    """
    elements = list(
        ClusterElement.objects.filter(cluster__project=project)
        .select_related("document")
        .defer(*_TEXT_FIELDS)
        .order_by("document_id")
    )
    row = next(
        (i for i, e in enumerate(elements) if e.document_id == document_id),
        None,
    )
    if row is None:
        return None
    documents = [element.document for element in elements]
    vectors = decision_vectors(documents, max_missing=NEIGHBOURS_EMBED_MAX)
    if vectors is not None:
        languages = [(document.language or "")[:2] for document in documents]
        centred = centre_languages(vectors, languages)
        scores = centred @ centred[row]
    else:
        points = np.array([[e.pos_x, e.pos_y] for e in elements])
        distances = np.linalg.norm(points - points[row], axis=1)
        scores = 1.0 / (1.0 + distances)
    order = [i for i in np.argsort(-scores, kind="stable") if i != row]
    return [
        {
            "document_id": documents[i].pk,
            "source": collection_source(documents[i].chamber or ""),
            "record_key": documents[i].record_key or "",
            "citation": documents[i].decision_type or "",
            "year": (
                documents[i].decision_date.year
                if documents[i].decision_date
                else None
            ),
            "similarity": round(float(scores[i]), 3),
        }
        for i in order[: max(0, count)]
    ]


# Decisions asked from the section indexes for the neighbours outside a
# dossier: enough that those of the dossier can be left out.
OUTSIDE_CANDIDATES = 40


class OutsideNeighbour(TypedDict):
    """A decision outside a project, close in meaning to one of its own."""

    source: str
    record_key: str
    citation: str
    court: str
    title: str
    year: int | None
    similarity: float


def outside_neighbours(
    project: Project, document_id: int, count: int = NEIGHBOURS
) -> list[OutsideNeighbour] | None:
    """The ``count`` decisions outside the project closest in meaning to one
    of its decisions, closest first; ``None`` when the decision is not on
    its map.

    The decision's cached embedding (:func:`decision_vectors`, the engine
    the ``<source>_sections`` indexes were built with) is the kNN query over
    every court's section index, so nothing new is embedded once the themes
    are built. Sources without a section index are not searched; the
    decisions of the project and the decision itself are left out.

    Raises
    ------
    CaseLawUnavailable
        When the decision cannot be embedded or Elasticsearch fails.
    """
    elements = ClusterElement.objects.filter(cluster__project=project)
    if not elements.filter(document_id=document_id).exists():
        return None
    document = Document.objects.get(pk=document_id)
    vectors = decision_vectors([document])
    if vectors is None:
        raise CaseLawUnavailable("The decision could not be embedded.")
    vector = [float(value) for value in vectors[0]]
    port = ElasticsearchSimilarCaseLaw(
        elasticsearch_client(),
        embed=lambda texts: [vector for _ in texts],
        k=OUTSIDE_CANDIDATES,
        num_candidates=OUTSIDE_CANDIDATES * 5,
    )
    hits = port.similar(
        [document.decision_type or document.record_key or "decision"],
        size=OUTSIDE_CANDIDATES,
    )[0]
    inside = {
        (collection_source(collection or ""), key or "")
        for collection, key in Document.objects.filter(
            project=project
        ).values_list("chamber", "record_key")
    }
    found: list[OutsideNeighbour] = []
    for hit in hits:
        if (hit.source, hit.record_key) in inside:
            continue
        found.append(
            {
                "source": hit.source,
                "record_key": hit.record_key,
                "citation": hit.citation,
                "court": hit.court,
                "title": hit.title,
                "year": int(year)
                if (year := (hit.decision_date or "")[:4]).isdigit()
                else None,
                "similarity": round(float(hit.score), 3),
            }
        )
        if len(found) >= max(0, count):
            break
    return found


def _describe(
    cluster: Cluster, language: str, other_themes: list[str]
) -> ClusterDescription:
    """Title and summary of one theme, empty when the call fails (the map
    shows its keywords). Runs in a worker thread, which closes its own
    database connection."""
    from literev.libs.nlp import nlp_topic_description

    try:
        return nlp_topic_description(
            cluster, language=language, other_themes=other_themes
        )
    except Exception:
        logger.exception("Could not describe theme %s.", cluster.pk)
        return ClusterDescription()
    finally:
        if threading.current_thread() is not threading.main_thread():
            connection.close()


def build_themes(project: Project) -> int:
    """Map the project's decisions into themes; the number of themes.

    The project's former themes are replaced. Decisions without text are
    left off the map.

    Raises
    ------
    ProjectDeleted
        When the project is deleted while its decisions are embedded.
    """
    documents = [
        document
        for document in Document.objects.filter(project=project).order_by("pk")
        if (document.raw_document_text or "").strip()
    ]
    if not documents:
        Cluster.objects.filter(project=project).delete()
        return 0
    texts = [document.raw_document_text or "" for document in documents]

    def exists() -> bool:
        # Still there; the update records the pipeline's progress.
        return bool(
            Project.objects.filter(pk=project.pk).update(
                progress_at=timezone.now()
            )
        )

    vectors = decision_vectors(documents, keep_going=exists)
    if vectors is None:
        vectors = fallback_vectors(texts)
    languages = [(document.language or "")[:2] for document in documents]
    layout = semantic_themes(vectors, languages)
    keywords = theme_keywords(texts, layout.themes, layout.count)
    with transaction.atomic():
        Cluster.objects.filter(project=project).delete()
        clusters = Cluster.objects.bulk_create(
            [
                Cluster(
                    project=project,
                    order=index + 1,
                    topic=keywords[index] or f"theme {index + 1}",
                )
                for index in range(layout.count)
            ]
        )
        ClusterElement.objects.bulk_create(
            [
                ClusterElement(
                    document=document,
                    cluster=clusters[int(layout.themes[row])],
                    pos_x=float(layout.coordinates[row, 0]),
                    pos_y=float(layout.coordinates[row, 1]),
                )
                for row, document in enumerate(documents)
            ]
        )
    # How typical of its theme each decision is, where the selection table
    # and the theme descriptions read it (``data_files.load_hdbscan_prob``).
    joblib.dump(
        layout.centrality,
        settings.ARTICLE_DATA / f"hdbscan_scores_project_{project.pk}.pkl",
    )
    joblib.dump(
        [document.pk for document in documents],
        settings.ARTICLE_DATA / f"id_list_project_{project.pk}.pkl",
    )
    language = theme_language(project, documents)
    with ThreadPoolExecutor(max_workers=DESCRIBE_WORKERS) as pool:
        descriptions = list(
            pool.map(
                lambda c: _describe(
                    c,
                    language,
                    [o.topic for o in clusters if o.pk != c.pk and o.topic],
                ),
                clusters,
            )
        )
    for cluster, description in zip(clusters, descriptions):
        cluster.label = description.label
        cluster.summary = description.summary
    Cluster.objects.bulk_update(clusters, ["label", "summary"])
    logger.info(
        "Project %s: %d decisions in %d themes.",
        project.pk,
        len(documents),
        layout.count,
    )
    return layout.count
