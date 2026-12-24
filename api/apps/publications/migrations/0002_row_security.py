"""Anyone signed in reads published figures; only the roles that prepare or publish see drafts. Who was
counted, and the key that hides them, never leave system context."""

from collections.abc import Sequence

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import IS_ACTOR, Policy, role_array, secure_table

DRAFT_READERS = (
    "Content approver",
    "Content editor",
    "Leadership coordinator",
    "Records steward",
    "System Admin",
)

STEPS = [
    secure_table(
        "publications_publicationsnapshot",
        [
            Policy(
                "read",
                "SELECT",
                f"(status = 'published' AND {IS_ACTOR} IS NOT NULL)"
                f" OR (SELECT app_has_org_grant({role_array(DRAFT_READERS)}))",
            )
        ],
    ),
    secure_table("publications_snapshotcohort", []),
    secure_table("publications_membershipkey", []),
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
    dependencies = [("publications", "0001_initial"), ("identity", "0005_actor_grant_check")]

    operations = [migrations.RunPython(forward, reverse)]
