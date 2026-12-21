"""Save a project's documents, one per decision.

A decision can be held by two sources: the Geneva Chambre des assurances
sociales' rulings by ``chambre_administrative`` (the court's export) and
``ge_cj_014`` (entscheidsuche.ch), the Chambre constitutionnelle's by
``chambre_administrative`` and ``ge_cj_015``. A project over both would list,
cluster and ask about the decision twice. :class:`ProjectDocuments` saves
the documents index by index, as they are collected, and keeps only the
identity of each (not its text); once every index is saved,
:meth:`ProjectDocuments.finish` deletes the poorer copies of each decision
(:func:`lr_legal.duplicate_groups`, by decision number, or by case number
on the date within the series of one court) and writes the Elasticsearch
scores of the rest. Research merges its results by the same rule
(``lr_research.duplicates``).
"""

from __future__ import annotations

import logging

import joblib

from django.conf import settings
from django.db import transaction

from literev.libs.collectors import MetaData
from literev.libs.geneva_update import document_series
from literev.libs.pipeline import document_row
from literev.libs.sources import source_info
from literev.models import Document, Project
from lr_legal import DecisionRecord, duplicate_groups, identity_keys

logger = logging.getLogger(__name__)


def _richness(document: MetaData) -> int:
    """How much of a decision's description a document holds."""
    return sum(
        bool(value)
        for value in (
            document.document_html_text,
            document.summary,
            document.descriptors,
            document.standards,
            document.result,
            document.language,
            document.decision_date,
        )
    )


def decision_record(source: str, document: MetaData) -> DecisionRecord:
    """What tells ``document`` of ``source`` apart from other decisions.

    Its decision number and case number are ``decision_type`` and
    ``procedure_type`` in a Geneva chamber (``ATAS/1030/2014``,
    ``A/1951/2013``); an entscheidsuche source holds the case number in
    ``decision_type`` and the decision number in ``citation``
    (``ge_cj_014``). A case number counts within the series of the court
    (:func:`~literev.libs.geneva_update.document_series`): the TAPI's
    judgment and the Chambre administrative's ruling in one case on one day
    are two decisions. The canton and level are the source's.
    """
    info = source_info(source)
    return DecisionRecord(
        source=source,
        level=info.level if info else "",
        keys=identity_keys(
            [
                document.citation,
                document.decision_type,
                document.procedure_type,
            ],
            canton=info.canton if info else "",
            decision_date=document.decision_date,
            series=document_series(source, document.chamber),
        ),
        richness=_richness(document),
    )


class ProjectDocuments:
    """A project's documents, saved index by index, one per decision.

    Parameters
    ----------
    project
        The project the documents are saved for.
    """

    def __init__(self, project: Project) -> None:
        self.project = project
        self.scores: dict[int, float] = {}
        self._ids: list[int] = []
        self._records: list[DecisionRecord] = []

    def save(self, source: str, documents: list[MetaData]) -> None:
        """Save the documents collected from the index ``source``.

        One insert for the page; when it fails, each document is saved on
        its own and the ones that fail are skipped.
        """
        if not documents:
            return
        rows = [document_row(self.project, document) for document in documents]
        try:
            with transaction.atomic():
                created = Document.objects.bulk_create(rows)
            saved = list(zip(created, documents))
        except Exception as error:
            logger.warning(
                "Project %s: saving %d documents at once failed (%s); "
                "saving them one by one.",
                self.project.id,
                len(rows),
                type(error).__name__,
            )
            saved = []
            for document in documents:
                try:
                    with transaction.atomic():
                        row = document_row(self.project, document)
                        row.save()
                except Exception as error:
                    logger.error(
                        "Failed to save document ID: %s (%s)",
                        document.doc_id,
                        type(error).__name__,
                    )
                    continue
                saved.append((row, document))
        for row, document in saved:
            self.scores[row.pk] = document.es_score
            self._ids.append(row.pk)
            self._records.append(decision_record(source, document))

    @property
    def count(self) -> int:
        """How many documents are saved."""
        return len(self._ids)

    def finish(self) -> int:
        """Delete the poorer copies of each decision, write the scores.

        Returns
        -------
        int
            How many documents were deleted: copies of a decision another
            index holds with more of its description (HTML, summary,
            descriptors, provisions, outcome, language, date).
        """
        removed = [
            self._ids[index]
            for group in duplicate_groups(self._records)
            for index in group[1:]
        ]
        if removed:
            Document.objects.filter(id__in=removed).delete()
            for document_id in removed:
                self.scores.pop(document_id, None)
            logger.info(
                "Project %s: %d documents held by two sources removed.",
                self.project.id,
                len(removed),
            )
        if not Project.objects.filter(pk=self.project.pk).exists():
            # Deleted while its documents were collected: no score file.
            return len(removed)
        joblib.dump(
            self.scores,
            settings.ARTICLE_DATA / f"es_scores_project_{self.project.id}.pkl",
        )
        return len(removed)
