"""Who may read calls, and the guards on their rows, as ``apps.calls.db.call_access`` describes them."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.calls.db.call_access import FORWARD_SQL, REVERSE_SQL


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
        ("calls", "0001_initial"),
        ("messaging", "0004_encrypted_chat_rules"),
        ("workspaces", "0002_committee_rules"),
        ("identity", "0018_grant_delegation_guard"),
        ("beneficiaries", "0006_adult_transition_rules"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
