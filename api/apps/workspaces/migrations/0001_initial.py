import datetime
import uuid

import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("beneficiaries", "0004_owner_read"),
        ("identity", "0017_committee_roles_and_custody"),
        ("schools", "0002_row_access"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CommitteeMembership",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("scope_kind", models.CharField(default="COMMITTEE", editable=False, max_length=32)),
                (
                    "office",
                    models.CharField(
                        choices=[
                            ("chair", "Chair"),
                            ("secretary", "Secretary"),
                            ("treasurer", "Treasurer"),
                            ("reviewer", "Reviewer"),
                            ("approver", "Approver"),
                            ("member", "Member"),
                            ("observer", "Observer"),
                        ],
                        max_length=16,
                    ),
                ),
                ("voting_member", models.BooleanField(default=True)),
                ("appointment_note", models.CharField(blank=True, max_length=1000)),
                ("removal_note", models.CharField(blank=True, max_length=1000)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                (
                    "appointed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "role_grant",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="committee_membership",
                        to="identity.rolegrant",
                    ),
                ),
                (
                    "seconded_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="committee_memberships",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="CommitteeMotion",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("title", models.CharField(max_length=200)),
                ("body", models.TextField(blank=True, max_length=8000)),
                (
                    "category",
                    models.CharField(
                        choices=[("general", "General"), ("finance", "Finance")], default="general", max_length=16
                    ),
                ),
                (
                    "threshold",
                    models.CharField(
                        choices=[("simple", "Simple"), ("two_thirds", "Two thirds")], default="simple", max_length=16
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("open", "Open"),
                            ("adopted", "Adopted"),
                            ("rejected", "Rejected"),
                            ("withdrawn", "Withdrawn"),
                        ],
                        default="open",
                        max_length=16,
                    ),
                ),
                ("finalized_at", models.DateTimeField(blank=True, null=True)),
                ("votes_for", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("votes_against", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("votes_abstained", models.PositiveSmallIntegerField(blank=True, null=True)),
                (
                    "finalized_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "moved_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="CommitteeWorkspace",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("id", models.UUIDField(editable=False, primary_key=True, serialize=False)),
                ("scope_kind", models.CharField(default="COMMITTEE", editable=False, max_length=32)),
                ("code", models.CharField(max_length=32, unique=True)),
                ("slug", models.CharField(max_length=64, unique=True)),
                ("name", models.CharField(max_length=128)),
                (
                    "governance_kind",
                    models.CharField(
                        choices=[
                            ("board", "Board"),
                            ("standing_committee", "Standing committee"),
                            ("working_group", "Working group"),
                        ],
                        max_length=32,
                    ),
                ),
                ("charter_summary", models.CharField(blank=True, max_length=2000)),
                ("quorum_count", models.PositiveSmallIntegerField(default=2)),
                ("requires_dual_control_finance", models.BooleanField(default=True)),
                ("is_safeguarding_compartment", models.BooleanField(default=False, editable=False)),
                (
                    "default_sensitivity_tier",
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
                ("mandate_valid_until", models.DateTimeField(blank=True, null=True)),
                (
                    "archived_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "parent_workspace",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="working_groups",
                        to="workspaces.committeeworkspace",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="CommitteeVote",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "choice",
                    models.CharField(
                        choices=[("for", "For"), ("against", "Against"), ("abstain", "Abstain")], max_length=8
                    ),
                ),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "membership",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="votes",
                        to="workspaces.committeemembership",
                    ),
                ),
                (
                    "motion",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="votes",
                        to="workspaces.committeemotion",
                    ),
                ),
                (
                    "voter",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="workspaces.committeeworkspace",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="committeemotion",
            name="workspace",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="motions", to="workspaces.committeeworkspace"
            ),
        ),
        migrations.AddField(
            model_name="committeemembership",
            name="workspace",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="memberships",
                to="workspaces.committeeworkspace",
            ),
        ),
        migrations.CreateModel(
            name="CommitteeConflictRecusal",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("reason", models.CharField(max_length=1000)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "declared_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "motion",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="recusals",
                        to="workspaces.committeemotion",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="recusals",
                        to="workspaces.committeeworkspace",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="BeneficiaryContactLoad",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "channel",
                    models.CharField(
                        choices=[("visit", "Visit"), ("call", "Call"), ("message", "Message"), ("event", "Event")],
                        max_length=16,
                    ),
                ),
                ("contact_on", models.DateField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="committee_contacts",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="contact_loads",
                        to="workspaces.committeeworkspace",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="CrossCommitteeCollaborationLink",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "link_type",
                    models.CharField(
                        choices=[("resource", "Resource"), ("joint_channel", "Joint channel")], max_length=16
                    ),
                ),
                (
                    "resource_type",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("committee_motion", "Committee motion"),
                            ("school_activity_window", "School activity window"),
                        ],
                        max_length=32,
                    ),
                ),
                ("resource_id", models.UUIDField(blank=True, null=True)),
                ("purpose", models.CharField(max_length=1000)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("proposed", "Proposed"),
                            ("source_approved", "Source approved"),
                            ("active", "Active"),
                            ("revoked", "Revoked"),
                        ],
                        default="proposed",
                        max_length=16,
                    ),
                ),
                ("expires_at", models.DateTimeField()),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("revocation_reason", models.CharField(blank=True, max_length=1000)),
                (
                    "accepted_by_target",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "approved_by_source",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "proposed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "revoked_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "source_committee",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="links_given",
                        to="workspaces.committeeworkspace",
                    ),
                ),
                (
                    "target_committee",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="links_received",
                        to="workspaces.committeeworkspace",
                    ),
                ),
            ],
            options={
                "db_table": "workspaces_crosscommitteelink",
            },
        ),
        migrations.CreateModel(
            name="SchoolActivityWindow",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("title", models.CharField(max_length=200)),
                ("note", models.CharField(blank=True, max_length=1000)),
                ("starts_at", models.DateTimeField()),
                ("ends_at", models.DateTimeField()),
                (
                    "state",
                    models.CharField(
                        choices=[("planned", "Planned"), ("confirmed", "Confirmed"), ("cancelled", "Cancelled")],
                        default="planned",
                        max_length=16,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "school",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="schools.school"
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="school_windows",
                        to="workspaces.committeeworkspace",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="WorkspaceResourcePin",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "resource_type",
                    models.CharField(
                        choices=[
                            ("committee_motion", "Committee motion"),
                            ("school_activity_window", "School activity window"),
                        ],
                        max_length=32,
                    ),
                ),
                ("resource_id", models.UUIDField()),
                (
                    "access_mode",
                    models.CharField(choices=[("read", "Read"), ("write", "Write")], default="read", max_length=8),
                ),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("expires_at", models.DateTimeField()),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                (
                    "grant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resource_pins",
                        to="identity.rolegrant",
                    ),
                ),
                (
                    "pinned_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="resource_pins",
                        to="workspaces.committeeworkspace",
                    ),
                ),
            ],
            options={
                "db_table": "workspaces_resourcepin",
            },
        ),
        migrations.AddIndex(
            model_name="committeeworkspace",
            index=models.Index(fields=["name", "id"], name="workspaces_workspace_name_idx"),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_kind", "COMMITTEE")), name="workspaces_workspace_scope_kind"
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(("governance_kind__in", ["board", "standing_committee", "working_group"])),
                name="workspaces_workspace_known_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(("code__regex", "^[A-Z][A-Z0-9]*(-[A-Z0-9]+)*$")),
                name="workspaces_workspace_code_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(("slug__regex", "^[a-z0-9]+(-[a-z0-9]+)*$")), name="workspaces_workspace_slug_shape"
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("name"), models.Value("")),
                    _negated=True,
                ),
                name="workspaces_workspace_name_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(("quorum_count__gte", 2)), name="workspaces_workspace_quorum_minimum"
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("governance_kind", "working_group"),
                        ("mandate_valid_until__isnull", False),
                        ("parent_workspace__isnull", False),
                        models.Q(("parent_workspace", models.F("id")), _negated=True),
                    ),
                    models.Q(
                        models.Q(("governance_kind", "working_group"), _negated=True),
                        ("mandate_valid_until__isnull", True),
                        ("parent_workspace__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="workspaces_workspace_working_group_rules",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("governance_kind", "board"), _negated=True),
                    ("requires_dual_control_finance", True),
                    _connector="OR",
                ),
                name="workspaces_workspace_board_dual_control",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("is_safeguarding_compartment", False),
                    ("default_sensitivity_tier", "safeguarding"),
                    _connector="OR",
                ),
                name="workspaces_workspace_compartment_tier",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(("default_sensitivity_tier__in", ["restricted", "safeguarding", "standard"])),
                name="workspaces_workspace_known_tier",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeworkspace",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="workspaces_workspace_archive_consistent",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeevote",
            constraint=models.CheckConstraint(
                condition=models.Q(("choice__in", ["abstain", "against", "for"])), name="workspaces_vote_known_choice"
            ),
        ),
        migrations.AddConstraint(
            model_name="committeevote",
            constraint=models.UniqueConstraint(fields=("motion", "voter"), name="workspaces_vote_once"),
        ),
        migrations.AddIndex(
            model_name="committeemotion",
            index=models.Index(fields=["workspace", "-created_at", "-id"], name="workspaces_motion_newest_idx"),
        ),
        migrations.AddConstraint(
            model_name="committeemotion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("title"), models.Value("")),
                    _negated=True,
                ),
                name="workspaces_motion_title_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemotion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("category__in", ["finance", "general"]), ("threshold__in", ["simple", "two_thirds"])
                ),
                name="workspaces_motion_known_terms",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemotion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("finalized_at__isnull", True), ("finalized_by__isnull", True), ("status", "open")),
                    models.Q(
                        ("finalized_at__isnull", False),
                        ("finalized_by__isnull", False),
                        ("status__in", ["adopted", "rejected", "withdrawn"]),
                    ),
                    _connector="OR",
                ),
                name="workspaces_motion_decision_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemotion",
            constraint=models.UniqueConstraint(
                fields=("id", "workspace"), name="workspaces_motion_id_workspace_unique"
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemembership",
            constraint=models.CheckConstraint(
                condition=models.Q(("scope_kind", "COMMITTEE")), name="workspaces_membership_scope_kind"
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemembership",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("office__in", ["approver", "chair", "member", "observer", "reviewer", "secretary", "treasurer"])
                ),
                name="workspaces_membership_known_office",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemembership",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("office", "observer"), _negated=True), ("voting_member", False), _connector="OR"
                ),
                name="workspaces_membership_observer_no_vote",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemembership",
            constraint=models.CheckConstraint(
                condition=models.Q(("appointed_by", models.F("user")), _negated=True),
                name="workspaces_membership_not_self_appointed",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemembership",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("seconded_by__isnull", True),
                    models.Q(
                        models.Q(("seconded_by", models.F("user")), _negated=True),
                        models.Q(("seconded_by", models.F("appointed_by")), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="workspaces_membership_seconded_by_another",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemembership",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("ended_at__isnull", True), ("ended_at__gte", models.F("created_at")), _connector="OR"
                ),
                name="workspaces_membership_ends_after_start",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemembership",
            constraint=models.UniqueConstraint(
                condition=models.Q(("ended_at__isnull", True)),
                fields=("workspace", "user"),
                name="workspaces_membership_one_active",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeemembership",
            constraint=models.UniqueConstraint(
                condition=models.Q(("ended_at__isnull", True), ("office", "chair")),
                fields=("workspace",),
                name="workspaces_membership_one_chair",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeconflictrecusal",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("reason"), models.Value("")),
                    _negated=True,
                ),
                name="workspaces_recusal_reason_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="committeeconflictrecusal",
            constraint=models.UniqueConstraint(fields=("motion", "user"), name="workspaces_recusal_once"),
        ),
        migrations.AddIndex(
            model_name="beneficiarycontactload",
            index=models.Index(fields=["beneficiary", "contact_on"], name="workspaces_contact_recent_idx"),
        ),
        migrations.AddConstraint(
            model_name="beneficiarycontactload",
            constraint=models.CheckConstraint(
                condition=models.Q(("channel__in", ["call", "event", "message", "visit"])),
                name="workspaces_contact_known_channel",
            ),
        ),
        migrations.AddIndex(
            model_name="crosscommitteecollaborationlink",
            index=models.Index(
                condition=models.Q(("status", "active")),
                fields=["target_committee", "resource_type"],
                name="workspaces_link_active_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="crosscommitteecollaborationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(("source_committee", models.F("target_committee")), _negated=True),
                name="workspaces_link_two_committees",
            ),
        ),
        migrations.AddConstraint(
            model_name="crosscommitteecollaborationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("link_type", "resource"),
                        ("resource_id__isnull", False),
                        ("resource_type__in", ["committee_motion", "school_activity_window"]),
                    ),
                    models.Q(("link_type", "joint_channel"), ("resource_id__isnull", True), ("resource_type", "")),
                    _connector="OR",
                ),
                name="workspaces_link_names_its_resource",
            ),
        ),
        migrations.AddConstraint(
            model_name="crosscommitteecollaborationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("expires_at__gt", models.F("created_at")),
                    (
                        "expires_at__lte",
                        django.db.models.expressions.CombinedExpression(
                            models.F("created_at"), "+", models.Value(datetime.timedelta(days=180))
                        ),
                    ),
                ),
                name="workspaces_link_time_bounded",
            ),
        ),
        migrations.AddConstraint(
            model_name="crosscommitteecollaborationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("approved_by_source__isnull", True),
                        models.Q(("approved_by_source", models.F("proposed_by")), _negated=True),
                        _connector="OR",
                    ),
                    models.Q(
                        ("accepted_by_target__isnull", True),
                        models.Q(
                            models.Q(("accepted_by_target", models.F("proposed_by")), _negated=True),
                            models.Q(("accepted_by_target", models.F("approved_by_source")), _negated=True),
                        ),
                        _connector="OR",
                    ),
                ),
                name="workspaces_link_three_people",
            ),
        ),
        migrations.AddConstraint(
            model_name="crosscommitteecollaborationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("accepted_by_target__isnull", True),
                        ("approved_by_source__isnull", True),
                        ("status", "proposed"),
                    ),
                    models.Q(
                        ("accepted_by_target__isnull", True),
                        ("approved_by_source__isnull", False),
                        ("status", "source_approved"),
                    ),
                    models.Q(
                        ("accepted_by_target__isnull", False),
                        ("approved_by_source__isnull", False),
                        ("status", "active"),
                    ),
                    ("status", "revoked"),
                    _connector="OR",
                ),
                name="workspaces_link_steps_in_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="crosscommitteecollaborationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("revoked_at__isnull", False), ("revoked_by__isnull", False), ("status", "revoked")),
                    models.Q(
                        models.Q(("status", "revoked"), _negated=True),
                        ("revoked_at__isnull", True),
                        ("revoked_by__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="workspaces_link_revocation_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="crosscommitteecollaborationlink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("purpose"), models.Value("")),
                    _negated=True,
                ),
                name="workspaces_link_purpose_present",
            ),
        ),
        migrations.AddIndex(
            model_name="schoolactivitywindow",
            index=models.Index(fields=["school", "starts_at"], name="workspaces_window_school_idx"),
        ),
        migrations.AddConstraint(
            model_name="schoolactivitywindow",
            constraint=models.CheckConstraint(
                condition=models.Q(("ends_at__gt", models.F("starts_at"))), name="workspaces_window_ends_after_start"
            ),
        ),
        migrations.AddConstraint(
            model_name="schoolactivitywindow",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["cancelled", "confirmed", "planned"])),
                name="workspaces_window_known_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="schoolactivitywindow",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("title"), models.Value("")),
                    _negated=True,
                ),
                name="workspaces_window_title_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="workspaceresourcepin",
            constraint=models.CheckConstraint(
                condition=models.Q(("resource_type__in", ["committee_motion", "school_activity_window"])),
                name="workspaces_pin_known_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="workspaceresourcepin",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("access_mode", "read"),
                    models.Q(("access_mode", "write"), ("resource_type", "school_activity_window")),
                    _connector="OR",
                ),
                name="workspaces_pin_known_mode",
            ),
        ),
        migrations.AddConstraint(
            model_name="workspaceresourcepin",
            constraint=models.UniqueConstraint(
                condition=models.Q(("revoked_at__isnull", True)),
                fields=("grant", "resource_type", "resource_id"),
                name="workspaces_pin_one_active",
            ),
        ),
    ]
