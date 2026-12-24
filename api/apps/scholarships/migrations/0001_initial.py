import uuid

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("beneficiaries", "0003_row_access_and_guards"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ScholarshipApplication",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("reference_code", models.CharField(max_length=32, unique=True)),
                ("enrollment_id", models.UUIDField(blank=True, null=True)),
                ("course_label", models.TextField()),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("DRAFT", "Draft"),
                            ("SUBMITTED", "Submitted"),
                            ("UNDER_REVIEW", "Under review"),
                            ("NEEDS_INFORMATION", "Needs information"),
                            ("DECISION_READY", "Decision ready"),
                            ("APPROVED", "Approved"),
                            ("DECLINED", "Declined"),
                            ("WITHDRAWN", "Withdrawn"),
                        ],
                        default="DRAFT",
                        max_length=24,
                    ),
                ),
                ("current_revision", models.PositiveIntegerField(default=1)),
                ("current_material_revision", models.PositiveIntegerField(default=1)),
                ("received_on", models.DateField(blank=True, null=True)),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("PORTAL", "Portal"),
                            ("STAFF_ENTRY", "Staff entry"),
                            ("HISTORICAL_IMPORT", "Historical import"),
                        ],
                        max_length=24,
                    ),
                ),
                ("provenance_ref", models.TextField(blank=True)),
                ("withdrawal_reason", models.TextField(blank=True)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("portal_version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "beneficiary",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scholarship_applications",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "predecessor_application",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="successors",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ReviewAssignment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("ASSIGNED", "Assigned"),
                            ("CONFLICT_DECLARED", "Conflict declared"),
                            ("REMOVED", "Removed"),
                        ],
                        default="ASSIGNED",
                        max_length=24,
                    ),
                ),
                ("assigned_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("conflict_declared_at", models.DateTimeField(blank=True, null=True)),
                ("conflict_reason", models.TextField(blank=True)),
                ("removed_at", models.DateTimeField(blank=True, null=True)),
                ("removal_reason", models.TextField(blank=True)),
                ("version", models.PositiveIntegerField(default=1)),
                (
                    "assigned_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "removed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reviewer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scholarship_assignments",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assignments",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ApplicationChecklistItem",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("item_key", models.CharField(max_length=48)),
                ("is_required", models.BooleanField(default=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("PENDING", "Pending"),
                            ("RECEIVED", "Received"),
                            ("VERIFIED", "Verified"),
                            ("WAIVED", "Waived"),
                        ],
                        default="PENDING",
                        max_length=16,
                    ),
                ),
                ("evidence_ref", models.TextField(blank=True)),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "verified_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="checklist_items",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ScholarshipConflict",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("reason", models.TextField()),
                ("declared_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "application_state",
                    models.CharField(
                        choices=[
                            ("DRAFT", "Draft"),
                            ("SUBMITTED", "Submitted"),
                            ("UNDER_REVIEW", "Under review"),
                            ("NEEDS_INFORMATION", "Needs information"),
                            ("DECISION_READY", "Decision ready"),
                            ("APPROVED", "Approved"),
                            ("DECLINED", "Declined"),
                            ("WITHDRAWN", "Withdrawn"),
                        ],
                        max_length=24,
                    ),
                ),
                ("application_version", models.PositiveIntegerField()),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="conflicts",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
                (
                    "declared_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scholarship_conflicts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ScholarshipCycle",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("programme_code", models.CharField(default="PSS", max_length=16)),
                ("label", models.CharField(max_length=64)),
                ("normalized_label", models.CharField(max_length=64, unique=True)),
                (
                    "state",
                    models.CharField(
                        choices=[("DRAFT", "Draft"), ("OPEN", "Open"), ("CLOSED", "Closed")],
                        default="DRAFT",
                        max_length=16,
                    ),
                ),
                ("opens_on", models.DateField(blank=True, null=True)),
                ("closes_on", models.DateField(blank=True, null=True)),
                ("min_required_reviews", models.PositiveSmallIntegerField(default=1)),
                ("required_checklist_keys", models.JSONField(blank=True, default=list)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="scholarshipapplication",
            name="cycle",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="applications",
                to="scholarships.scholarshipcycle",
            ),
        ),
        migrations.CreateModel(
            name="ScholarshipDecision",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("revision_number", models.PositiveIntegerField()),
                (
                    "outcome",
                    models.CharField(choices=[("APPROVED", "Approved"), ("DECLINED", "Declined")], max_length=16),
                ),
                ("decided_on", models.DateField(blank=True, null=True)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                (
                    "date_precision",
                    models.CharField(
                        choices=[("EXACT_TIMESTAMP", "Exact timestamp"), ("DATE", "Date"), ("UNKNOWN", "Unknown")],
                        max_length=24,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[("PORTAL", "Portal"), ("HISTORICAL_IMPORT", "Historical import")], max_length=24
                    ),
                ),
                ("provenance_ref", models.TextField(blank=True)),
                ("reason", models.TextField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="decisions",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "supersedes",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="superseded_by",
                        to="scholarships.scholarshipdecision",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ScholarshipAward",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("PENDING_ACTIVATION", "Pending activation"),
                            ("ACTIVE", "Active"),
                            ("ON_HOLD", "On hold"),
                            ("COMPLETED", "Completed"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        default="PENDING_ACTIVATION",
                        max_length=24,
                    ),
                ),
                (
                    "hold_kind",
                    models.CharField(
                        blank=True,
                        choices=[("MANUAL", "Manual"), ("RECONSIDERATION", "Reconsideration")],
                        max_length=24,
                    ),
                ),
                (
                    "pre_hold_state",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("PENDING_ACTIVATION", "Pending activation"),
                            ("ACTIVE", "Active"),
                            ("ON_HOLD", "On hold"),
                            ("COMPLETED", "Completed"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        max_length=24,
                    ),
                ),
                ("activated_at", models.DateTimeField(blank=True, null=True)),
                ("starts_on", models.DateField(blank=True, null=True)),
                ("ends_on", models.DateField(blank=True, null=True)),
                ("amount_minor", models.BigIntegerField(blank=True, null=True)),
                ("currency", models.CharField(blank=True, choices=[("KES", "Kes"), ("USD", "Usd")], max_length=3)),
                ("conditions", models.TextField(blank=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "application",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="award",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "effective_decision",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="scholarships.scholarshipdecision",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="scholarshipapplication",
            name="effective_decision",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="scholarships.scholarshipdecision",
            ),
        ),
        migrations.CreateModel(
            name="AwardTransition",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("sequence", models.PositiveIntegerField()),
                (
                    "from_state",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("PENDING_ACTIVATION", "Pending activation"),
                            ("ACTIVE", "Active"),
                            ("ON_HOLD", "On hold"),
                            ("COMPLETED", "Completed"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "to_state",
                    models.CharField(
                        choices=[
                            ("PENDING_ACTIVATION", "Pending activation"),
                            ("ACTIVE", "Active"),
                            ("ON_HOLD", "On hold"),
                            ("COMPLETED", "Completed"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("CREATE", "Create"),
                            ("ACTIVATE", "Activate"),
                            ("HOLD", "Hold"),
                            ("RECONSIDERATION_HOLD", "Reconsideration hold"),
                            ("RESUME", "Resume"),
                            ("COMPLETE", "Complete"),
                            ("CANCEL", "Cancel"),
                        ],
                        max_length=24,
                    ),
                ),
                ("reason", models.TextField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "award",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="transitions",
                        to="scholarships.scholarshipaward",
                    ),
                ),
                (
                    "related_decision",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="scholarships.scholarshipdecision",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ScholarshipReview",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("revision_number", models.PositiveIntegerField()),
                (
                    "recommendation",
                    models.CharField(choices=[("AWARD", "Award"), ("DECLINE", "Decline")], max_length=16),
                ),
                ("rationale", models.TextField()),
                ("submitted_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reviews",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
                (
                    "assignment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reviews",
                        to="scholarships.reviewassignment",
                    ),
                ),
                (
                    "reviewer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "supersedes",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="superseded_by",
                        to="scholarships.scholarshipreview",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="scholarshipdecision",
            name="supporting_review",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="scholarships.scholarshipreview",
            ),
        ),
        migrations.CreateModel(
            name="ScholarshipRevision",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("revision_number", models.PositiveIntegerField()),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("INITIAL", "Initial"),
                            ("AMENDMENT", "Amendment"),
                            ("INFORMATION_REQUESTED", "Information requested"),
                            ("INFORMATION_RECORDED", "Information recorded"),
                            ("RECONSIDERATION", "Reconsideration"),
                        ],
                        max_length=24,
                    ),
                ),
                ("is_material", models.BooleanField()),
                ("course_label_snapshot", models.TextField()),
                ("summary", models.TextField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "application",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="revisions",
                        to="scholarships.scholarshipapplication",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="reviewassignment",
            index=models.Index(fields=["reviewer", "state"], name="scholarships_assign_reviewer"),
        ),
        migrations.AddConstraint(
            model_name="reviewassignment",
            constraint=models.UniqueConstraint(fields=("application", "reviewer"), name="scholarships_assignment_once"),
        ),
        migrations.AddConstraint(
            model_name="reviewassignment",
            constraint=models.UniqueConstraint(
                fields=("id", "application", "reviewer"), name="scholarships_assignment_key"
            ),
        ),
        migrations.AddConstraint(
            model_name="reviewassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["ASSIGNED", "CONFLICT_DECLARED", "REMOVED"])),
                name="scholarships_assignment_known_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="reviewassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("conflict_declared_at__isnull", False),
                        ("state", "CONFLICT_DECLARED"),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("conflict_reason"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    models.Q(
                        models.Q(("state", "CONFLICT_DECLARED"), _negated=True),
                        ("conflict_declared_at__isnull", True),
                        ("conflict_reason", ""),
                    ),
                    _connector="OR",
                ),
                name="scholarships_assignment_conflict_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="reviewassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("state", "REMOVED"), _negated=True),
                    models.Q(
                        ("removed_at__isnull", False),
                        ("removed_by__isnull", False),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("removal_reason"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    _connector="OR",
                ),
                name="scholarships_assignment_removal_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="reviewassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)), name="scholarships_assignment_version_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="reviewassignment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("conflict_reason", ""), ("conflict_reason__startswith", "gAAAA"), _connector="OR"),
                    models.Q(("removal_reason", ""), ("removal_reason__startswith", "gAAAA"), _connector="OR"),
                ),
                name="scholarships_assignment_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="applicationchecklistitem",
            constraint=models.UniqueConstraint(
                fields=("application", "item_key"), name="scholarships_checklist_item_once"
            ),
        ),
        migrations.AddConstraint(
            model_name="applicationchecklistitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("status__in", ["VERIFIED", "WAIVED"]),
                        ("verified_at__isnull", False),
                        ("verified_by__isnull", False),
                    ),
                    models.Q(
                        models.Q(("status__in", ["VERIFIED", "WAIVED"]), _negated=True),
                        ("verified_at__isnull", True),
                        ("verified_by__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="scholarships_checklist_verifier_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="applicationchecklistitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["PENDING", "RECEIVED", "VERIFIED", "WAIVED"])),
                name="scholarships_checklist_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="applicationchecklistitem",
            constraint=models.CheckConstraint(
                condition=models.Q(("evidence_ref", ""), ("evidence_ref__startswith", "gAAAA"), _connector="OR"),
                name="scholarships_checklist_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipconflict",
            constraint=models.UniqueConstraint(fields=("application", "user"), name="scholarships_conflict_once"),
        ),
        migrations.AddConstraint(
            model_name="scholarshipconflict",
            constraint=models.CheckConstraint(
                condition=models.Q(("reason", ""), ("reason__startswith", "gAAAA"), _connector="OR"),
                name="scholarships_conflict_text_sealed",
            ),
        ),
        migrations.AddIndex(
            model_name="scholarshipcycle",
            index=models.Index(fields=["state", "closes_on"], name="scholarships_cycle_state_idx"),
        ),
        migrations.AddConstraint(
            model_name="scholarshipcycle",
            constraint=models.CheckConstraint(
                condition=models.Q(("programme_code", "PSS")), name="scholarships_cycle_known_programme"
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipcycle",
            constraint=models.CheckConstraint(
                condition=models.Q(("min_required_reviews__gte", 1), ("min_required_reviews__lte", 10)),
                name="scholarships_cycle_review_count",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipcycle",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("opens_on__isnull", True),
                    ("closes_on__isnull", True),
                    ("opens_on__lte", models.F("closes_on")),
                    _connector="OR",
                ),
                name="scholarships_cycle_opens_before_it_closes",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipcycle",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["CLOSED", "DRAFT", "OPEN"])), name="scholarships_cycle_known_state"
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipcycle",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)), name="scholarships_cycle_version_positive"
            ),
        ),
        migrations.AddIndex(
            model_name="scholarshipaward",
            index=models.Index(fields=["state", "starts_on", "ends_on"], name="scholarships_award_state_idx"),
        ),
        migrations.AddIndex(
            model_name="scholarshipaward",
            index=models.Index(fields=["-created_at", "-id"], name="scholarships_award_newest_idx"),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("ends_on__isnull", True),
                    ("starts_on__isnull", True),
                    ("ends_on__gte", models.F("starts_on")),
                    _connector="OR",
                ),
                name="scholarships_award_ends_after_start",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("amount_minor__isnull", True), ("currency", "")),
                    models.Q(
                        ("amount_minor__gt", 0), ("amount_minor__isnull", False), ("currency__in", ["KES", "USD"])
                    ),
                    _connector="OR",
                ),
                name="scholarships_award_amount_and_currency",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("state", "ON_HOLD"),
                        ("hold_kind__in", ["MANUAL", "RECONSIDERATION"]),
                        ("pre_hold_state__in", ["ACTIVE", "PENDING_ACTIVATION"]),
                    ),
                    models.Q(models.Q(("state", "ON_HOLD"), _negated=True), ("hold_kind", ""), ("pre_hold_state", "")),
                    _connector="OR",
                ),
                name="scholarships_award_hold_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("state", "ACTIVE"), _negated=True),
                    models.Q(
                        ("activated_at__isnull", False),
                        ("ends_on__isnull", False),
                        ("starts_on__isnull", False),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("conditions"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    _connector="OR",
                ),
                name="scholarships_award_active_is_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("state", "COMPLETED"), _negated=True), ("activated_at__isnull", False), _connector="OR"
                ),
                name="scholarships_award_completed_was_active",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("state", "PENDING_ACTIVATION"), _negated=True),
                    ("activated_at__isnull", True),
                    _connector="OR",
                ),
                name="scholarships_award_pending_never_active",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("state__in", ["ACTIVE", "CANCELLED", "COMPLETED", "ON_HOLD", "PENDING_ACTIVATION"]),
                    ("version__gte", 1),
                ),
                name="scholarships_award_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(("conditions", ""), ("conditions__startswith", "gAAAA"), _connector="OR"),
                name="scholarships_award_text_sealed",
            ),
        ),
        migrations.AddIndex(
            model_name="scholarshipapplication",
            index=models.Index(fields=["beneficiary"], name="scholarships_app_graduate_idx"),
        ),
        migrations.AddIndex(
            model_name="scholarshipapplication",
            index=models.Index(fields=["cycle", "state"], name="scholarships_app_cycle_idx"),
        ),
        migrations.AddIndex(
            model_name="scholarshipapplication",
            index=models.Index(fields=["-created_at", "-id"], name="scholarships_app_newest_idx"),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.UniqueConstraint(
                condition=models.Q(("archived_at__isnull", True)),
                fields=("cycle", "beneficiary"),
                name="scholarships_application_one_per_cycle",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.UniqueConstraint(
                fields=("beneficiary", "id"), name="scholarships_application_graduate_key"
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("current_material_revision__gte", 1),
                    ("current_material_revision__lte", models.F("current_revision")),
                ),
                name="scholarships_application_revision_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("state__in", ["APPROVED", "DECLINED"]), ("effective_decision__isnull", False)),
                    models.Q(
                        models.Q(("state__in", ["APPROVED", "DECLINED"]), _negated=True),
                        ("effective_decision__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="scholarships_application_decided_by_decision",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("state", "WITHDRAWN"),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("withdrawal_reason"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    models.Q(models.Q(("state", "WITHDRAWN"), _negated=True), ("withdrawal_reason", "")),
                    _connector="OR",
                ),
                name="scholarships_application_withdrawal_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("state__in", ["DRAFT", "WITHDRAWN"]), ("received_on__isnull", False), _connector="OR"
                ),
                name="scholarships_application_received_once_sent",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("predecessor_application__isnull", True),
                    models.Q(("predecessor_application", models.F("id")), _negated=True),
                    _connector="OR",
                ),
                name="scholarships_application_not_own_predecessor",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("source", "HISTORICAL_IMPORT"), _negated=True),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("provenance_ref"), models.Value("")
                        ),
                        _negated=True,
                    ),
                    _connector="OR",
                ),
                name="scholarships_application_import_provenance",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "state__in",
                        [
                            "APPROVED",
                            "DECISION_READY",
                            "DECLINED",
                            "DRAFT",
                            "NEEDS_INFORMATION",
                            "SUBMITTED",
                            "UNDER_REVIEW",
                            "WITHDRAWN",
                        ],
                    ),
                    ("source__in", ["HISTORICAL_IMPORT", "PORTAL", "STAFF_ENTRY"]),
                ),
                name="scholarships_application_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(("version__gte", 1)), name="scholarships_application_version_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipapplication",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("course_label", ""), ("course_label__startswith", "gAAAA"), _connector="OR"),
                    models.Q(("withdrawal_reason", ""), ("withdrawal_reason__startswith", "gAAAA"), _connector="OR"),
                    models.Q(("provenance_ref", ""), ("provenance_ref__startswith", "gAAAA"), _connector="OR"),
                ),
                name="scholarships_application_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="awardtransition",
            constraint=models.UniqueConstraint(fields=("award", "sequence"), name="scholarships_transition_sequence"),
        ),
        migrations.AddConstraint(
            model_name="awardtransition",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("action", "CREATE"), ("from_state", ""), ("sequence", 1), ("to_state", "PENDING_ACTIVATION")
                    ),
                    models.Q(
                        ("sequence__gt", 1),
                        models.Q(("action", "CREATE"), _negated=True),
                        ("from_state__in", ["ACTIVE", "CANCELLED", "COMPLETED", "ON_HOLD", "PENDING_ACTIVATION"]),
                    ),
                    _connector="OR",
                ),
                name="scholarships_transition_starts_with_create",
            ),
        ),
        migrations.AddConstraint(
            model_name="awardtransition",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("to_state__in", ["ACTIVE", "CANCELLED", "COMPLETED", "ON_HOLD", "PENDING_ACTIVATION"]),
                    (
                        "action__in",
                        ["ACTIVATE", "CANCEL", "COMPLETE", "CREATE", "HOLD", "RECONSIDERATION_HOLD", "RESUME"],
                    ),
                ),
                name="scholarships_transition_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="awardtransition",
            constraint=models.CheckConstraint(
                condition=models.Q(("reason", ""), ("reason__startswith", "gAAAA"), _connector="OR"),
                name="scholarships_transition_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipreview",
            constraint=models.UniqueConstraint(
                fields=("assignment", "revision_number"), name="scholarships_review_once"
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipreview",
            constraint=models.UniqueConstraint(
                condition=models.Q(("supersedes__isnull", False)),
                fields=("supersedes",),
                name="scholarships_review_superseded_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipreview",
            constraint=models.UniqueConstraint(fields=("assignment", "id"), name="scholarships_review_assignment_key"),
        ),
        migrations.AddConstraint(
            model_name="scholarshipreview",
            constraint=models.UniqueConstraint(
                fields=("application", "id"), name="scholarships_review_application_key"
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipreview",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("supersedes__isnull", True),
                    models.Q(("supersedes", models.F("id")), _negated=True),
                    _connector="OR",
                ),
                name="scholarships_review_not_own_successor",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipreview",
            constraint=models.CheckConstraint(
                condition=models.Q(("recommendation__in", ["AWARD", "DECLINE"]), ("revision_number__gte", 1)),
                name="scholarships_review_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipreview",
            constraint=models.CheckConstraint(
                condition=models.Q(("rationale", ""), ("rationale__startswith", "gAAAA"), _connector="OR"),
                name="scholarships_review_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.UniqueConstraint(
                fields=("application", "revision_number"), name="scholarships_decision_once"
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.UniqueConstraint(fields=("id", "application"), name="scholarships_decision_key"),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.UniqueConstraint(
                condition=models.Q(("supersedes__isnull", False)),
                fields=("supersedes",),
                name="scholarships_decision_superseded_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("supersedes__isnull", True),
                    models.Q(("supersedes", models.F("id")), _negated=True),
                    _connector="OR",
                ),
                name="scholarships_decision_not_own_successor",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("source", "PORTAL"), _negated=True),
                    models.Q(
                        ("date_precision", "EXACT_TIMESTAMP"),
                        ("decided_at__isnull", False),
                        ("decided_by__isnull", False),
                        ("decided_on__isnull", True),
                        ("supporting_review__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="scholarships_decision_recorded_here",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("source", "HISTORICAL_IMPORT"), _negated=True),
                    models.Q(
                        ("decided_by__isnull", True),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("provenance_ref"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    _connector="OR",
                ),
                name="scholarships_decision_imported",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("date_precision", "EXACT_TIMESTAMP"),
                        ("decided_at__isnull", False),
                        ("decided_on__isnull", True),
                    ),
                    models.Q(("date_precision", "DATE"), ("decided_at__isnull", True), ("decided_on__isnull", False)),
                    models.Q(("date_precision", "UNKNOWN"), ("decided_at__isnull", True), ("decided_on__isnull", True)),
                    _connector="OR",
                ),
                name="scholarships_decision_date_precision",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("outcome__in", ["APPROVED", "DECLINED"]), ("source__in", ["HISTORICAL_IMPORT", "PORTAL"])
                ),
                name="scholarships_decision_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipdecision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("reason", ""), ("reason__startswith", "gAAAA"), _connector="OR"),
                    models.Q(("provenance_ref", ""), ("provenance_ref__startswith", "gAAAA"), _connector="OR"),
                ),
                name="scholarships_decision_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshiprevision",
            constraint=models.UniqueConstraint(
                fields=("application", "revision_number"), name="scholarships_revision_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshiprevision",
            constraint=models.CheckConstraint(
                condition=models.Q(("revision_number__gte", 1), ("revision_number__lte", 50)),
                name="scholarships_revision_within_limit",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshiprevision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        ["AMENDMENT", "INFORMATION_RECORDED", "INFORMATION_REQUESTED", "INITIAL", "RECONSIDERATION"],
                    )
                ),
                name="scholarships_revision_known_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshiprevision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("course_label_snapshot", ""), ("course_label_snapshot__startswith", "gAAAA"), _connector="OR"
                    ),
                    models.Q(("summary", ""), ("summary__startswith", "gAAAA"), _connector="OR"),
                ),
                name="scholarships_revision_text_sealed",
            ),
        ),
    ]
