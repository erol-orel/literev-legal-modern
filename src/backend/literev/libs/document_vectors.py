"""Language-independent vectors for the cluster map of a multilingual corpus.

TF-IDF compares words, so a corpus mixing French and German decisions splits
into one cluster per language before any theme (a research's analysis of
305 decisions, 2026-12-16: two clusters, « Indemnisation en procédure
pénale » and « Rechtsmittel und Entschädigung im Strafverfahren »). When a
corpus mixes languages, each document is embedded with the configured engine
(``HYBRID_EMBED_ENGINE``; OpenAI ``text-embedding-3-large`` by default, which
places a French and a German text on the same subject close together) and
the map is built from those vectors. Embeddings still carry the language
(the same 287 decisions embedded as they are: one cluster per language
again), so each language's mean vector is taken from its documents before
the map (:func:`centre_languages`): what is left is what the document is
about. A corpus in one language keeps TF-IDF; a failed embedding call falls
back to it too.
"""

from __future__ import annotations

import logging

from collections import Counter
from collections.abc import Sequence

import numpy as np
import numpy.typing as npt

from django.conf import settings

from literev.libs.embeddings import embed_texts

logger = logging.getLogger(__name__)

# A corpus is multilingual when its second language holds at least this
# share of the documents whose language is known.
MULTILINGUAL_MIN_SHARE = 0.1
# Characters of each document embedded (about 3,500 tokens, under the
# model's 8,191): the start of a decision names the parties, the issue and,
# in most courts, the summary of the reasoning.
EMBED_CHARS = 12_000
# Documents per embedding request.
EMBED_BATCH = 32


def is_multilingual(languages: Sequence[str]) -> bool:
    """Whether a second language holds ``MULTILINGUAL_MIN_SHARE`` of the
    documents (unknown languages left out)."""
    counts = Counter(code for code in languages if code)
    if len(counts) < 2:
        return False
    total = sum(counts.values())
    second = counts.most_common(2)[1][1]
    return second / total >= MULTILINGUAL_MIN_SHARE


def centre_languages(
    vectors: npt.NDArray[np.float64], languages: Sequence[str]
) -> npt.NDArray[np.float64]:
    """``vectors`` less the mean vector of their language, unit length."""
    centred = np.array(vectors, dtype=np.float64)
    codes = np.array([code or "" for code in languages])
    for code in set(codes.tolist()):
        rows = codes == code
        centred[rows] -= centred[rows].mean(axis=0)
    norms = np.linalg.norm(centred, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return centred / norms


def document_vectors(
    texts: Sequence[str], languages: Sequence[str]
) -> npt.NDArray[np.float64] | None:
    """One language-centred embedding per text, in order
    (:func:`centre_languages`), or ``None`` when the engine fails (the
    caller keeps TF-IDF)."""
    engine = str(getattr(settings, "HYBRID_EMBED_ENGINE", "openai"))
    vectors: list[list[float]] = []
    try:
        for start in range(0, len(texts), EMBED_BATCH):
            batch = [
                (text or " ")[:EMBED_CHARS]
                for text in texts[start : start + EMBED_BATCH]
            ]
            vectors.extend(embed_texts(batch, engine))
    except Exception:  # the map must not depend on the embedding engine
        logger.warning(
            "Embedding the documents failed; the map uses TF-IDF.",
            exc_info=True,
        )
        return None
    if len(vectors) != len(texts):
        logger.warning(
            "The embedding engine returned %d vectors for %d documents; "
            "the map uses TF-IDF.",
            len(vectors),
            len(texts),
        )
        return None
    return centre_languages(np.asarray(vectors, dtype=np.float64), languages)
