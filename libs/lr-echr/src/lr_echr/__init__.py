"""European Court of Human Rights case law from HUDOC.

Framework-free building blocks for importing judgments and decisions of the
ECtHR (and of the former European Commission of Human Rights) into the app's
``echr`` case-law index:

- :mod:`lr_echr.query` builds HUDOC search queries;
- :mod:`lr_echr.scope` lists the searches of an import scope (every case
  against Switzerland and the Court's leading case law against any State);
- :mod:`lr_echr.client` pages through results and fetches document text
  politely (throttling, retries with backoff, timeouts);
- :mod:`lr_echr.text` turns HUDOC HTML, and the OCR layer of scanned
  documents, into clean plain text;
- :mod:`lr_echr.citation` writes case names and citations as lawyers do;
- :mod:`lr_echr.mapping` builds the Elasticsearch document;
- :mod:`lr_echr.twins` keeps one document when HUDOC files the same text
  under two entries (bilingual scans of old Commission decisions).
"""

from lr_echr.citation import (
    COMMISSION_NAMES,
    COURT_NAMES,
    CaseName,
    article_label,
    case_name,
    format_application_numbers,
    format_citation,
    format_date,
    respondent_name,
    title_case_name,
)
from lr_echr.client import (
    DocumentText,
    HudocClient,
    HudocError,
    HudocUnavailable,
)
from lr_echr.mapping import CREDIT, SOURCE_KEY, map_record
from lr_echr.query import (
    COLLECTIONS,
    HUDOC_PDF_URL,
    HUDOC_RESULTS_URL,
    HUDOC_TEXT_URL,
    IMPORTANCE_LEVELS,
    LANGUAGE_CODES,
    HudocQuery,
    build_params,
    build_query,
)
from lr_echr.records import HudocRecord
from lr_echr.scope import ScopePart, leading_scope
from lr_echr.text import html_to_text, pdf_to_text
from lr_echr.twins import Candidate, resolve_twins

__all__ = [
    "COLLECTIONS",
    "COMMISSION_NAMES",
    "COURT_NAMES",
    "CREDIT",
    "HUDOC_PDF_URL",
    "HUDOC_RESULTS_URL",
    "HUDOC_TEXT_URL",
    "IMPORTANCE_LEVELS",
    "LANGUAGE_CODES",
    "SOURCE_KEY",
    "Candidate",
    "CaseName",
    "DocumentText",
    "HudocClient",
    "HudocError",
    "HudocQuery",
    "HudocRecord",
    "HudocUnavailable",
    "ScopePart",
    "article_label",
    "build_params",
    "build_query",
    "case_name",
    "format_application_numbers",
    "format_citation",
    "format_date",
    "html_to_text",
    "leading_scope",
    "map_record",
    "pdf_to_text",
    "resolve_twins",
    "respondent_name",
    "title_case_name",
]
