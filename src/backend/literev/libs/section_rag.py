"""Section answers: a question to the decisions of a source with a section
index (``<source>_sections``).

Each decision answers in three parts, its facts, the court's reasoning and
the outcome, from the chunks of its sections closest to the question
(:mod:`literev.libs.es_section_retrieval`), in its own language with the JSON
keys in French. One call then writes the summary, its key elements and the
articles applied, with the decisions each rests on.
"""

from __future__ import annotations

import json
import logging

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from literev.libs.es_section_retrieval import (
    SECTION_NAMES,
    embed_section_query,
    get_best_section_chunks_es,
)
from literev.libs.openai_chat import chat_model_request
from literev.libs.openai_client import openai_client
from literev.libs.rag_answers import Answer, QuestionRun, faithfulness
from literev.models import Document, ProjectDocumentRAG
from lr_legal import question_section_chunks
from lr_preprocessing import detect_language
from lr_rag import flatten_and_sanitize, sanitize_replace

logger = logging.getLogger(__name__)

# Chunks kept per section when a decision is cut from its own text.
N_TOP_CHUNKS = 8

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
"""

ANSWER_PROMPT = """Question: {question}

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
"""

SUMMARY_SYSTEM = "Expert juridique specialise en synthese jurisprudentielle."
SUMMARY_PROMPT = """Date de la réponse : {date}
Question: {question}

Réponses des experts:
{answers}

Contexte supplémentaire (Majeure) par document:
{rules}
---

Instructions :
- Utilise UNIQUEMENT les réponses ci-dessus ET les phrases majeures associées à chaque document ci-dessus.
- Pour chaque élément de 'key_elements' et 'law_articles', la clé 'references' est TOUJOURS une LISTE des doc_id utilisés, choisis uniquement parmi ceux présentés ci-dessus, même s'il n'y en a qu'un.
- Pour les 'law_articles', prends en compte à la fois la réponse et la majeure liée au doc_id.
- Donne uniquement l'objet JSON suivant, sans rien avant ni après :
{{
  "summary": "Résumé synthétique en un paragraphe répondant à la question. Pas d'exemple.",
  "key_elements": [
     {{
       "element": "Nom de l'élément clé",
       "description": "Description de l'élément en relation avec la question",
       "references": [1, 3, 5]
     }}
  ],
  "law_articles": [
     {{
       "article": "Numéro ou titre d'article",
       "content": "Contenu pertinent résumé ou extrait, basé sur la question, les réponses et la majeure du ou des doc_id référencés.",
       "references": [2, 4]
     }}
  ]
}}
- Toutes les valeurs doivent être rédigées en {language}.
"""

# The parts of an answer, by the names the model gives them.
FACTS = ("Examen des faits", "Mineure-Faits", "Faits")
REASONING = (
    "Analyse juridique (subsomption)",
    "Mineure-Subsommation",
    "Subsommation",
    "Mineure-Subsomption",
    "Subsomption",
)
OUTCOME = ("Décision finale", "Conclusion")
PARTS = (FACTS, REASONING, OUTCOME)

FRENCH_ONLY = "Veuillez répondre strictement en français."
# The language a section answer is written in, named in French because the
# section prompt is in French; a decision in French keeps the prompt as is.
_LANGUAGES = {"de": "allemand", "it": "italien"}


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
    name = _LANGUAGES.get(detect_language(context[:4000]) or "fr")
    if name is None:
        return system
    return system.replace(
        FRENCH_ONLY,
        f"Veuillez répondre strictement en {name}, la langue de la décision ; "
        "les clés de l'objet JSON restent en français.",
    )


def _now() -> str:
    """The date the answer is given on, in Geneva."""
    return datetime.now(ZoneInfo("Europe/Zurich")).strftime("%d.%m.%Y, %H:%M")


def _json_reply(system: str, prompt: str, temperature: float) -> str:
    """``CHAT_MODEL``'s reply, a JSON object."""
    response = openai_client.chat.completions.create(
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        response_format={"type": "json_object"},
        **chat_model_request(temperature=temperature),
    )
    return response.choices[0].message.content or ""


def read_sections(blocks: dict[str, list[str]]) -> dict[str, list[str]]:
    """The sections the answer is read from: not the ``Majeure``, whose
    rules are not about the case."""
    return {
        name: chunks
        for name, chunks in blocks.items()
        if chunks and name != "Majeure"
    }


def llm_answer(question: str, blocks: dict[str, list[str]]) -> str:
    """The decision's answer, as JSON, from its sections."""
    context = "\n\n".join(
        f"## {name}\n" + "\n".join(chunks)
        for name, chunks in read_sections(blocks).items()
    )
    return _json_reply(
        section_system_prompt(STRICT_GUARD.format(date=_now()), context),
        ANSWER_PROMPT.format(question=question, context=context),
        temperature=0.1,
    )


def answer_part(answer: str, part: tuple[str, ...]) -> str:
    """One part of a stored answer, under any of its names."""
    block = json.loads(answer)
    return next((str(block[name]) for name in part if block.get(name)), "")


def section_chunks(
    document: Document, question: str, vector: list[float], source: str
) -> dict[str, list[str]]:
    """The decision's chunks closest to the question, by section.

    A decision the index lacks, such as one a Geneva chamber received from
    entscheidsuche after its index was built (``update_geneva_chambers``), is
    cut into sections from its own text, keeping per section the chunks that
    share the most words with the question
    (:func:`lr_legal.question_section_chunks`).
    """
    blocks = get_best_section_chunks_es(
        document.record_key or "", question, vector, source
    )
    if read_sections(blocks) or not document.raw_document_text:
        return blocks
    blocks = question_section_chunks(
        document.raw_document_text, question, top_k=N_TOP_CHUNKS
    )
    # Before the facts, a cantonal decision has its caption (bench, parties,
    # counsel), not a headnote: the summary would read it as the legal rule.
    return {**blocks, "Majeure": []}


def answer_sections(
    document: Document, question: str, vector: list[float], source: str
) -> Answer:
    """One decision's answer in three parts, and its score. Reads no
    database: it runs in a thread."""
    empty = json.dumps({part[0]: "" for part in PARTS}, ensure_ascii=False)
    blocks: dict[str, list[str]] = {name: [] for name in SECTION_NAMES}
    try:
        blocks |= section_chunks(document, question, vector, source)
        if not read_sections(blocks):
            return Answer(empty, context=blocks)
        answer = flatten_and_sanitize(llm_answer(question, blocks))
        parts = [text for p in PARTS if (text := answer_part(answer, p))]
    except Exception as error:
        logger.warning(
            "Answering doc %s failed (%s).",
            document.pk,
            type(error).__name__,
        )
        return Answer(empty, context=sanitize_replace(blocks), failed=True)
    read = [c for chunks in read_sections(blocks).values() for c in chunks]
    return Answer(
        answer,
        context=sanitize_replace(blocks),
        score=(
            faithfulness(question, "\n".join(parts), read) if parts else None
        ),
        valid=bool(parts),
    )


def summary_prompt(question: str, rows: list[ProjectDocumentRAG]) -> str:
    """The prompt of the summary, its key elements and the articles."""
    answers = "\n\n".join(
        f"[{row.document_id}]:\n{answer_part(row.answer, REASONING)}"
        for row in rows
    )
    rules = "\n\n".join(
        f"[{row.document_id}]:\n"
        + "\n".join(row.citation_context.get("Majeure", []))
        for row in rows
    )
    language = _LANGUAGES.get(detect_language(question) or "fr", "français")
    return SUMMARY_PROMPT.format(
        date=_now(),
        question=question,
        answers=answers,
        rules=rules,
        language=language,
    )


class SectionRun(QuestionRun):
    """The question to decisions of one source with a section index."""

    def __init__(
        self, project_rag_id: int, documents_ids: list[int], source: str
    ) -> None:
        super().__init__(project_rag_id, documents_ids)
        self.source = source

    def run(self, max_answers: int | None = None) -> None:
        """Ask and summarise; only the best ``max_answers`` decisions when
        given."""
        query = self.query
        # The question is embedded once for all the decisions.
        vector = embed_section_query(query)
        rows = self.ask(
            self.documents(best_first=max_answers is not None)[:max_answers],
            lambda document: answer_sections(
                document, query, vector, self.source
            ),
        )
        self.save(status="generating_summary")
        self.finish(self.summarise(rows))

    def summarise(self, rows: list[ProjectDocumentRAG]) -> dict[str, Any]:
        """The summary of the valid answers."""
        nothing: dict[str, Any] = {"key_elements": [], "law_articles": []}
        if not rows:
            return {"summary": "No relevant context was found.", **nothing}
        try:
            summary = json.loads(
                _json_reply(
                    SUMMARY_SYSTEM,
                    summary_prompt(self.query, rows),
                    temperature=0.1,
                )
            )
            if not isinstance(summary, dict):
                raise ValueError("The summary is not a JSON object.")
        except Exception as error:
            logger.warning("Summary failed (%s).", type(error).__name__)
            self.incomplete = True
            return {"summary": "Error getting answer from openai", **nothing}
        return summary
