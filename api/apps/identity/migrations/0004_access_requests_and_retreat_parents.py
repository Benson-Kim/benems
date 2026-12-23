import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

TABLE = "identity_accessrequest"
POLICIES = {
    # Written only by identity services; the requester can read their own requests.
    "identity_accessrequest_system": f"""
        CREATE POLICY identity_accessrequest_system ON {TABLE}
        USING (app_is_system()) WITH CHECK (app_is_system())
    """,
    "identity_accessrequest_requester_read": f"""
        CREATE POLICY identity_accessrequest_requester_read ON {TABLE} FOR SELECT
        USING (requester_id = app_actor_id())
    """,
}


def enable_rls(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY", params=None)
    schema_editor.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY", params=None)
    for statement in POLICIES.values():
        schema_editor.execute(statement, params=None)


def disable_rls(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for name in POLICIES:
        schema_editor.execute(f"DROP POLICY IF EXISTS {name} ON {TABLE}", params=None)
    schema_editor.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY", params=None)
    schema_editor.execute(f"ALTER TABLE {TABLE} DISABLE ROW LEVEL SECURITY", params=None)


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
        migrations.AddField(
            model_name="invitation",
            name="parent_event_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="invitation",
            name="parent_event_ref",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddField(
            model_name="rolegrant",
            name="parent_event_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="rolegrant",
            name="parent_event_ref",
            field=models.CharField(blank=True, max_length=128),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("scope_type__in", ["RETREAT_DAY", "RETREAT_SESSION"]),
                        models.Q(
                            ("parent_event_id__isnull", False),
                            models.Q(("parent_event_ref", ""), _negated=True),
                            _connector="OR",
                        ),
                    ),
                    models.Q(
                        models.Q(("scope_type__in", ["RETREAT_DAY", "RETREAT_SESSION"]), _negated=True),
                        ("parent_event_id__isnull", True),
                        ("parent_event_ref", ""),
                    ),
                    _connector="OR",
                ),
                name="identity_invitation_parent_event_on_retreats",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("scope_type__in", ["RETREAT_DAY", "RETREAT_SESSION"]),
                        models.Q(
                            ("parent_event_id__isnull", False),
                            models.Q(("parent_event_ref", ""), _negated=True),
                            _connector="OR",
                        ),
                    ),
                    models.Q(
                        models.Q(("scope_type__in", ["RETREAT_DAY", "RETREAT_SESSION"]), _negated=True),
                        ("parent_event_id__isnull", True),
                        ("parent_event_ref", ""),
                    ),
                    _connector="OR",
                ),
                name="identity_grant_parent_event_on_retreats",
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
        migrations.RunPython(enable_rls, disable_rls),
    ]
