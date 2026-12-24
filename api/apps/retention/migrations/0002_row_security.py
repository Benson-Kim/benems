"""Row-level security: these tables are read and written only by their services in a system context,
after the service has authorized the person. A signed-in person's own context sees nothing.

Skipped on database engines without row-level security.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

TABLES = (
    "retention_subjectkey",
    "retention_legalhold",
    "retention_erasurerequest",
    "retention_accountrelease",
    "retention_restorerun",
)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in TABLES:
        schema_editor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(
            f"CREATE POLICY {table}_system ON {table} USING (app_is_system()) WITH CHECK (app_is_system())",
            params=None,
        )


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in reversed(TABLES):
        schema_editor.execute(f"DROP POLICY IF EXISTS {table}_system ON {table}", params=None)
        schema_editor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY", params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("retention", "0001_initial"),
        ("platform", "0002_rls_worm_and_cache"),
    ]

    operations = [
        migrations.RunPython(forward, reverse),
    ]
