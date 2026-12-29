"""Blank the word « None » kept where a decision's record had no value.

The collector wrote ``str(None)`` for a missing field, so « None » showed
among the provisions and descriptors a filter offers. Nothing to restore.
"""

from django.db import migrations

FIELDS = ("result", "standards", "descriptors", "document_html_text")


def blank_none(apps, schema_editor):
    documents = apps.get_model("literev", "Document").objects.using(
        schema_editor.connection.alias
    )
    for field in FIELDS:
        documents.filter(**{field: "None"}).update(**{field: ""})


class Migration(migrations.Migration):

    dependencies = [
        ("literev", "0042_table_choice_unique"),
    ]

    operations = [
        migrations.RunPython(blank_none, migrations.RunPython.noop),
    ]
