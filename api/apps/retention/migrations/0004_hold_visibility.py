"""Those who manage legal holds read them with their own rights, and safeguarding holds only when cleared for it.

The table owner may read keys and holds, because helpers and triggers that run with its rights must find them.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import holds_org_wide, owner_reads_sql

MANAGERS = ("Records steward", "Safeguarding focal point", "System admin")
KEY_READ, KEY_READ_REVERSE = owner_reads_sql("retention_subjectkey")
HOLD_READ, HOLD_READ_REVERSE = owner_reads_sql("retention_legalhold")

FORWARD_SQL = [
    *KEY_READ,
    *HOLD_READ,
    f"""
    CREATE POLICY retention_legalhold_manager_read ON retention_legalhold FOR SELECT USING (
        {holds_org_wide(MANAGERS)}
        AND (hold_origin <> 'safeguarding' OR (SELECT app_is_safeguarding_cleared()))
    )
    """,
]
REVERSE_SQL = [
    "DROP POLICY IF EXISTS retention_legalhold_manager_read ON retention_legalhold",
    *HOLD_READ_REVERSE,
    *KEY_READ_REVERSE,
]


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
        ("retention", "0003_several_holds_and_blocked_erasures"),
        ("identity", "0014_safeguarding_clearance"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
