"""A guard for append-only tables whose rows are kept for a set time, for later migrations to attach."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import REFUSE_UNLESS_RETENTION_PURGE

FORWARD_SQL, REVERSE_SQL = REFUSE_UNLESS_RETENTION_PURGE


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
        ("platform", "0009_idempotency_bound_to_access"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
