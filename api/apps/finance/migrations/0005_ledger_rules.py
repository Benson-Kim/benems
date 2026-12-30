"""Access rules and guards for the general ledger, as ``apps.finance.db.row_access`` describes them."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.finance.db.row_access import FORWARD_SQL, REVERSE_SQL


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
        ("finance", "0004_chart_of_accounts"),
        ("identity", "0018_grant_delegation_guard"),
        ("platform", "0008_restore_control_copies"),
        ("workspaces", "0002_committee_rules"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
