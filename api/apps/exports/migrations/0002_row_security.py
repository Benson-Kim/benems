"""People read their own exports; everything else about exports is read and written in system context."""

from collections.abc import Sequence

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import IS_ACTOR, Policy, secure_table

STEPS = [
    secure_table("exports_export", [Policy("requester_read", "SELECT", f"requested_by_id = {IS_ACTOR}")]),
    secure_table("exports_exportscope", []),
    secure_table("exports_exportrows", []),
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: Sequence[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for statements, _ in STEPS:
        _run(schema_editor, statements)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for _, statements in reversed(STEPS):
        _run(schema_editor, statements)


class Migration(migrations.Migration):
    dependencies = [("exports", "0001_initial"), ("platform", "0002_rls_worm_and_cache")]

    operations = [migrations.RunPython(forward, reverse)]
