"""Open files sent with a survey to the graduate who answers it and to the staff who read the answers."""

from collections.abc import Sequence
from importlib import import_module

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import role_array

_previous = import_module("apps.documents.migrations.0006_committee_and_partner_scopes")

# Kept equal to the policy rules by a test: a changed rule needs a new migration.
PURPOSE_READERS: dict[str, Sequence[str]] = {
    **_previous.PURPOSE_READERS,
    "survey_evidence": (
        "Graduate",
        "Leadership coordinator",
        "Mentor or survey coordinator",
        "Records steward",
        "Scholarship coordinator",
        "Selected graduate facilitator",
        "System Admin",
    ),
}
SCOPED_KINDS: tuple[str, ...] = _previous.SCOPED_KINDS


def _readable(purpose: str, readers: Sequence[str]) -> str:
    roles = role_array(readers)
    scopes = " OR ".join(
        f"(scope_type = '{kind}' AND scope_id = ANY ((SELECT app_granted_scope_ids('{kind}', {roles}))::uuid[]))"
        for kind in SCOPED_KINDS
    )
    return f"(purpose = '{purpose}' AND ((SELECT app_has_org_grant({roles})) OR {scopes}))"


READERS = " OR ".join(_readable(purpose, readers) for purpose, readers in PURPOSE_READERS.items())


def _apply(schema_editor: BaseDatabaseSchemaEditor, condition: str) -> None:
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            f"ALTER POLICY documents_document_reader ON documents_document USING ({condition})", params=None
        )


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _apply(schema_editor, READERS)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _apply(schema_editor, _previous.READERS)


class Migration(migrations.Migration):
    dependencies = [("documents", "0006_committee_and_partner_scopes")]

    operations = [
        migrations.AlterField(
            model_name="document",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("report_card", "report_card"),
                    ("beneficiary_file", "beneficiary_file"),
                    ("receipt", "receipt"),
                    ("support_case", "support_case"),
                    ("survey_evidence", "survey_evidence"),
                ],
                max_length=32,
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]
