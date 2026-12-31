"""Answers in three parts: the Geneva chambers and the ATF.

A project over one of these sources gets, for each decision read whole, its
facts, the court's reasoning and the outcome, in the decision's language with
the JSON keys in French, and with them the rules the court applied and the
sentences the answer rests on, both checked against the text. One call then
writes the summary, its key elements and the articles applied, with the
decisions each rests on.
"""

from __future__ import annotations

import json
import logging
import re

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from literev.libs.geneva_update import GENEVA_CHAMBER_SOURCES
from literev.libs.openai_chat import chat_model_request
from literev.libs.openai_client import openai_client
from literev.libs.rag_answers import (
    Answer,
    QuestionRun,
    answer_cache_key,
    cached_answer,
    faithfulness,
    read_decision,
)
from literev.models import Document, ProjectDocumentRAG
from lr_preprocessing import detect_language
from lr_rag import flatten_and_sanitize, sanitize_replace

logger = logging.getLogger(__name__)

# The sources whose decisions answer in three parts.
THREE_PART_SOURCES = frozenset({*GENEVA_CHAMBER_SOURCES, "atf"})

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

Ajoute à l'objet JSON deux clés :
- "Règles appliquées" : une LISTE de chaînes, une par disposition légale que la juridiction énonce ou applique et qui est utile à la question, sous la forme « art. X LOI : ce que la décision en dit » ;
- "Passages déterminants" : une LISTE de 3 à 6 phrases du contexte, copiées mot à mot, qui fondent la réponse.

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
RULES = "Règles appliquées"
PASSAGES = "Passages déterminants"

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


def answer_part(answer: str, part: tuple[str, ...]) -> str:
    """One part of a stored answer, under any of its names."""
    block = json.loads(answer)
    return next((str(block[name]) for name in part if block.get(name)), "")


def _texts(value: Any) -> list[str]:
    """The non-empty texts of a list the model wrote."""
    listed = value if isinstance(value, list) else [value]
    return [" ".join(t.split()) for t in listed if isinstance(t, str) and t]


def quoted(passages: Any, text: str) -> list[str]:
    """The passages copied word for word from ``text``."""
    plain = " ".join(text.split())
    return [passage for passage in _texts(passages) if passage in plain]


def cited_rules(rules: Any, text: str) -> list[str]:
    """The rules whose article number is in ``text``."""
    kept = []
    for rule in _texts(rules):
        number = re.search(r"\d+[a-z]*", rule, re.IGNORECASE)
        if number and re.search(
            rf"(?<!\w){number[0]}(?!\w)", text, re.IGNORECASE
        ):
            kept.append(rule)
    return kept


def answer_in_parts(question: str, document: Document) -> Answer:
    """One decision's answer in three parts, and its score. Reads no
    database: it runs in a thread."""
    text = (document.raw_document_text or "").strip()
    empty = json.dumps({part[0]: "" for part in PARTS}, ensure_ascii=False)
    if not text:
        return Answer(empty, context={})

    def ask() -> Answer:
        try:
            context = read_decision(question, text)
            read = "\n\n".join(context)
            reply = json.loads(
                _json_reply(
                    section_system_prompt(
                        STRICT_GUARD.format(date=_now()), read
                    ),
                    ANSWER_PROMPT.format(question=question, context=read),
                    temperature=0.1,
                )
            )
            found = {
                "Majeure": cited_rules(reply.pop(RULES, []), text),
                "Passages": quoted(reply.pop(PASSAGES, []), text),
            }
            answer = flatten_and_sanitize(reply)
            parts = [t for part in PARTS if (t := answer_part(answer, part))]
        except Exception as error:
            logger.warning(
                "Answering doc %s failed (%s).",
                document.pk,
                type(error).__name__,
            )
            return Answer(empty, context={}, failed=True)
        return Answer(
            answer,
            context=sanitize_replace(found),
            score=(
                faithfulness(question, "\n".join(parts), context)
                if parts
                else None
            ),
            valid=bool(parts),
        )

    return cached_answer(answer_cache_key(question, document.pk, "parts"), ask)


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


class ThreePartRun(QuestionRun):
    """The question to decisions of one of :data:`THREE_PART_SOURCES`."""

    def run(self, max_answers: int | None = None) -> None:
        """Ask and summarise; only the best ``max_answers`` decisions when
        given."""
        rows = self.ask(
            self.documents(best_first=max_answers is not None)[:max_answers],
            lambda document: answer_in_parts(self.query, document),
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
