"""The section-RAG answer: prompt and one model call per decision.

The section worker (:func:`literev.libs.rag_pdf.get_answer_document_worker`)
reads a decision's section chunks from Elasticsearch
(:mod:`literev.libs.es_section_retrieval`) and asks :func:`llm_answer` for the
answer, written in the decision's language with the JSON keys in French.
"""

from datetime import datetime
from typing import cast
from zoneinfo import ZoneInfo

from literev.libs.openai_chat import chat_model_request
from literev.libs.openai_client import openai_client

# Chunks kept per section when a decision is cut from its own text.
N_TOP_CHUNKS = 8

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
