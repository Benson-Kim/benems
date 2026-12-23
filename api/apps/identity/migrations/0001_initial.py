import uuid

import django.db.models.deletion
import django.db.models.functions.comparison
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import apps.identity.models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.CreateModel(
            name="AppUser",
            fields=[
                ("password", models.CharField(max_length=128, verbose_name="password")),
                ("last_login", models.DateTimeField(blank=True, null=True, verbose_name="last login")),
                (
                    "is_superuser",
                    models.BooleanField(
                        default=False,
                        help_text="Designates that this user has all permissions without explicitly assigning them.",
                        verbose_name="superuser status",
                    ),
                ),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("email", models.EmailField(max_length=254, unique=True)),
                ("display_name", models.CharField(blank=True, max_length=150)),
                ("member_id", models.CharField(blank=True, max_length=64)),
                ("is_active", models.BooleanField(default=True)),
                ("is_staff", models.BooleanField(default=False)),
                ("authorization_revision", models.PositiveIntegerField(default=1)),
                ("requires_passkey", models.BooleanField(default=False)),
                ("must_enroll_mfa", models.BooleanField(default=True)),
                ("mfa_enrolled_at", models.DateTimeField(blank=True, null=True)),
                ("recovery_pending", models.BooleanField(default=False)),
                ("deactivated_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "groups",
                    models.ManyToManyField(
                        blank=True,
                        help_text="The groups this user belongs to. A user will get all permissions granted to each of their groups.",
                        related_name="user_set",
                        related_query_name="user",
                        to="auth.group",
                        verbose_name="groups",
                    ),
                ),
                (
                    "user_permissions",
                    models.ManyToManyField(
                        blank=True,
                        help_text="Specific permissions for this user.",
                        related_name="user_set",
                        related_query_name="user",
                        to="auth.permission",
                        verbose_name="user permissions",
                    ),
                ),
            ],
            managers=[
                ("objects", apps.identity.models.AppUserManager()),
            ],
        ),
        migrations.CreateModel(
            name="Invitation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("email", models.EmailField(max_length=254)),
                ("token_digest", models.CharField(max_length=64, unique=True)),
                (
                    "intended_role",
                    models.CharField(
                        choices=[
                            ("Leadership coordinator", "Leadership Coordinator"),
                            ("Records steward", "Records Steward"),
                            ("Scholarship coordinator", "Scholarship Coordinator"),
                            ("Scholarship reviewer", "Scholarship Reviewer"),
                            ("Scholarship approver", "Scholarship Approver"),
                            ("School liaison", "School Liaison"),
                            ("Event coordinator", "Event Coordinator"),
                            ("Mentor or survey coordinator", "Mentor Survey Coordinator"),
                            ("Content editor", "Content Editor"),
                            ("Content approver", "Content Approver"),
                            ("Access administrator", "Access Administrator"),
                            ("Technical operator", "Technical Operator"),
                            ("Mission coordinator", "Mission Coordinator"),
                            ("US board liaison", "Us Board Liaison"),
                            ("Retreat coordinator", "Retreat Coordinator"),
                            ("Selected graduate facilitator", "Graduate Facilitator"),
                            ("Safeguarding focal point", "Safeguarding Focal Point"),
                            ("System Admin", "System Admin"),
                            ("Mission team member", "Mission Team Member"),
                            ("School representative", "School Representative"),
                            ("Graduate", "Graduate"),
                        ],
                        max_length=64,
                    ),
                ),
                (
                    "scope_type",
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
                ("scope_id", models.UUIDField(blank=True, null=True)),
                ("scope_ref", models.CharField(blank=True, max_length=128)),
                ("include_descendants", models.BooleanField(default=False)),
                (
                    "sensitivity_tier",
                    models.CharField(
                        choices=[
                            ("standard", "Standard"),
                            ("restricted", "Restricted"),
                            ("safeguarding", "Safeguarding"),
                        ],
                        default="standard",
                        max_length=16,
                    ),
                ),
                ("approval_reason", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("expires_at", models.DateTimeField()),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="invitations_approved",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "consumed_user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="invitations_consumed",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "invited_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="invitations_sent",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="MfaRecoveryRequest",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Pending"),
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                            ("completed", "Completed"),
                            ("expired", "Expired"),
                        ],
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("reason", models.TextField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("expires_at", models.DateTimeField()),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="mfa_recoveries_approved",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="mfa_recoveries_requested",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="mfa_recovery_requests",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RoleGrant",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "role",
                    models.CharField(
                        choices=[
                            ("Leadership coordinator", "Leadership Coordinator"),
                            ("Records steward", "Records Steward"),
                            ("Scholarship coordinator", "Scholarship Coordinator"),
                            ("Scholarship reviewer", "Scholarship Reviewer"),
                            ("Scholarship approver", "Scholarship Approver"),
                            ("School liaison", "School Liaison"),
                            ("Event coordinator", "Event Coordinator"),
                            ("Mentor or survey coordinator", "Mentor Survey Coordinator"),
                            ("Content editor", "Content Editor"),
                            ("Content approver", "Content Approver"),
                            ("Access administrator", "Access Administrator"),
                            ("Technical operator", "Technical Operator"),
                            ("Mission coordinator", "Mission Coordinator"),
                            ("US board liaison", "Us Board Liaison"),
                            ("Retreat coordinator", "Retreat Coordinator"),
                            ("Selected graduate facilitator", "Graduate Facilitator"),
                            ("Safeguarding focal point", "Safeguarding Focal Point"),
                            ("System Admin", "System Admin"),
                            ("Mission team member", "Mission Team Member"),
                            ("School representative", "School Representative"),
                            ("Graduate", "Graduate"),
                        ],
                        max_length=64,
                    ),
                ),
                (
                    "scope_type",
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
                ("scope_id", models.UUIDField(blank=True, null=True)),
                ("scope_ref", models.CharField(blank=True, max_length=128)),
                ("include_descendants", models.BooleanField(default=False)),
                (
                    "sensitivity_tier",
                    models.CharField(
                        choices=[
                            ("standard", "Standard"),
                            ("restricted", "Restricted"),
                            ("safeguarding", "Safeguarding"),
                        ],
                        default="standard",
                        max_length=16,
                    ),
                ),
                ("has_safeguarding_grant", models.BooleanField(default=False)),
                ("valid_from", models.DateTimeField(default=django.utils.timezone.now)),
                ("valid_until", models.DateTimeField(blank=True, null=True)),
                ("approval_reason", models.TextField(blank=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("revocation_reason", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="role_grants_approved",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "revoked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="role_grants_revoked",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="role_grants",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="UserSession",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("session_key_hash", models.CharField(max_length=64, unique=True)),
                ("authorization_revision", models.PositiveIntegerField()),
                ("is_privileged", models.BooleanField(default=False)),
                ("ip_hash", models.CharField(blank=True, max_length=64)),
                ("user_agent", models.CharField(blank=True, max_length=255)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("last_seen_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("absolute_expires_at", models.DateTimeField()),
                ("mfa_verified_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_reason", models.CharField(blank=True, max_length=64)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="user_sessions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="appuser",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("email"), name="identity_appuser_email_ci_unique"
            ),
        ),
        migrations.AddConstraint(
            model_name="appuser",
            constraint=models.CheckConstraint(
                condition=models.Q(("email", django.db.models.functions.text.Lower("email"))),
                name="identity_appuser_email_lowercase",
            ),
        ),
        migrations.AddConstraint(
            model_name="appuser",
            constraint=models.CheckConstraint(
                condition=models.Q(("authorization_revision__gte", 1)), name="identity_appuser_auth_revision_positive"
            ),
        ),
        migrations.AddIndex(
            model_name="invitation",
            index=models.Index(fields=["email"], name="identity_invitation_email_idx"),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(("expires_at__gt", models.F("created_at"))),
                name="identity_invitation_expiry_after_creation",
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(("consumed_at__isnull", False), ("revoked_at__isnull", False), _negated=True),
                name="identity_invitation_not_consumed_and_revoked",
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(("include_descendants", False), ("scope_type", "EVENT"), _connector="OR"),
                name="identity_invitation_descendants_only_events",
            ),
        ),
        migrations.AddConstraint(
            model_name="mfarecoveryrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approved_by__isnull", True),
                    models.Q(
                        models.Q(("approved_by", models.F("requested_by")), _negated=True),
                        models.Q(("approved_by", models.F("user")), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="identity_mfa_recovery_separate_approver",
            ),
        ),
        migrations.AddConstraint(
            model_name="mfarecoveryrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approved_by__isnull", True), ("status__in", ["approved", "completed"]), _negated=True
                ),
                name="identity_mfa_recovery_approval_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="mfarecoveryrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(("expires_at__gt", models.F("created_at"))),
                name="identity_mfa_recovery_expiry_after_creation",
            ),
        ),
        migrations.AddIndex(
            model_name="rolegrant",
            index=models.Index(fields=["user", "revoked_at"], name="identity_grant_user_idx"),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approved_by__isnull", True),
                    models.Q(("approved_by", models.F("user")), _negated=True),
                    _connector="OR",
                ),
                name="identity_grant_no_self_approval",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("valid_until__isnull", True), ("valid_until__gt", models.F("valid_from")), _connector="OR"
                ),
                name="identity_grant_valid_window",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(("include_descendants", False), ("scope_type", "EVENT"), _connector="OR"),
                name="identity_grant_descendants_only_events",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("role__in", ("Graduate", "School representative")), ("scope_type", "ORGANIZATION"), _negated=True
                ),
                name="identity_grant_no_org_scope_for_scoped_roles",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.UniqueConstraint(
                models.F("user"),
                models.F("role"),
                models.F("scope_type"),
                django.db.models.functions.comparison.Coalesce(
                    "scope_id",
                    models.Value(uuid.UUID("00000000-0000-0000-0000-000000000000"), output_field=models.UUIDField()),
                ),
                models.F("scope_ref"),
                condition=models.Q(("revoked_at__isnull", True)),
                name="identity_grant_unique_active",
            ),
        ),
        migrations.AddIndex(
            model_name="usersession",
            index=models.Index(fields=["user", "revoked_at"], name="identity_session_user_idx"),
        ),
        migrations.AddConstraint(
            model_name="usersession",
            constraint=models.CheckConstraint(
                condition=models.Q(("absolute_expires_at__gt", models.F("created_at"))),
                name="identity_session_expiry_after_creation",
            ),
        ),
    ]
