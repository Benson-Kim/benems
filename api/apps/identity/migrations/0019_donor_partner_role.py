"""The role of a donor's own people, held over one donor and never across the organization."""

from importlib import import_module

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

_TEMPLATE: str = import_module("apps.identity.migrations.0018_grant_delegation_guard").ORG_GRANT
_PATH = "pg_catalog, public, pg_temp"
_EARLIER = "'Graduate', 'School representative', 'External guest', 'Committee observer', 'Guardian proxy'"

FORWARD_SQL = [_TEMPLATE.replace("@PATH@", _PATH).replace("@ROLES@", f"{_EARLIER}, 'Donor partner'")]
REVERSE_SQL = [_TEMPLATE.replace("@PATH@", _PATH).replace("@ROLES@", _EARLIER)]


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
        ("identity", "0018_grant_delegation_guard"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="rolegrant",
            name="identity_grant_no_org_scope_for_scoped_roles",
        ),
        migrations.AlterField(
            model_name="invitation",
            name="intended_role",
            field=models.CharField(
                choices=[
                    ("Leadership coordinator", "Leadership coordinator"),
                    ("Records steward", "Records steward"),
                    ("Scholarship coordinator", "Scholarship coordinator"),
                    ("Scholarship reviewer", "Scholarship reviewer"),
                    ("Scholarship approver", "Scholarship approver"),
                    ("School liaison", "School liaison"),
                    ("Event coordinator", "Event coordinator"),
                    ("Mentor or survey coordinator", "Mentor or survey coordinator"),
                    ("Content editor", "Content editor"),
                    ("Content approver", "Content approver"),
                    ("Access administrator", "Access administrator"),
                    ("Technical operator", "Technical operator"),
                    ("Mission coordinator", "Mission coordinator"),
                    ("US board liaison", "US board liaison"),
                    ("Retreat coordinator", "Retreat coordinator"),
                    ("Selected graduate facilitator", "Selected graduate facilitator"),
                    ("Safeguarding focal point", "Safeguarding focal point"),
                    ("System Admin", "System Admin"),
                    ("Mission team member", "Mission team member"),
                    ("School representative", "School representative"),
                    ("Graduate", "Graduate"),
                    ("Finance officer", "Finance officer"),
                    ("Finance approver", "Finance approver"),
                    ("Committee member", "Committee member"),
                    ("Committee observer", "Committee observer"),
                    ("External guest", "External guest"),
                    ("Guardian proxy", "Guardian proxy"),
                    ("Donor partner", "Donor partner"),
                ],
                max_length=64,
            ),
        ),
        migrations.AlterField(
            model_name="rolegrant",
            name="role",
            field=models.CharField(
                choices=[
                    ("Leadership coordinator", "Leadership coordinator"),
                    ("Records steward", "Records steward"),
                    ("Scholarship coordinator", "Scholarship coordinator"),
                    ("Scholarship reviewer", "Scholarship reviewer"),
                    ("Scholarship approver", "Scholarship approver"),
                    ("School liaison", "School liaison"),
                    ("Event coordinator", "Event coordinator"),
                    ("Mentor or survey coordinator", "Mentor or survey coordinator"),
                    ("Content editor", "Content editor"),
                    ("Content approver", "Content approver"),
                    ("Access administrator", "Access administrator"),
                    ("Technical operator", "Technical operator"),
                    ("Mission coordinator", "Mission coordinator"),
                    ("US board liaison", "US board liaison"),
                    ("Retreat coordinator", "Retreat coordinator"),
                    ("Selected graduate facilitator", "Selected graduate facilitator"),
                    ("Safeguarding focal point", "Safeguarding focal point"),
                    ("System Admin", "System Admin"),
                    ("Mission team member", "Mission team member"),
                    ("School representative", "School representative"),
                    ("Graduate", "Graduate"),
                    ("Finance officer", "Finance officer"),
                    ("Finance approver", "Finance approver"),
                    ("Committee member", "Committee member"),
                    ("Committee observer", "Committee observer"),
                    ("External guest", "External guest"),
                    ("Guardian proxy", "Guardian proxy"),
                    ("Donor partner", "Donor partner"),
                ],
                max_length=64,
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("intended_role", "Donor partner"), _negated=True),
                    ("scope_type", "DONOR_PARTNER"),
                    _connector="OR",
                ),
                name="identity_invitation_role_in_its_own_scope",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("role", "Donor partner"), _negated=True), ("scope_type", "DONOR_PARTNER"), _connector="OR"
                ),
                name="identity_grant_role_in_its_own_scope",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "role__in",
                        [
                            "Committee observer",
                            "Donor partner",
                            "External guest",
                            "Graduate",
                            "Guardian proxy",
                            "School representative",
                        ],
                    ),
                    ("scope_type", "ORGANIZATION"),
                    _negated=True,
                ),
                name="identity_grant_no_org_scope_for_scoped_roles",
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]
