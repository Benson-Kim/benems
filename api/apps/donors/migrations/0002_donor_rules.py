"""Access rules and guards for donor records, as ``apps.donors.db.row_access`` describes them."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.donors.db.row_access import FORWARD_SQL, REVERSE_SQL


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
        ("donors", "0001_initial"),
        ("beneficiaries", "0008_sponsorship_consent_links"),
        ("identity", "0019_donor_partner_role"),
        ("platform", "0008_restore_control_copies"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
