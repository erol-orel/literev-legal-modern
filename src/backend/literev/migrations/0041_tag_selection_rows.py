"""Tie the open selections to their iteration, and drop duplicate rows.

Rows written before ``TableChoice.iteration`` do not say which iteration they
are the working copy of. Each user's rows of a project are tied to the user's
iteration listing the same decisions with the same ones kept (the newest one),
and their refusals (« non »), held by the rows only until now, are saved in
it. Rows matching no iteration (the decisions chosen for a question) stay as
they are.

A selection opened twice at once has two rows per decision: the newest one
with a verdict is kept, else the newest one.
"""

from django.db import migrations
from django.db.models import Case, F, Value, When, Window
from django.db.models.functions import RowNumber


def drop_duplicates(apps, schema_editor):
    choices = apps.get_model("literev", "TableChoice").objects.using(
        schema_editor.connection.alias
    )
    extra = list(
        choices.filter(user__isnull=False)
        .annotate(
            undecided=Case(
                When(is_check__isnull=True, then=Value(1)), default=Value(0)
            ),
            rank=Window(
                RowNumber(),
                partition_by=[F("user_id"), F("project_id"), F("document_id")],
                order_by=[F("undecided").asc(), F("id").desc()],
            ),
        )
        .filter(rank__gt=1)
        .values_list("pk", flat=True)
    )
    for start in range(0, len(extra), 5000):
        choices.filter(pk__in=extra[start : start + 5000]).delete()


def tie_to_iterations(apps, schema_editor):
    alias = schema_editor.connection.alias
    choices = apps.get_model("literev", "TableChoice").objects.using(alias)
    iterations = apps.get_model("literev", "RefinementIteration").objects.using(
        alias
    )
    selections = (
        choices.filter(user__isnull=False)
        .order_by("user_id", "project_id")
        .values_list("user_id", "project_id")
        .distinct()
    )
    for user_id, project_id in list(selections):
        rows = choices.filter(user_id=user_id, project_id=project_id)
        verdicts = dict(rows.values_list("document_id", "is_check"))
        kept = {pk for pk, verdict in verdicts.items() if verdict is True}
        for iteration in (
            iterations.filter(
                refinement__owner_id=user_id,
                refinement__project_id=project_id,
            )
            .order_by("-id")
            .iterator()
        ):
            if (
                set(iteration.result_documents_ids) != verdicts.keys()
                or set(iteration.checked_documents_ids) != kept
            ):
                continue
            iteration.refused_documents_ids = sorted(
                pk for pk, verdict in verdicts.items() if verdict is False
            )
            iteration.save(update_fields=["refused_documents_ids"])
            rows.update(iteration=iteration)
            break


class Migration(migrations.Migration):

    dependencies = [
        ("literev", "0040_selection_iteration"),
    ]

    operations = [
        migrations.RunPython(drop_duplicates, migrations.RunPython.noop),
        migrations.RunPython(tie_to_iterations, migrations.RunPython.noop),
    ]
