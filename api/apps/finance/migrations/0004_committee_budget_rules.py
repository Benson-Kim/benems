"""Who reads which rows, and the guards, for committee budgets, as ``apps.finance.db.budget_rules`` describes them."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.finance.db.budget_rules import FORWARD_SQL, REVERSE_SQL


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
        ("finance", "0003_committee_budgets"),
        ("workspaces", "0003_share_budgets_between_committees"),
        ("identity", "0014_safeguarding_clearance"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
