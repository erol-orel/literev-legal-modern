"""Render a research memo (``LegalResearch.result``) as a Word (.docx) file.

Free of Django imports, like ``libs.report_docx`` whose document setup and
text helpers it reuses; ``python-docx`` is only imported (lazily) by
``report_docx.new_memo_document``. The memo schema is the one in
docs/legal-research.md; every field is optional here, so a partial memo still
renders.

The memo is rendered in its own language (French, German or Italian
headings) and in reading order: question, short answer, facts, issues, legal
bases with their text, case law grouped by court level with quotes, amounts,
arguments, procedure, court preparation, risks, follow-up questions,
verification summary and disclaimer. Inline ``[L1]`` / ``[S1]`` markers become
the cited article or decision (``[Art. 429 CPP]``, ``[6B_1234/2020]``) so the
memo reads on paper; Markdown bullets, numbered lists and bold/italic are kept.
"""

from __future__ import annotations

import re
import unicodedata

from datetime import datetime
from typing import Any, Callable, Iterable

from literev.libs.report_docx import (
    as_text,
    document_bytes,
    new_memo_document,
)
from literev.libs.text_cleaning import clean_json, clean_text

LEVELS: tuple[str, ...] = ("federal", "cantonal", "international")

LABELS: dict[str, dict[str, str]] = {
    "fr": {
        "app": "LiteRev — Recherche juridique",
        "date": "Établi le",
        "sep": " : ",
        "question": "Question",
        "short_answer": "Réponse courte",
        "facts": "Faits",
        "assumptions": "Hypothèses",
        "missing_facts": "Faits à établir",
        "issues": "Questions juridiques",
        "conclusion": "Conclusion",
        "confidence": "Degré de confiance",
        "high": "élevé",
        "medium": "moyen",
        "low": "faible",
        "sources": "Sources",
        "legal_bases": "Bases légales",
        "relevance": "Pertinence",
        "case_law": "Jurisprudence",
        "federal": "Tribunaux fédéraux",
        "cantonal": "Tribunaux cantonaux",
        "international": "Juridictions internationales",
        "other": "Autres décisions",
        "holding": "Décision",
        "pinpoint": "Passage",
        "quote_unverified": "citation non retrouvée dans le texte",
        "amounts": "Montants",
        "item": "Poste",
        "value": "Montant",
        "per_day": "par jour",
        "arguments": "Arguments",
        "for": "En faveur",
        "against": "En défaveur",
        "procedure": "Procédure et délais",
        "deadline": "Délai",
        "court_preparation": "Préparation de l'audience",
        "checklist": "Liste de contrôle",
        "evidence": "Pièces à réunir",
        "client_questions": "Questions au client",
        "pleading_outline": "Plan de plaidoirie",
        "risks": "Risques",
        "follow_up": "Questions complémentaires",
        "verification": "Vérification",
        "citations_verified": "Références vérifiées",
        "quotes_verified": "Citations retrouvées dans les décisions",
        "unsupported": "Affirmations sans source",
        "warnings": "Avertissements",
        "disclaimer": (
            "Document de travail généré automatiquement à partir des sources "
            "citées ; à vérifier avant tout usage professionnel."
        ),
    },
    "de": {
        "app": "LiteRev — Rechtsrecherche",
        "date": "Erstellt am",
        "sep": ": ",
        "question": "Frage",
        "short_answer": "Kurzantwort",
        "facts": "Sachverhalt",
        "assumptions": "Annahmen",
        "missing_facts": "Abzuklärende Tatsachen",
        "issues": "Rechtsfragen",
        "conclusion": "Ergebnis",
        "confidence": "Verlässlichkeit",
        "high": "hoch",
        "medium": "mittel",
        "low": "gering",
        "sources": "Quellen",
        "legal_bases": "Rechtsgrundlagen",
        "relevance": "Bedeutung",
        "case_law": "Rechtsprechung",
        "federal": "Bundesgerichte",
        "cantonal": "Kantonale Gerichte",
        "international": "Internationale Gerichte",
        "other": "Weitere Entscheide",
        "holding": "Entscheid",
        "pinpoint": "Fundstelle",
        "quote_unverified": "Zitat im Text nicht gefunden",
        "amounts": "Beträge",
        "item": "Position",
        "value": "Betrag",
        "per_day": "pro Tag",
        "arguments": "Argumente",
        "for": "Dafür",
        "against": "Dagegen",
        "procedure": "Verfahren und Fristen",
        "deadline": "Frist",
        "court_preparation": "Vorbereitung der Verhandlung",
        "checklist": "Checkliste",
        "evidence": "Zu beschaffende Beweismittel",
        "client_questions": "Fragen an die Klientschaft",
        "pleading_outline": "Gliederung des Plädoyers",
        "risks": "Risiken",
        "follow_up": "Weiterführende Fragen",
        "verification": "Überprüfung",
        "citations_verified": "Überprüfte Verweise",
        "quotes_verified": "In den Entscheiden gefundene Zitate",
        "unsupported": "Aussagen ohne Quelle",
        "warnings": "Hinweise",
        "disclaimer": (
            "Automatisch aus den zitierten Quellen erstelltes "
            "Arbeitsdokument; vor jeder beruflichen Verwendung zu prüfen."
        ),
    },
    "it": {
        "app": "LiteRev — Ricerca giuridica",
        "date": "Redatto il",
        "sep": ": ",
        "question": "Domanda",
        "short_answer": "Risposta breve",
        "facts": "Fatti",
        "assumptions": "Ipotesi",
        "missing_facts": "Fatti da accertare",
        "issues": "Questioni giuridiche",
        "conclusion": "Conclusione",
        "confidence": "Grado di affidabilità",
        "high": "elevato",
        "medium": "medio",
        "low": "basso",
        "sources": "Fonti",
        "legal_bases": "Basi legali",
        "relevance": "Pertinenza",
        "case_law": "Giurisprudenza",
        "federal": "Tribunali federali",
        "cantonal": "Tribunali cantonali",
        "international": "Tribunali internazionali",
        "other": "Altre decisioni",
        "holding": "Decisione",
        "pinpoint": "Passaggio",
        "quote_unverified": "citazione non ritrovata nel testo",
        "amounts": "Importi",
        "item": "Voce",
        "value": "Importo",
        "per_day": "al giorno",
        "arguments": "Argomenti",
        "for": "A favore",
        "against": "Contro",
        "procedure": "Procedura e termini",
        "deadline": "Termine",
        "court_preparation": "Preparazione dell'udienza",
        "checklist": "Lista di controllo",
        "evidence": "Prove da raccogliere",
        "client_questions": "Domande al cliente",
        "pleading_outline": "Schema dell'arringa",
        "risks": "Rischi",
        "follow_up": "Domande di approfondimento",
        "verification": "Verifica",
        "citations_verified": "Riferimenti verificati",
        "quotes_verified": "Citazioni ritrovate nelle decisioni",
        "unsupported": "Affermazioni senza fonte",
        "warnings": "Avvertenze",
        "disclaimer": (
            "Documento di lavoro generato automaticamente dalle fonti "
            "citate; da verificare prima di ogni uso professionale."
        ),
    },
}

_MARKER = re.compile(r"\[([LS]\d+(?:\s*[,;]\s*[LS]\d+)*)\]")
_MARKER_ID = re.compile(r"[LS]\d+")
_BULLET = re.compile(r"^\s*[-*+•]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")
_HEADING = re.compile(r"^\s*#{1,6}\s+(.*)$")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_CODE = re.compile(r"`([^`]+)`")
_EMPHASIS = re.compile(r"(\*\*[^*]+?\*\*|\*[^*\s](?:[^*]*?[^*\s])?\*)")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")

Cite = Callable[[str], str]


def _labels(language: Any) -> dict[str, str]:
    return LABELS.get(as_text(language).lower()[:2], LABELS["fr"])


def _dicts(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [text for text in (as_text(item) for item in value) if text]


def _swiss_date(value: Any) -> str:
    text = as_text(value)
    match = _ISO_DATE.match(text)
    if not match:
        return text
    year, month, day = match.groups()
    return f"{day}.{month}.{year}"


def citation_labels(memo: dict[str, Any]) -> dict[str, str]:
    """Map memo ids (``L1``, ``S1``) to how a lawyer cites them."""
    labels: dict[str, str] = {}
    for base in _dicts(memo.get("legal_bases")):
        key = as_text(base.get("id"))
        if key:
            label = as_text(base.get("label")) or " ".join(
                part
                for part in (
                    f"art. {as_text(base.get('article'))}"
                    if as_text(base.get("article"))
                    else "",
                    as_text(base.get("act")),
                )
                if part
            )
            labels[key] = label or key
    for decision in _dicts(memo.get("case_law")):
        key = as_text(decision.get("id"))
        if key:
            labels[key] = (
                as_text(decision.get("citation"))
                or as_text(decision.get("record_key"))
                or key
            )
    return labels


def _citation_resolver(memo: dict[str, Any]) -> Cite:
    labels = citation_labels(memo)

    def resolve(text: str) -> str:
        def replace(match: re.Match[str]) -> str:
            ids = _MARKER_ID.findall(match.group(1))
            return "[" + "; ".join(labels.get(i, i) for i in ids) + "]"

        return _MARKER.sub(replace, text)

    return resolve


def _cited(ids: Any, labels: dict[str, str]) -> str:
    return "; ".join(labels.get(i, i) for i in _strings(ids))


def _add_inline(paragraph: Any, text: str) -> None:
    """Add ``text`` to ``paragraph`` keeping **bold** and *italic*."""
    text = _CODE.sub(r"\1", _LINK.sub(r"\1 (\2)", text))
    for part in _EMPHASIS.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            paragraph.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            paragraph.add_run(part[1:-1]).italic = True
        else:
            paragraph.add_run(part)


def _add_numbered(document: Any, number: int, text: str) -> Any:
    """Add a numbered list item with an explicit ``1.`` prefix.

    Word's ``List Number`` style shares one counter across the whole
    document, so separate lists would continue each other's numbering.
    """
    paragraph = document.add_paragraph(style="List")
    paragraph.add_run(f"{number}. ")
    _add_inline(paragraph, text)
    return paragraph


def _add_markdown(document: Any, text: Any, cite: Cite) -> None:
    """Render a Markdown text field: paragraphs, lists and emphasis."""
    lines: list[str] = []

    def flush() -> None:
        if lines:
            _add_inline(document.add_paragraph(), " ".join(lines))
            lines.clear()

    for raw in cite(as_text(text)).splitlines():
        if not raw.strip():
            flush()
            continue
        bullet = _BULLET.match(raw)
        numbered = _NUMBERED.match(raw)
        heading = _HEADING.match(raw)
        if bullet:
            flush()
            _add_inline(
                document.add_paragraph(style="List Bullet"),
                bullet.group(1).strip(),
            )
        elif numbered:
            flush()
            _add_numbered(
                document, int(numbered.group(1)), numbered.group(2).strip()
            )
        elif heading:
            flush()
            document.add_paragraph().add_run(
                heading.group(1).strip()
            ).bold = True
        else:
            lines.append(raw.strip())
    flush()


def _add_labelled(
    document: Any, label: str, text: str, labels: dict[str, str], cite: Cite
) -> None:
    if not text:
        return
    paragraph = document.add_paragraph()
    paragraph.add_run(f"{label}{labels['sep']}").bold = True
    _add_inline(paragraph, cite(text))


def _add_bullets(document: Any, items: Iterable[str], cite: Cite) -> None:
    for item in items:
        _add_inline(document.add_paragraph(style="List Bullet"), cite(item))


def _add_heading(document: Any, text: str, level: int, color: Any) -> None:
    heading = document.add_heading(text, level=level)
    for run in heading.runs:
        run.font.color.rgb = color


def _format_number(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return as_text(value)
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", "'")
    return f"{value:,.2f}".replace(",", "'")


def format_amount(item: dict[str, Any], labels: dict[str, str]) -> str:
    """``CHF 200 par jour — tort moral ...`` for one awarded amount."""
    number = _format_number(item.get("amount"))
    unit = as_text(item.get("unit"))
    if unit == "percent":
        value = f"{number} %"
    else:
        value = " ".join(
            part for part in (as_text(item.get("currency")), number) if part
        )
        if unit == "per_day":
            value = f"{value} {labels['per_day']}"
    context = as_text(item.get("context"))
    return f"{value} — {context}" if context and value else value or context


def _render_facts(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    facts = memo.get("facts")
    if not isinstance(facts, dict):
        return
    summary = as_text(facts.get("summary"))
    assumptions = _strings(facts.get("assumptions"))
    missing = _strings(facts.get("missing_facts"))
    if not (summary or assumptions or missing):
        return
    _add_heading(document, labels["facts"], 1, ctx.color)
    if summary:
        _add_markdown(document, summary, ctx.cite)
    for key, items in (
        ("assumptions", assumptions),
        ("missing_facts", missing),
    ):
        if items:
            document.add_paragraph().add_run(labels[key]).bold = True
            _add_bullets(document, items, ctx.cite)


def _render_issues(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    issues = _dicts(memo.get("issues"))
    if not issues:
        return
    _add_heading(document, labels["issues"], 1, ctx.color)
    for index, issue in enumerate(issues, start=1):
        question = as_text(issue.get("question")) or f"{index}."
        _add_heading(document, question, 2, ctx.color)
        _add_markdown(document, issue.get("analysis"), ctx.cite)
        _add_labelled(
            document,
            labels["conclusion"],
            as_text(issue.get("conclusion")),
            labels,
            ctx.cite,
        )
        confidence = as_text(issue.get("confidence")).lower()
        _add_labelled(
            document,
            labels["confidence"],
            labels.get(confidence, confidence),
            labels,
            ctx.cite,
        )
        _add_labelled(
            document,
            labels["sources"],
            _cited(issue.get("citations"), ctx.ids),
            labels,
            ctx.cite,
        )


def _render_legal_bases(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    bases = _dicts(memo.get("legal_bases"))
    if not bases:
        return
    _add_heading(document, labels["legal_bases"], 1, ctx.color)
    for base in bases:
        label = ctx.ids.get(as_text(base.get("id"))) or as_text(
            base.get("label")
        )
        heading = as_text(base.get("heading"))
        title = " — ".join(part for part in (label, heading) if part)
        _add_heading(document, title or labels["legal_bases"], 2, ctx.color)
        for line in as_text(base.get("text")).splitlines():
            if line.strip():
                document.add_paragraph(line.strip(), style="Quote")
        _add_labelled(
            document,
            labels["relevance"],
            as_text(base.get("relevance")),
            labels,
            ctx.cite,
        )
        url = as_text(base.get("url"))
        if url:
            document.add_paragraph(url)


def _render_decision(
    document: Any,
    decision: dict[str, Any],
    labels: dict[str, str],
    ctx: _Context,
) -> None:
    citation = as_text(decision.get("citation")) or as_text(
        decision.get("record_key")
    )
    where = ", ".join(
        part
        for part in (
            as_text(decision.get("court")),
            _swiss_date(decision.get("decision_date")),
        )
        if part
    )
    _add_heading(
        document,
        " — ".join(part for part in (citation, where) if part) or "—",
        3,
        ctx.color,
    )
    _add_labelled(
        document,
        labels["holding"],
        as_text(decision.get("holding")),
        labels,
        ctx.cite,
    )
    _add_labelled(
        document,
        labels["relevance"],
        as_text(decision.get("relevance")),
        labels,
        ctx.cite,
    )
    quote = as_text(decision.get("quote"))
    pinpoint = as_text(decision.get("pinpoint"))
    if quote:
        paragraph = document.add_paragraph(style="Intense Quote")
        paragraph.add_run(f"« {quote} »")
        if pinpoint:
            paragraph.add_run(f" ({pinpoint})")
        if decision.get("quote_verified") is False:
            paragraph.add_run(f" [{labels['quote_unverified']}]").italic = True
    elif pinpoint:
        _add_labelled(document, labels["pinpoint"], pinpoint, labels, ctx.cite)
    amounts = [
        format_amount(item, labels) for item in _dicts(decision.get("amounts"))
    ]
    _add_bullets(document, [text for text in amounts if text], ctx.cite)
    url = as_text(decision.get("url"))
    if url:
        document.add_paragraph(url)


def _render_case_law(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    decisions = _dicts(memo.get("case_law"))
    if not decisions:
        return
    _add_heading(document, labels["case_law"], 1, ctx.color)
    groups: list[tuple[str, list[dict[str, Any]]]] = [
        (
            labels[level],
            [d for d in decisions if as_text(d.get("level")) == level],
        )
        for level in LEVELS
    ]
    groups.append(
        (
            labels["other"],
            [d for d in decisions if as_text(d.get("level")) not in LEVELS],
        )
    )
    for title, members in groups:
        if not members:
            continue
        _add_heading(document, title, 2, ctx.color)
        for decision in members:
            _render_decision(document, decision, labels, ctx)


def _render_amounts(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    amounts = memo.get("amounts")
    if not isinstance(amounts, dict):
        return
    summary = as_text(amounts.get("summary"))
    items = [
        item
        for item in _dicts(amounts.get("items"))
        if as_text(item.get("label")) or as_text(item.get("value"))
    ]
    if not (summary or items):
        return
    _add_heading(document, labels["amounts"], 1, ctx.color)
    if summary:
        _add_markdown(document, summary, ctx.cite)
    if items:
        table = document.add_table(rows=1, cols=3)
        table.style = "Light Grid Accent 1"
        header = table.rows[0].cells
        header[0].text = labels["item"]
        header[1].text = labels["value"]
        header[2].text = labels["sources"]
        for item in items:
            cells = table.add_row().cells
            cells[0].text = as_text(item.get("label"))
            cells[1].text = as_text(item.get("value"))
            cells[2].text = _cited(item.get("citations"), ctx.ids)


def _render_arguments(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    arguments = memo.get("arguments")
    if not isinstance(arguments, dict):
        return
    sides = [
        (labels[side], _dicts(arguments.get(side)))
        for side in ("for", "against")
    ]
    if not any(items for _, items in sides):
        return
    _add_heading(document, labels["arguments"], 1, ctx.color)
    for title, items in sides:
        if not items:
            continue
        _add_heading(document, title, 2, ctx.color)
        for item in items:
            text = as_text(item.get("text"))
            paragraph = document.add_paragraph(style="List Bullet")
            _add_inline(paragraph, ctx.cite(text))
            cited = _cited(item.get("citations"), ctx.ids)
            if cited and not _MARKER.search(text):
                paragraph.add_run(f" [{cited}]")


def _render_procedure(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    steps = _dicts(memo.get("procedure"))
    if not steps:
        return
    _add_heading(document, labels["procedure"], 1, ctx.color)
    for number, step in enumerate(steps, start=1):
        paragraph = _add_numbered(document, number, "")
        paragraph.add_run(as_text(step.get("step"))).bold = True
        _add_markdown(document, step.get("details"), ctx.cite)
        _add_labelled(
            document,
            labels["deadline"],
            as_text(step.get("deadline")),
            labels,
            ctx.cite,
        )
        _add_labelled(
            document,
            labels["sources"],
            _cited(step.get("citations"), ctx.ids),
            labels,
            ctx.cite,
        )


def _render_preparation(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    preparation = memo.get("court_preparation")
    if not isinstance(preparation, dict):
        return
    keys = ("checklist", "evidence", "client_questions", "pleading_outline")
    lists = [(key, _strings(preparation.get(key))) for key in keys]
    if not any(items for _, items in lists):
        return
    _add_heading(document, labels["court_preparation"], 1, ctx.color)
    for key, items in lists:
        if items:
            _add_heading(document, labels[key], 2, ctx.color)
            _add_bullets(document, items, ctx.cite)


def _render_list_section(
    document: Any, title: str, items: list[str], ctx: _Context
) -> None:
    if items:
        _add_heading(document, title, 1, ctx.color)
        _add_bullets(document, items, ctx.cite)


def _ratio(verification: dict[str, Any], verified: str, total: str) -> str:
    done, count = verification.get(verified), verification.get(total)
    if isinstance(done, int) and isinstance(count, int) and count:
        return f"{done}/{count}"
    return ""


def _render_verification(
    document: Any, memo: dict[str, Any], labels: dict[str, str], ctx: _Context
) -> None:
    verification = memo.get("verification")
    if not isinstance(verification, dict):
        return
    citations = _ratio(verification, "citations_verified", "citations_total")
    quotes = _ratio(verification, "quotes_verified", "quotes_total")
    unsupported = _strings(verification.get("unsupported_statements"))
    warnings = _strings(verification.get("warnings"))
    if not (citations or quotes or unsupported or warnings):
        return
    _add_heading(document, labels["verification"], 1, ctx.color)
    _add_labelled(
        document, labels["citations_verified"], citations, labels, ctx.cite
    )
    _add_labelled(
        document, labels["quotes_verified"], quotes, labels, ctx.cite
    )
    for key, items in (("unsupported", unsupported), ("warnings", warnings)):
        if items:
            document.add_paragraph().add_run(labels[key]).bold = True
            _add_bullets(document, items, ctx.cite)


class _Context:
    def __init__(self, memo: dict[str, Any], color: Any) -> None:
        self.ids = citation_labels(memo)
        self.cite = _citation_resolver(memo)
        self.color = color


def build_research_docx(
    memo: dict[str, Any],
    *,
    question: str = "",
    created_at: datetime | None = None,
) -> bytes:
    """Render ``memo`` into a ``.docx`` file and return its bytes.

    Parameters
    ----------
    memo
        The memo JSON (``LegalResearch.result``).
    question
        The lawyer's question, shown at the top.
    created_at
        When the research was run, shown under the title.
    """
    # Every string written below derives from these two values: clean them
    # once so no control character can reach python-docx.
    memo = clean_json(memo) if isinstance(memo, dict) else {}
    question = clean_text(question or "")
    labels = _labels(memo.get("language"))
    title = as_text(memo.get("title")) or as_text(question) or labels["app"]
    document, color = new_memo_document(title)
    ctx = _Context(memo, color)

    byline = labels["app"]
    if created_at is not None:
        byline = f"{byline} · {labels['date']} {created_at:%d.%m.%Y}"
    document.add_paragraph().add_run(byline).italic = True

    if as_text(question):
        _add_heading(document, labels["question"], 1, color)
        document.add_paragraph(as_text(question))
    if as_text(memo.get("short_answer")):
        _add_heading(document, labels["short_answer"], 1, color)
        _add_markdown(document, memo.get("short_answer"), ctx.cite)

    _render_facts(document, memo, labels, ctx)
    _render_issues(document, memo, labels, ctx)
    _render_legal_bases(document, memo, labels, ctx)
    _render_case_law(document, memo, labels, ctx)
    _render_amounts(document, memo, labels, ctx)
    _render_arguments(document, memo, labels, ctx)
    _render_procedure(document, memo, labels, ctx)
    _render_preparation(document, memo, labels, ctx)
    _render_list_section(
        document, labels["risks"], _strings(memo.get("risks")), ctx
    )
    _render_list_section(
        document,
        labels["follow_up"],
        _strings(memo.get("follow_up_questions")),
        ctx,
    )
    _render_verification(document, memo, labels, ctx)

    disclaimer = as_text(memo.get("disclaimer")) or labels["disclaimer"]
    document.add_paragraph().add_run(disclaimer).italic = True
    return document_bytes(document)


def report_filename(title: str) -> str:
    """A safe ASCII ``.docx`` filename derived from the memo title."""
    ascii_title = (
        unicodedata.normalize("NFKD", title or "")
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")
    return f"{slug[:60].rstrip('-') or 'literev-research'}.docx"
