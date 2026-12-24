"""People read their own exports; everything else about exports is read and written in system context."""

from collections.abc import Sequence

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_security import SYSTEM_ONLY, row_security_sql

FORWARD_SQL, REVERSE_SQL = row_security_sql(
    {
        "exports_export": [
            ("system", SYSTEM_ONLY),
            ("requester_read", "FOR SELECT USING (requested_by_id = (SELECT app_actor_id()))"),
        ],
        "exports_exportscope": [("system", SYSTEM_ONLY)],
        "exports_exportrows": [("system", SYSTEM_ONLY)],
    }
)


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: Sequence[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [("exports", "0001_initial"), ("platform", "0002_rls_worm_and_cache")]

    operations = [migrations.RunPython(forward, reverse)]
