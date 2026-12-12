"""Legal research engine: from a lawyer's question to a verified memo.

``run_research`` plans the research with the language model, resolves the
statutes, searches the case law in French, German, Italian and English, has
the model read the best decisions, writes the memo and verifies every
citation, quotation and figure against the retrieved sources. It talks to the
outside world only through the ports of ``lr_contracts.research``.
See ``docs/legal-research.md`` and this library's README.
"""

from .intake import key_questions, question_with_facts
from .options import STAGES, ResearchError, ResearchOptions, ResearchPorts
from .pipeline import run_research
from .references import ArticleReference, parse_reference, parse_references

__all__ = [
    "STAGES",
    "ArticleReference",
    "ResearchError",
    "ResearchOptions",
    "ResearchPorts",
    "key_questions",
    "parse_reference",
    "parse_references",
    "question_with_facts",
    "run_research",
]
