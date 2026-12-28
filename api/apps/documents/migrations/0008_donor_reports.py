"""Reports written for one donor, open to that donor's own people and to the staff who look after donors."""

from importlib import import_module

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import role_array

_EARLIER: str = import_module("apps.documents.migrations.0007_survey_evidence").READERS

DONOR_STAFF = ("System Admin", "Leadership coordinator", "Records steward")
DONOR = ("Donor partner",)
READERS = (
    f"{_EARLIER} OR (purpose = 'donor_report' AND ((SELECT app_has_org_grant({role_array(DONOR_STAFF)})) "
    "OR (scope_type = 'DONOR_PARTNER' AND subject_id IS NULL AND scope_id = "
    f"ANY ((SELECT app_granted_scope_ids('DONOR_PARTNER', {role_array(DONOR)}))::uuid[]))))"
)


def _apply(schema_editor: BaseDatabaseSchemaEditor, condition: str) -> None:
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            f"ALTER POLICY documents_document_reader ON documents_document USING ({condition})", params=None
        )


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _apply(schema_editor, READERS)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _apply(schema_editor, _EARLIER)


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0007_survey_evidence"),
        ("identity", "0019_donor_partner_role"),
    ]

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
                    ("donor_report", "donor_report"),
                ],
                max_length=32,
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]
