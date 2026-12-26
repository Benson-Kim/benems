"""Open files on committee and donor partner scopes to the roles that hold access there."""

from importlib import import_module

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import role_array

_previous = import_module("apps.documents.migrations.0005_graduate_scope_policy")

PURPOSE_READERS: dict[str, tuple[str, ...]] = _previous.PURPOSE_READERS
SCOPED_KINDS = (*_previous.SCOPED_KINDS, "COMMITTEE", "DONOR_PARTNER")


def _readable(purpose: str, readers: tuple[str, ...]) -> str:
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
    dependencies = [
        ("documents", "0005_graduate_scope_policy"),
        ("identity", "0012_committee_and_partner_scopes"),
    ]

    operations = [
        migrations.AlterField(
            model_name="document",
            name="scope_type",
            field=models.CharField(
                choices=[
                    ("ORGANIZATION", "Organization"),
                    ("EVENT", "Event"),
                    ("SCHOOL", "School"),
                    ("RETREAT_DAY", "Retreat day"),
                    ("RETREAT_SESSION", "Retreat session"),
                    ("GRADUATE", "Graduate"),
                    ("COMMITTEE", "Committee"),
                    ("DONOR_PARTNER", "Donor partner"),
                ],
                max_length=32,
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]
