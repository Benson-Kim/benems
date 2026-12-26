"""Who may read which rows of encrypted chat, its guards and its monthly parts, as ``apps.messaging.db.chat_access``
describes them."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.messaging.db.chat_access import FORWARD_SQL, REVERSE_SQL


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
        ("messaging", "0003_encrypted_chat"),
        ("retention", "0004_hold_visibility"),
        ("beneficiaries", "0006_adult_transition_rules"),
        ("identity", "0018_grant_delegation_guard"),
        ("workspaces", "0002_committee_rules"),
        ("platform", "0012_one_use_of_a_key_whatever_the_access"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
