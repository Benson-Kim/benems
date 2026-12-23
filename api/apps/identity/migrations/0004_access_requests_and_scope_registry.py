import uuid

import django.db.models.deletion
import django.db.models.functions.comparison
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

RLS_POLICIES = {
    # Access requests: written only by identity services; the requester can read their own.
    "identity_accessrequest": {
        "identity_accessrequest_system": "USING (app_is_system()) WITH CHECK (app_is_system())",
        "identity_accessrequest_requester_read": "FOR SELECT USING (requester_id = app_actor_id())",
    },
    # The scope registry: written only by identity services; any signed-in actor can read the names.
    "identity_scopenode": {
        "identity_scopenode_system": "USING (app_is_system()) WITH CHECK (app_is_system())",
        "identity_scopenode_actor_read": "FOR SELECT USING (app_actor_id() IS NOT NULL)",
    },
}
# Checked at once rather than at commit, and skipped when any column is NULL: an organization-wide or
# label-only grant has no scope_id, and a top-level scope has no parent.
SCOPE_KEYS = {
    "identity_rolegrant_scope_registered": "identity_rolegrant (scope_id, scope_type)",
    "identity_invitation_scope_registered": "identity_invitation (scope_id, scope_type)",
    "identity_scopenode_parent_registered": "identity_scopenode (parent_id, parent_kind)",
}


def _table(key: str) -> str:
    return SCOPE_KEYS[key].split(" ", 1)[0]


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for key, columns in SCOPE_KEYS.items():
        table, cols = columns.split(" ", 1)
        schema_editor.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {key} FOREIGN KEY {cols} "
            "REFERENCES identity_scopenode (id, kind) ON DELETE RESTRICT NOT DEFERRABLE",
            params=None,
        )
    for table, policies in RLS_POLICIES.items():
        schema_editor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY", params=None)
        for name, clause in policies.items():
            schema_editor.execute(f"CREATE POLICY {name} ON {table} {clause}", params=None)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for table, policies in RLS_POLICIES.items():
        for name in policies:
            schema_editor.execute(f"DROP POLICY IF EXISTS {name} ON {table}", params=None)
        schema_editor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY", params=None)
    for key in SCOPE_KEYS:
        schema_editor.execute(f"ALTER TABLE {_table(key)} DROP CONSTRAINT IF EXISTS {key}", params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0003_role_labels_and_one_pending_recovery"),
    ]

    operations = [
        migrations.CreateModel(
            name="AccessRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("kind", models.CharField(choices=[("access", "Access"), ("renewal", "Renewal")], max_length=16)),
                ("reason", models.TextField()),
                ("path", models.CharField(max_length=512)),
                ("refusal", models.CharField(blank=True, max_length=500)),
                (
                    "status",
                    models.CharField(
                        choices=[("submitted", "Submitted"), ("resolved", "Resolved"), ("declined", "Declined")],
                        default="submitted",
                        max_length=16,
                    ),
                ),
                ("decision_note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="ScopeNode",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("ORGANIZATION", "Organization"),
                            ("EVENT", "Event"),
                            ("SCHOOL", "School"),
                            ("RETREAT_DAY", "Retreat day"),
                            ("RETREAT_SESSION", "Retreat session"),
                        ],
                        max_length=32,
                    ),
                ),
                ("name", models.CharField(max_length=128)),
                (
                    "parent_kind",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("ORGANIZATION", "Organization"),
                            ("EVENT", "Event"),
                            ("SCHOOL", "School"),
                            ("RETREAT_DAY", "Retreat day"),
                            ("RETREAT_SESSION", "Retreat session"),
                        ],
                        max_length=32,
                        null=True,
                    ),
                ),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
            ],
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_type__in", ["RETREAT_DAY", "RETREAT_SESSION"]), _negated=True),
                    ("scope_id__isnull", False),
                    _connector="OR",
                ),
                name="identity_invitation_retreat_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_type", "ORGANIZATION"), _negated=True), ("scope_id__isnull", True), _connector="OR"
                ),
                name="identity_invitation_no_scope_id_on_organization",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_type__in", ["RETREAT_DAY", "RETREAT_SESSION"]), _negated=True),
                    ("scope_id__isnull", False),
                    _connector="OR",
                ),
                name="identity_grant_retreat_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_type", "ORGANIZATION"), _negated=True), ("scope_id__isnull", True), _connector="OR"
                ),
                name="identity_grant_no_scope_id_on_organization",
            ),
        ),
        migrations.AddField(
            model_name="accessrequest",
            name="decided_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="access_requests_decided",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="accessrequest",
            name="requester",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="access_requests", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="scopenode",
            name="created_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="scopes_registered",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="scopenode",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="children",
                to="identity.scopenode",
            ),
        ),
        migrations.AddIndex(
            model_name="accessrequest",
            index=models.Index(fields=["status", "created_at"], name="identity_access_request_queue"),
        ),
        migrations.AddConstraint(
            model_name="accessrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("decided_by__isnull", True),
                    models.Q(("decided_by", models.F("requester")), _negated=True),
                    _connector="OR",
                ),
                name="identity_access_request_no_self_decision",
            ),
        ),
        migrations.AddConstraint(
            model_name="accessrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("decided_at__isnull", True), ("decided_by__isnull", True), ("status", "submitted")),
                    models.Q(
                        models.Q(("status", "submitted"), _negated=True),
                        ("decided_at__isnull", False),
                        ("decided_by__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="identity_access_request_decision_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="accessrequest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "submitted")),
                fields=("requester", "kind", "path"),
                name="identity_access_request_one_open",
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind", "ORGANIZATION"), _negated=True), name="identity_scope_not_organization"
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("kind__in", ["RETREAT_DAY", "RETREAT_SESSION"]), ("parent__isnull", False)),
                    models.Q(
                        models.Q(("kind__in", ["RETREAT_DAY", "RETREAT_SESSION"]), _negated=True),
                        ("parent__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="identity_scope_parent_only_on_retreats",
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("parent__isnull", True), ("parent_kind__isnull", True)),
                    models.Q(("parent__isnull", False), ("parent_kind", "EVENT")),
                    _connector="OR",
                ),
                name="identity_scope_parent_is_event",
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.CheckConstraint(
                condition=models.Q(("name", ""), _negated=True), name="identity_scope_name_present"
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.UniqueConstraint(fields=("id", "kind"), name="identity_scope_id_kind"),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.UniqueConstraint(
                models.F("kind"),
                django.db.models.functions.comparison.Coalesce(
                    "parent",
                    models.Value(uuid.UUID("00000000-0000-0000-0000-000000000000"), output_field=models.UUIDField()),
                ),
                django.db.models.functions.text.Lower("name"),
                name="identity_scope_unique_name",
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]
