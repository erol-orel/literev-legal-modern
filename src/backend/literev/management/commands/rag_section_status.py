"""Report which sources drive the section-based RAG pipeline.

A source uses the high-quality section pipeline (structured multi-section
answers + rich table summary) only when its Elasticsearch ``<source>_sections``
index exists and is non-empty; otherwise it silently falls back to the generic
pipeline (thinner answers/summaries). This command makes that state visible so
a "the answers look worse than production" report can be diagnosed at a glance.

    python manage.py rag_section_status
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from literev.libs.es_section_retrieval import (
    has_section_index,
    section_index_count,
)
from literev.libs.geneva_update import GENEVA_CHAMBER_SOURCES
from literev.libs.search import SECTION_SOURCES
from literev.libs.sources import SOURCES
from lr_search import section_index_name


class Command(BaseCommand):
    help = (
        "Show which sources have a usable Elasticsearch <source>_sections "
        "index (section RAG) versus falling back to the generic RAG pipeline."
    )

    def handle(self, *args: object, **options: object) -> None:
        """Write each section source's chunk count and pipeline.

        Parameters
        ----------
        *args
            Unused.
        **options
            Unused.
        """
        degraded_chambers = []
        for source in sorted(SECTION_SOURCES):
            usable = has_section_index(source)
            count: object
            try:
                count = section_index_count(source)
            except Exception as exc:
                count = f"n/a ({type(exc).__name__})"

            pipeline = "SECTION (full)" if usable else "generic (fallback)"
            line = (
                f"  {section_index_name(source):36} count={count!s:>10}  "
                f"-> {pipeline}"
            )
            if usable:
                self.stdout.write(self.style.SUCCESS(line))
            else:
                self.stdout.write(self.style.WARNING(line))
                if source in GENEVA_CHAMBER_SOURCES:
                    degraded_chambers.append(source)

        generic_by_design = sorted(
            source.key for source in SOURCES if not source.section_rag
        )
        if generic_by_design:
            self.stdout.write(
                "  Generic pipeline by design (no section embeddings): "
                + ", ".join(generic_by_design)
            )

        self.stdout.write("")
        if degraded_chambers:
            self.stdout.write(
                self.style.ERROR(
                    "Geneva chambers on the generic fallback (thinner answers): "
                    + ", ".join(degraded_chambers)
                    + ". Restore their <source>_sections indexes for "
                    "production-quality answers."
                )
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    "All Geneva chambers use the full section pipeline."
                )
            )
