"""Tests for saving a project's documents, one per decision."""

from __future__ import annotations

from pathlib import Path

import joblib
import pytest

from django.test import override_settings

from literev.libs.collectors import MetaData
from literev.libs.project_documents import ProjectDocuments, decision_record
from literev.models import Document, Project
from lr_legal import duplicate_groups


def metadata(
    doc_id: str,
    *,
    decision_type: str,
    procedure_type: str,
    decision_date: str | None = "2014-09-29",
    chamber: str = "",
    html: str = "",
    result: str = "",
    language: str = "",
    es_score: float = 1.0,
    citation: str = "",
) -> MetaData:
    return MetaData(
        doc_id=doc_id,
        chamber=chamber,
        document_text=f"Texte de la décision {doc_id}.",
        document_html_text=html,
        procedure_type=procedure_type,
        decision_type=decision_type,
        decision_date=decision_date,
        descriptors="ASSURANCE-INVALIDITÉ",
        summary="",
        standards="LAI.17",
        result=result,
        es_score=es_score,
        record_key=doc_id,
        language=language,
        citation=citation,
    )


# chambre_administrative's record of a ruling of the Chambre des assurances
# sociales (export shape) and ge_cj_014's (entscheidsuche shape: the case
# number in decision_type, the registry label in procedure_type, the
# decision number of the header in citation; without one, the case number).
EXPORT = metadata(
    "3201468",
    decision_type="ATAS/1030/2014",
    procedure_type="A/1951/2013",
    chamber="atas",
    html="<html>…</html>",
    result="REJETE",
)
UPSTREAM = metadata(
    "GE_CJ_014_A-1951-2013_2014-09-29",
    decision_type="A/1951/2013",
    procedure_type="Genève — Chambre des assurances sociales",
    chamber="ge_cj_014",
    language="fr",
    es_score=7.5,
    citation="ATAS/1030/2014",
)
OTHER_DAY = metadata(
    "GE_CJ_014_A-1951-2013_2014-12-01",
    decision_type="A/1951/2013",
    procedure_type="Genève — Chambre des assurances sociales",
    decision_date="2014-12-01",
    chamber="ge_cj_014",
    citation="A/1951/2013",
)


def test_decision_records_use_the_sources_canton_and_level() -> None:
    record = decision_record("chambre_administrative", EXPORT)
    assert record.level == "cantonal"
    assert record.keys == {
        "GE|no|ATAS/1030/2014",
        "GE|case|ATAS|a/1951/2013|2014-09-29",
    }
    # The decision number is read from the citation.
    assert decision_record("ge_cj_014", UPSTREAM).keys == record.keys
    # Without one, the case number counts in the source's series.
    assert decision_record("ge_cj_014", OTHER_DAY).keys == {
        "GE|case|ATAS|a/1951/2013|2014-12-01"
    }
    # A source without a known series: by decision number only.
    assert decision_record("unknown_index", OTHER_DAY).keys == frozenset()


@pytest.mark.parametrize(
    ("lower", "lower_source", "appeal", "appeal_source"),
    [
        # The TAPI's judgment (with or without its number) and the Chambre
        # administrative's ruling in the same case on the same day.
        (
            metadata(
                "GE_TAPI_A-1963-2025_2025-06-10",
                decision_type="A/1963/2025",
                procedure_type="Genève — Tribunal administratif de première "
                "instance",
                decision_date="2025-06-10",
                citation="JTAPI/500/2025",
            ),
            "ge_tapi",
            metadata(
                "3300001",
                decision_type="ATA/600/2025",
                procedure_type="A/1963/2025",
                decision_date="2025-06-10",
                chamber="ata",
            ),
            "chambre_administrative",
        ),
        (
            metadata(
                "GE_TAPI_A-1963-2025_2025-06-10",
                decision_type="A/1963/2025",
                procedure_type="Genève — Tribunal administratif de première "
                "instance",
                decision_date="2025-06-10",
                citation="A/1963/2025",
            ),
            "ge_tapi",
            metadata(
                "3300001",
                decision_type="ATA/600/2025",
                procedure_type="A/1963/2025",
                decision_date="2025-06-10",
                chamber="ata",
            ),
            "chambre_administrative",
        ),
        # The Tribunal pénal's judgment and the Chambre pénale de recours'
        # ruling in one P/ case on one day.
        (
            metadata(
                "GE_TP_P-12938-2025_2026-05-04",
                decision_type="P/12938/2025",
                procedure_type="Genève — Tribunal pénal",
                decision_date="2026-05-04",
                citation="P/12938/2025",
            ),
            "ge_tp",
            metadata(
                "3300002",
                decision_type="ACPR/100/2025",
                procedure_type="P/12938/2025",
                decision_date="2026-05-04",
                chamber="pcpr",
            ),
            "chambre_penale",
        ),
    ],
)
def test_two_instances_of_one_case_on_one_day_are_kept(
    lower: MetaData, lower_source: str, appeal: MetaData, appeal_source: str
) -> None:
    records = [
        decision_record(appeal_source, appeal),
        decision_record(lower_source, lower),
    ]
    assert duplicate_groups(records) == []


@pytest.mark.django_db
def test_the_richer_copy_is_kept_and_the_scores_written(
    project: Project, tmp_path: Path
) -> None:
    with override_settings(ARTICLE_DATA=tmp_path):
        saved = ProjectDocuments(project)
        saved.save("ge_cj_014", [UPSTREAM, OTHER_DAY])
        saved.save("chambre_administrative", [EXPORT])
        assert saved.finish() == 1
        scores = joblib.load(tmp_path / f"es_scores_project_{project.id}.pkl")
    kept = Document.objects.filter(project=project)
    assert sorted(kept.values_list("record_key", flat=True)) == [
        "3201468",
        "GE_CJ_014_A-1951-2013_2014-12-01",
    ]
    # The scores of every index, not only of the last one saved.
    assert sorted(scores.values()) == [1.0, 1.0]
    assert set(scores) == set(kept.values_list("id", flat=True))


@pytest.mark.django_db
def test_nothing_is_removed_within_one_source(
    project: Project, tmp_path: Path
) -> None:
    twin = metadata(
        "3201469",
        decision_type="ATAS/1030/2014",
        procedure_type="A/1951/2013",
        chamber="atas",
    )
    with override_settings(ARTICLE_DATA=tmp_path):
        saved = ProjectDocuments(project)
        saved.save("chambre_administrative", [EXPORT, twin])
        assert saved.finish() == 0
    assert Document.objects.filter(project=project).count() == 2
