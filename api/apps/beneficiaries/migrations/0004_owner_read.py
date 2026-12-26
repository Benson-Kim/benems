"""The table owner may read beneficiaries, because helpers and triggers that run with its rights must find them."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import owner_reads_sql

FORWARD_SQL, REVERSE_SQL = owner_reads_sql("beneficiaries_beneficiary", name="table_owner_read")


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor == "postgresql":
        for statement in statements:
            schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0003_row_access_and_guards"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
