"""Anyone signed in reads published figures; only the roles that prepare or publish see drafts. Who was
counted, and the key that hides them, never leave system context."""

from collections.abc import Sequence

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_security import SYSTEM_ONLY, row_security_sql, text_array

DRAFT_READERS = (
    "Content approver",
    "Content editor",
    "Leadership coordinator",
    "Records steward",
    "System Admin",
)

FORWARD_SQL, REVERSE_SQL = row_security_sql(
    {
        "publications_publicationsnapshot": [
            ("system", SYSTEM_ONLY),
            (
                "read",
                "FOR SELECT USING ((status = 'published' AND (SELECT app_actor_id()) IS NOT NULL)"
                f" OR (SELECT app_has_org_grant({text_array(DRAFT_READERS)})))",
            ),
        ],
        "publications_snapshotcohort": [("system", SYSTEM_ONLY)],
        "publications_membershipkey": [("system", SYSTEM_ONLY)],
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
    dependencies = [("publications", "0001_initial"), ("identity", "0005_actor_grant_check")]

    operations = [migrations.RunPython(forward, reverse)]
