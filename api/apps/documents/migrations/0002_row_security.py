"""Documents are readable by holders of a role that may handle their purpose, in a scope that covers them;
the service then applies the full policy. Tokens belong to the person they were issued to."""

from collections.abc import Sequence

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_security import SYSTEM, SYSTEM_ONLY, row_security_sql, text_array

# Kept equal to the policy rules by a test: a changed rule needs a new migration.
PURPOSE_READERS = {
    "report_card": (
        "Leadership coordinator",
        "Records steward",
        "Scholarship coordinator",
        "School liaison",
        "System Admin",
    ),
    "beneficiary_file": (
        "Leadership coordinator",
        "Mentor or survey coordinator",
        "Records steward",
        "Safeguarding focal point",
        "Scholarship coordinator",
        "System Admin",
    ),
    "receipt": ("Event coordinator", "Mission coordinator", "System Admin"),
    "support_case": (
        "Leadership coordinator",
        "Mentor or survey coordinator",
        "Records steward",
        "Safeguarding focal point",
        "System Admin",
    ),
}
SCOPED_KINDS = ("EVENT", "SCHOOL", "RETREAT_DAY", "RETREAT_SESSION")


def _readable(purpose: str, readers: Sequence[str]) -> str:
    roles = text_array(readers)
    scopes = " OR ".join(
        f"(scope_type = '{kind}' AND scope_id = ANY ((SELECT app_granted_scope_ids('{kind}', {roles}))::uuid[]))"
        for kind in SCOPED_KINDS
    )
    return f"(purpose = '{purpose}' AND ((SELECT app_has_org_grant({roles})) OR {scopes}))"


READERS = " OR ".join(_readable(purpose, readers) for purpose, readers in PURPOSE_READERS.items())
OWN = f"({SYSTEM} OR actor_id = (SELECT app_actor_id()))"

FORWARD_SQL, REVERSE_SQL = row_security_sql(
    {
        "documents_document": [("system", SYSTEM_ONLY), ("reader", f"FOR SELECT USING ({READERS})")],
        "documents_downloadtoken": [
            ("read", f"FOR SELECT USING {OWN}"),
            ("issue", f"FOR INSERT WITH CHECK {OWN}"),
            ("use", f"FOR UPDATE USING {OWN} WITH CHECK {OWN}"),
            ("clear", f"FOR DELETE USING ({SYSTEM})"),
        ],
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
    dependencies = [("documents", "0001_initial"), ("identity", "0005_actor_grant_check")]

    operations = [migrations.RunPython(forward, reverse)]
