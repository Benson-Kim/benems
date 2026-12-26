"""Roles and scopes for committees, and appointments to safeguarding work.

Access for external guests and graduate facilitators must end within 90 days. Access of that kind given without an
end gets one here, counted from the day it started, so what is older than that ends with this release.
"""

import datetime
import uuid

import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.comparison
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.db.models import F, Q

from apps.identity.migrations._scope_data import become_system, check_references_now

LONGEST = datetime.timedelta(days=90)
TIME_BOXED = ["Selected graduate facilitator"]
NOT_STAFF = ["Graduate", "School representative", "Selected graduate facilitator"]


def give_external_access_an_end(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    become_system(schema_editor)
    grants = apps.get_model("identity", "RoleGrant").objects.all()
    grants.filter(role__in=TIME_BOXED).filter(
        Q(valid_until__isnull=True) | Q(valid_until__gt=F("valid_from") + LONGEST)
    ).update(valid_until=F("valid_from") + LONGEST)
    apps.get_model("identity", "Invitation").objects.filter(intended_role__in=TIME_BOXED).update(
        grant_valid_days=LONGEST.days
    )
    staff = grants.filter(revoked_at__isnull=True).exclude(role__in=NOT_STAFF).values("user_id")
    apps.get_model("identity", "AppUser").objects.exclude(pk__in=staff).update(directory_visibility="restricted")
    check_references_now(schema_editor)


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("identity", "0016_owner_functions_search_path"),
    ]

    operations = [
        migrations.CreateModel(
            name="SafeguardingAppointmentApproval",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "scope_type",
                    models.CharField(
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
                ("scope_id", models.UUIDField(blank=True, null=True)),
                (
                    "clearance_code",
                    models.CharField(
                        choices=[("focal_point", "focal_point"), ("added_clearance", "added_clearance")], max_length=32
                    ),
                ),
                ("vetting_reference", models.CharField(max_length=128)),
                ("reason", models.TextField()),
                ("decision_note", models.TextField(blank=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("approved", "Approved"),
                            ("consumed", "Consumed"),
                            ("expired", "Expired"),
                            ("rejected", "Rejected"),
                        ],
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("expires_at", models.DateTimeField()),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.RemoveConstraint(
            model_name="invitation",
            name="identity_invitation_descendants_only_events",
        ),
        migrations.RemoveConstraint(
            model_name="invitation",
            name="identity_invitation_retreat_scope_registered",
        ),
        migrations.RemoveConstraint(
            model_name="invitation",
            name="identity_invitation_graduate_scope_registered",
        ),
        migrations.RemoveConstraint(
            model_name="invitation",
            name="identity_invitation_group_scope_registered",
        ),
        migrations.RemoveConstraint(
            model_name="rolegrant",
            name="identity_grant_descendants_only_events",
        ),
        migrations.RemoveConstraint(
            model_name="rolegrant",
            name="identity_grant_no_org_scope_for_scoped_roles",
        ),
        migrations.RemoveConstraint(
            model_name="rolegrant",
            name="identity_grant_retreat_scope_registered",
        ),
        migrations.RemoveConstraint(
            model_name="rolegrant",
            name="identity_grant_graduate_scope_registered",
        ),
        migrations.RemoveConstraint(
            model_name="rolegrant",
            name="identity_grant_group_scope_registered",
        ),
        migrations.RemoveConstraint(
            model_name="scopenode",
            name="identity_scope_parent_only_on_retreats",
        ),
        migrations.RemoveConstraint(
            model_name="scopenode",
            name="identity_scope_parent_is_event",
        ),
        migrations.AddField(
            model_name="appuser",
            name="directory_visibility",
            field=models.CharField(
                choices=[("standard", "standard"), ("restricted", "restricted")], default="standard", max_length=16
            ),
        ),
        migrations.AddField(
            model_name="invitation",
            name="grant_valid_days",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="rolegrant",
            name="is_resource_pinned",
            field=models.BooleanField(default=False),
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
                ],
                max_length=64,
            ),
        ),
        migrations.RunPython(give_external_access_an_end, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="appuser",
            constraint=models.CheckConstraint(
                condition=models.Q(("directory_visibility__in", ["standard", "restricted"])),
                name="identity_appuser_known_visibility",
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("include_descendants", False), ("scope_type__in", ["COMMITTEE", "EVENT"]), _connector="OR"
                ),
                name="identity_invitation_descendants_allowed_scopes",
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        (
                            "scope_type__in",
                            ["COMMITTEE", "DONOR_PARTNER", "GRADUATE", "RETREAT_DAY", "RETREAT_SESSION"],
                        ),
                        _negated=True,
                    ),
                    ("scope_id__isnull", False),
                    _connector="OR",
                ),
                name="identity_invitation_registered_scopes",
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(("grant_valid_days__isnull", True), ("grant_valid_days__gte", 1), _connector="OR"),
                name="identity_invitation_valid_days_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("intended_role__in", ["External guest", "Selected graduate facilitator"]), _negated=True),
                    models.Q(("grant_valid_days__isnull", False), ("grant_valid_days__lte", 90)),
                    _connector="OR",
                ),
                name="identity_invitation_external_guest_max_90d",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("include_descendants", False), ("scope_type__in", ["COMMITTEE", "EVENT"]), _connector="OR"
                ),
                name="identity_grant_descendants_allowed_scopes",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        (
                            "scope_type__in",
                            ["COMMITTEE", "DONOR_PARTNER", "GRADUATE", "RETREAT_DAY", "RETREAT_SESSION"],
                        ),
                        _negated=True,
                    ),
                    ("scope_id__isnull", False),
                    _connector="OR",
                ),
                name="identity_grant_registered_scopes",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("role__in", ["External guest", "Selected graduate facilitator"]), _negated=True),
                    models.Q(
                        ("valid_until__gt", models.F("valid_from")),
                        ("valid_until__isnull", False),
                        (
                            "valid_until__lte",
                            django.db.models.expressions.CombinedExpression(
                                models.F("valid_from"), "+", models.Value(datetime.timedelta(days=90))
                            ),
                        ),
                    ),
                    _connector="OR",
                ),
                name="identity_grant_external_guest_max_90d",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("role", "External guest"), _negated=True), ("is_resource_pinned", True), _connector="OR"
                ),
                name="identity_grant_external_guest_pinned",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.UniqueConstraint(
                fields=("id", "user", "scope_id", "scope_type"), name="identity_grant_id_holder_scope_unique"
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "role__in",
                        ["Committee observer", "External guest", "Graduate", "Guardian proxy", "School representative"],
                    ),
                    ("scope_type", "ORGANIZATION"),
                    _negated=True,
                ),
                name="identity_grant_no_org_scope_for_scoped_roles",
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("kind__in", ["RETREAT_DAY", "RETREAT_SESSION"]),
                        ("parent__isnull", False),
                        ("parent_kind", "EVENT"),
                        ("parent_kind__isnull", False),
                    ),
                    models.Q(
                        ("kind", "COMMITTEE"),
                        ("parent__isnull", False),
                        ("parent_kind", "COMMITTEE"),
                        ("parent_kind__isnull", False),
                        models.Q(("parent", models.F("id")), _negated=True),
                    ),
                    models.Q(
                        models.Q(("kind__in", ["RETREAT_DAY", "RETREAT_SESSION"]), _negated=True),
                        ("parent__isnull", True),
                        ("parent_kind__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="identity_scope_parent_rules",
            ),
        ),
        migrations.AddField(
            model_name="safeguardingappointmentapproval",
            name="approved_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="safeguardingappointmentapproval",
            name="consumed_grant",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="safeguarding_appointment",
                to="identity.rolegrant",
            ),
        ),
        migrations.AddField(
            model_name="safeguardingappointmentapproval",
            name="proposed_by",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="safeguardingappointmentapproval",
            name="target_user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="safeguarding_appointments",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddIndex(
            model_name="safeguardingappointmentapproval",
            index=models.Index(fields=["status", "-created_at"], name="identity_safeguarding_queue"),
        ),
        migrations.AddConstraint(
            model_name="safeguardingappointmentapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("proposed_by", models.F("target_user")), _negated=True),
                    models.Q(
                        ("approved_by__isnull", True),
                        models.Q(
                            models.Q(("approved_by", models.F("target_user")), _negated=True),
                            models.Q(("approved_by", models.F("proposed_by")), _negated=True),
                        ),
                        _connector="OR",
                    ),
                ),
                name="identity_safeguarding_three_people",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingappointmentapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approved_by__isnull", True), ("decided_at__isnull", True), ("status", "pending")),
                    ("status", "expired"),
                    models.Q(
                        ("approved_by__isnull", False),
                        ("decided_at__isnull", False),
                        ("status__in", ["approved", "consumed", "rejected"]),
                    ),
                    _connector="OR",
                ),
                name="identity_safeguarding_decision_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingappointmentapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("consumed_grant__isnull", False), ("status", "consumed")),
                    models.Q(models.Q(("status", "consumed"), _negated=True), ("consumed_grant__isnull", True)),
                    _connector="OR",
                ),
                name="identity_safeguarding_used_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingappointmentapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(("clearance_code__in", ["focal_point", "added_clearance"])),
                name="identity_safeguarding_known_clearance",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingappointmentapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("vetting_reference", ""), _negated=True), models.Q(("reason", ""), _negated=True)
                ),
                name="identity_safeguarding_explained",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingappointmentapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(("expires_at__gt", models.F("created_at"))),
                name="identity_safeguarding_expiry_after_creation",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingappointmentapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_id__isnull", True), ("scope_type", "ORGANIZATION")),
                    models.Q(models.Q(("scope_type", "ORGANIZATION"), _negated=True), ("scope_id__isnull", False)),
                    _connector="OR",
                ),
                name="identity_safeguarding_names_its_scope",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingappointmentapproval",
            constraint=models.UniqueConstraint(
                models.F("target_user"),
                models.F("scope_type"),
                django.db.models.functions.comparison.Coalesce(
                    "scope_id",
                    models.Value(uuid.UUID("00000000-0000-0000-0000-000000000000"), output_field=models.UUIDField()),
                ),
                condition=models.Q(("status__in", ["pending", "approved"])),
                name="identity_safeguarding_one_open",
            ),
        ),
    ]
