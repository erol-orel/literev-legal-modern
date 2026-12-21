"""A decision's list of provisions is stored whatever its length."""

from __future__ import annotations

from typing import Any

import pytest

from literev.libs.collectors import MetaData
from literev.libs.pipeline import document_row
from literev.models import Document


@pytest.mark.django_db
def test_a_long_list_of_provisions_is_stored_whole(project: Any) -> None:
    # Geneva ``normes`` can list dozens of provisions; at 512 characters the
    # column used to fail the whole project with a DataError.
    standards = "; ".join(f"art. {n} al. 1 let. a CPC" for n in range(120))
    assert len(standards) > 2000
    metadata = MetaData(
        doc_id="ACJC-1",
        chamber="acjc",
        document_text="Texte.",
        document_html_text="",
        procedure_type="",
        decision_type="ACJC/1/2024",
        decision_date="2024-01-15",
        descriptors="",
        summary="",
        standards=standards,
        result="",
        es_score=1.0,
        record_key="ACJC-1",
    )

    row = document_row(project, metadata)
    row.save()
    document = Document.objects.get(id=row.pk)

    assert document.standards == standards
