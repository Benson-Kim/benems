import uuid

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import apps.finance.models.fields


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("beneficiaries", "0003_row_access_and_guards"),
        ("documents", "0005_graduate_scope_policy"),
        ("schools", "0002_row_access"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EventBudgetLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("event_id", models.UUIDField()),
                ("event_scope_kind", models.CharField(default="EVENT", editable=False, max_length=32)),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("TRAVEL", "Travel"),
                            ("ACCOMMODATION", "Accommodation"),
                            ("MEALS", "Meals"),
                            ("VENUE", "Venue"),
                            ("MATERIALS", "Materials"),
                            ("SUPPORT", "Support"),
                            ("OTHER", "Other"),
                        ],
                        max_length=16,
                    ),
                ),
                ("description", models.CharField(max_length=300)),
                ("currency", models.CharField(choices=[("KES", "Kes"), ("USD", "Usd")], max_length=3)),
                ("planned_minor", models.BigIntegerField()),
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
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="FinancialRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("event_id", models.UUIDField()),
                ("event_scope_kind", models.CharField(default="EVENT", editable=False, max_length=32)),
                ("kind", models.CharField(choices=[("EXPENSE", "Expense"), ("INCOME", "Income")], max_length=8)),
                ("description", models.CharField(max_length=300)),
                ("counterparty", models.CharField(max_length=150)),
                ("reference", models.CharField(blank=True, max_length=64)),
                ("currency", models.CharField(choices=[("KES", "Kes"), ("USD", "Usd")], max_length=3)),
                ("amount_minor", models.BigIntegerField()),
                ("occurred_on", models.DateField()),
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
                    "budget_line",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="records",
                        to="finance.eventbudgetline",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "receipt_document",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="documents.document",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="FundPool",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("archive_reason", models.CharField(blank=True, max_length=500)),
                ("code", models.CharField(max_length=32)),
                ("name", models.CharField(max_length=150)),
                ("currency", models.CharField(choices=[("KES", "Kes"), ("USD", "Usd")], max_length=3)),
                ("balance_minor", models.BigIntegerField(default=0)),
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
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="FundPoolWithdrawal",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("currency", models.CharField(choices=[("KES", "Kes"), ("USD", "Usd")], max_length=3)),
                ("amount_minor", models.BigIntegerField()),
                ("purpose", models.CharField(max_length=300)),
                ("reference", models.CharField(blank=True, max_length=64)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("PENDING", "Pending"),
                            ("APPROVED", "Approved"),
                            ("REJECTED", "Rejected"),
                            ("EXECUTED", "Executed"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        default="PENDING",
                        max_length=16,
                    ),
                ),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("decision_note", models.CharField(blank=True, max_length=300)),
                ("executed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "executed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "fund_pool",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="withdrawals", to="finance.fundpool"
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="MissionAllocation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("archived_at", models.DateTimeField(blank=True, null=True)),
                ("event_id", models.UUIDField()),
                ("event_scope_kind", models.CharField(default="EVENT", editable=False, max_length=32)),
                (
                    "recipient_kind",
                    models.CharField(
                        choices=[("BENEFICIARY", "Beneficiary"), ("SCHOOL", "School"), ("NEED", "Need")], max_length=16
                    ),
                ),
                ("need_label", models.CharField(blank=True, max_length=80)),
                ("recipient_count", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "support_kind",
                    models.CharField(choices=[("SCHOLARSHIP", "Scholarship"), ("SUPPORT", "Support")], max_length=16),
                ),
                ("description", models.TextField()),
                ("currency", models.CharField(choices=[("KES", "Kes"), ("USD", "Usd")], max_length=3)),
                ("amount_minor", models.BigIntegerField()),
                (
                    "status",
                    models.CharField(
                        choices=[("DRAFT", "Draft"), ("APPROVED", "Approved"), ("DISBURSED", "Disbursed")],
                        default="DRAFT",
                        max_length=16,
                    ),
                ),
                ("drafted_by_ids", apps.finance.models.fields.UuidListField(default=list, editable=False)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("withdrawn_at", models.DateTimeField(blank=True, null=True)),
                ("withdrawal_reason", models.TextField(blank=True)),
                ("disbursed_at", models.DateTimeField(blank=True, null=True)),
                ("disbursement_reference", models.CharField(blank=True, max_length=64)),
                ("archive_reason", models.TextField(blank=True)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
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
                    "beneficiary",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="mission_allocations",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "budget_line",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="allocations",
                        to="finance.eventbudgetline",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "disbursed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "school",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="schools.school",
                    ),
                ),
                (
                    "withdrawn_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="FundMovement",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("transfer_group_id", models.UUIDField(db_index=True)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("POOL_DEPOSIT", "Pool deposit"),
                            ("POOL_WITHDRAWAL", "Pool withdrawal"),
                            ("POOL_ALLOCATION_DEBIT", "Pool allocation debit"),
                            ("ALLOCATION_DISBURSEMENT", "Allocation disbursement"),
                        ],
                        max_length=24,
                    ),
                ),
                ("event_id", models.UUIDField(blank=True, null=True)),
                ("event_scope_kind", models.CharField(blank=True, max_length=32, null=True)),
                ("currency", models.CharField(choices=[("KES", "Kes"), ("USD", "Usd")], max_length=3)),
                ("delta_minor", models.BigIntegerField()),
                ("reference", models.CharField(blank=True, max_length=64)),
                ("recorded_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "recorded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "fund_pool",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movements",
                        to="finance.fundpool",
                    ),
                ),
                (
                    "withdrawal",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movements",
                        to="finance.fundpoolwithdrawal",
                    ),
                ),
                (
                    "allocation",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movements",
                        to="finance.missionallocation",
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="eventbudgetline",
            index=models.Index(fields=["event_id", "created_at", "id"], name="finance_line_by_event"),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(("event_scope_kind", "EVENT")), name="finance_line_names_an_event"
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.UniqueConstraint(
                fields=("id", "event_id", "currency"), name="finance_line_id_event_currency"
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("category__in", ["ACCOMMODATION", "MATERIALS", "MEALS", "OTHER", "SUPPORT", "TRAVEL", "VENUE"]),
                    ("currency__in", ["KES", "USD"]),
                ),
                name="finance_line_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("description"), models.Value("")
                    ),
                    _negated=True,
                ),
                name="finance_line_description_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(("planned_minor__gt", 0), ("planned_minor__lte", 9007199254740991)),
                name="finance_line_planned_in_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="finance_line_archive_state",
            ),
        ),
        migrations.AddIndex(
            model_name="financialrecord",
            index=models.Index(fields=["event_id", "-occurred_on", "-id"], name="finance_record_by_event"),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(("event_scope_kind", "EVENT")), name="finance_record_names_an_event"
            ),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["EXPENSE", "INCOME"]), ("currency__in", ["KES", "USD"])),
                name="finance_record_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("description"), models.Value("")
                        ),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("counterparty"), models.Value("")
                        ),
                        _negated=True,
                    ),
                ),
                name="finance_record_text_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount_minor__gt", 0), ("amount_minor__lte", 9007199254740991)),
                name="finance_record_amount_in_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind", "EXPENSE"), ("budget_line__isnull", True), _connector="OR"),
                name="finance_record_only_expenses_use_lines",
            ),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.UniqueConstraint(
                models.F("event_id"),
                django.db.models.functions.text.Lower(django.db.models.functions.text.Trim("reference")),
                condition=models.Q(
                    ("archived_at__isnull", True),
                    models.Q(
                        django.db.models.lookups.Exact(
                            django.db.models.functions.text.Trim("reference"), models.Value("")
                        ),
                        _negated=True,
                    ),
                ),
                name="finance_record_unique_ref_per_event",
            ),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.UniqueConstraint(
                condition=models.Q(("receipt_document__isnull", False)),
                fields=("receipt_document",),
                name="finance_record_unique_receipt",
            ),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="finance_record_archive_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.UniqueConstraint(fields=("code",), name="finance_pool_unique_code"),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.UniqueConstraint(fields=("id", "currency"), name="finance_pool_id_currency"),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        django.db.models.lookups.Exact(django.db.models.functions.text.Trim("code"), models.Value("")),
                        _negated=True,
                    ),
                    ("code", django.db.models.functions.text.Upper(django.db.models.functions.text.Trim("code"))),
                ),
                name="finance_pool_code_upper_and_trimmed",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("name"), models.Value("")),
                    _negated=True,
                ),
                name="finance_pool_name_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.CheckConstraint(
                condition=models.Q(("currency__in", ["KES", "USD"])), name="finance_pool_known_currency"
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.CheckConstraint(
                condition=models.Q(("balance_minor__gte", 0), ("balance_minor__lte", 9007199254740991)),
                name="finance_pool_balance_in_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.CheckConstraint(
                condition=models.Q(("archived_at__isnull", True), ("balance_minor", 0), _connector="OR"),
                name="finance_pool_archived_is_empty",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="finance_pool_archive_state",
            ),
        ),
        migrations.AddIndex(
            model_name="fundpoolwithdrawal",
            index=models.Index(fields=["fund_pool", "-created_at", "-id"], name="finance_withdrawal_by_pool"),
        ),
        migrations.AddConstraint(
            model_name="fundpoolwithdrawal",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount_minor__gt", 0), ("amount_minor__lte", 9007199254740991)),
                name="finance_withdrawal_amount_in_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpoolwithdrawal",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("currency__in", ["KES", "USD"]),
                    ("status__in", ["APPROVED", "CANCELLED", "EXECUTED", "PENDING", "REJECTED"]),
                ),
                name="finance_withdrawal_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpoolwithdrawal",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("purpose"), models.Value("")),
                    _negated=True,
                ),
                name="finance_withdrawal_purpose_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpoolwithdrawal",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approved_by__isnull", True),
                    models.Q(("approved_by", models.F("requested_by")), _negated=True),
                    _connector="OR",
                ),
                name="finance_withdrawal_decided_by_another",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpoolwithdrawal",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("executed_by__isnull", True),
                    models.Q(
                        models.Q(("executed_by", models.F("approved_by")), _negated=True),
                        models.Q(("executed_by", models.F("requested_by")), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="finance_withdrawal_paid_by_a_third",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpoolwithdrawal",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("status", "PENDING"),
                        ("approved_at__isnull", True),
                        ("approved_by__isnull", True),
                        ("executed_at__isnull", True),
                        ("executed_by__isnull", True),
                    ),
                    models.Q(
                        ("status", "APPROVED"),
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                        ("executed_at__isnull", True),
                        ("executed_by__isnull", True),
                    ),
                    models.Q(
                        ("status", "REJECTED"),
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                        ("executed_at__isnull", True),
                        ("executed_by__isnull", True),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("decision_note"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    models.Q(
                        ("status", "EXECUTED"),
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                        ("executed_at__isnull", False),
                        ("executed_by__isnull", False),
                    ),
                    models.Q(
                        ("status", "CANCELLED"),
                        models.Q(
                            models.Q(("approved_at__isnull", False), ("approved_by__isnull", False)),
                            models.Q(("approved_at__isnull", True), ("approved_by__isnull", True)),
                            _connector="OR",
                        ),
                        ("executed_at__isnull", True),
                        ("executed_by__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="finance_withdrawal_state_recorded",
            ),
        ),
        migrations.AddIndex(
            model_name="missionallocation",
            index=models.Index(fields=["event_id", "-created_at", "-id"], name="finance_allocation_by_event"),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(("event_scope_kind", "EVENT")), name="finance_allocation_names_an_event"
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("recipient_kind__in", ["BENEFICIARY", "NEED", "SCHOOL"]),
                    ("support_kind__in", ["SCHOLARSHIP", "SUPPORT"]),
                    ("currency__in", ["KES", "USD"]),
                    ("status__in", ["APPROVED", "DISBURSED", "DRAFT"]),
                ),
                name="finance_allocation_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("beneficiary__isnull", False),
                        ("need_label", ""),
                        ("recipient_count__isnull", True),
                        ("recipient_kind", "BENEFICIARY"),
                        ("school__isnull", True),
                    ),
                    models.Q(
                        ("beneficiary__isnull", True),
                        ("need_label", ""),
                        ("recipient_count__gt", 0),
                        ("recipient_count__isnull", False),
                        ("recipient_kind", "SCHOOL"),
                        ("school__isnull", False),
                    ),
                    models.Q(
                        ("beneficiary__isnull", True),
                        ("recipient_count__gt", 0),
                        ("recipient_count__isnull", False),
                        ("recipient_kind", "NEED"),
                        ("school__isnull", True),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("need_label"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    _connector="OR",
                ),
                name="finance_allocation_one_recipient",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("description"), models.Value("")
                    ),
                    _negated=True,
                ),
                name="finance_allocation_description_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("recipient_kind", "BENEFICIARY"), _negated=True),
                    models.Q(
                        models.Q(
                            ("description", ""),
                            ("description__startswith", "gAAAA"),
                            ("description", "[erased]"),
                            _connector="OR",
                        ),
                        models.Q(
                            ("withdrawal_reason", ""),
                            ("withdrawal_reason__startswith", "gAAAA"),
                            ("withdrawal_reason", "[erased]"),
                            _connector="OR",
                        ),
                        models.Q(
                            ("archive_reason", ""),
                            ("archive_reason__startswith", "gAAAA"),
                            ("archive_reason", "[erased]"),
                            _connector="OR",
                        ),
                    ),
                    _connector="OR",
                ),
                name="finance_allocation_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount_minor__gt", 0), ("amount_minor__lte", 9007199254740991)),
                name="finance_allocation_amount_in_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.UniqueConstraint(
                condition=models.Q(("archived_at__isnull", True), ("recipient_kind", "BENEFICIARY")),
                fields=("event_id", "beneficiary", "support_kind"),
                name="finance_allocation_one_active_beneficiary_support",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.UniqueConstraint(
                fields=("id", "event_id", "currency"), name="finance_allocation_id_event_currency"
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("status", "DRAFT"),
                        ("approved_at__isnull", True),
                        ("approved_by__isnull", True),
                        ("disbursed_at__isnull", True),
                        ("disbursed_by__isnull", True),
                        ("disbursement_reference", ""),
                    ),
                    models.Q(
                        ("archived_at__isnull", True),
                        ("status", "APPROVED"),
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                        ("disbursed_at__isnull", True),
                        ("disbursed_by__isnull", True),
                        ("disbursement_reference", ""),
                    ),
                    models.Q(
                        ("archived_at__isnull", True),
                        ("status", "DISBURSED"),
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                        ("disbursed_at__isnull", False),
                        ("disbursed_by__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="finance_allocation_state_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("disbursed_by__isnull", True),
                    models.Q(("disbursed_by", models.F("approved_by")), _negated=True),
                    _connector="OR",
                ),
                name="finance_allocation_paid_by_another",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("withdrawal_reason", ""), ("withdrawn_at__isnull", True), ("withdrawn_by__isnull", True)),
                    models.Q(
                        ("withdrawn_at__isnull", False),
                        ("withdrawn_by__isnull", False),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("withdrawal_reason"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    _connector="OR",
                ),
                name="finance_allocation_withdrawal_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("archived_at__isnull", True), ("archive_reason", "")),
                    models.Q(("archived_at__isnull", False), models.Q(("archive_reason", ""), _negated=True)),
                    _connector="OR",
                ),
                name="finance_allocation_archive_state",
            ),
        ),
        migrations.AddIndex(
            model_name="fundmovement",
            index=models.Index(fields=["fund_pool", "-recorded_at", "-id"], name="finance_movement_by_pool"),
        ),
        migrations.AddIndex(
            model_name="fundmovement",
            index=models.Index(fields=["event_id", "-recorded_at", "-id"], name="finance_movement_by_event"),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        ["ALLOCATION_DISBURSEMENT", "POOL_ALLOCATION_DEBIT", "POOL_DEPOSIT", "POOL_WITHDRAWAL"],
                    ),
                    ("currency__in", ["KES", "USD"]),
                ),
                name="finance_movement_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("delta_minor", 0), _negated=True),
                    ("delta_minor__gte", -9007199254740991),
                    ("delta_minor__lte", 9007199254740991),
                ),
                name="finance_movement_delta_in_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("allocation__isnull", True),
                        ("delta_minor__gt", 0),
                        ("kind", "POOL_DEPOSIT"),
                        ("withdrawal__isnull", True),
                        ("event_id__isnull", True),
                        ("event_scope_kind__isnull", True),
                        ("fund_pool__isnull", False),
                    ),
                    models.Q(
                        ("allocation__isnull", True),
                        ("delta_minor__lt", 0),
                        ("kind", "POOL_WITHDRAWAL"),
                        ("withdrawal__isnull", False),
                        ("event_id__isnull", True),
                        ("event_scope_kind__isnull", True),
                        ("fund_pool__isnull", False),
                    ),
                    models.Q(
                        ("allocation__isnull", False),
                        ("delta_minor__lt", 0),
                        ("kind", "POOL_ALLOCATION_DEBIT"),
                        ("withdrawal__isnull", True),
                        ("event_id__isnull", True),
                        ("event_scope_kind__isnull", True),
                        ("fund_pool__isnull", False),
                    ),
                    models.Q(
                        ("allocation__isnull", False),
                        ("delta_minor__gt", 0),
                        ("kind", "ALLOCATION_DISBURSEMENT"),
                        ("withdrawal__isnull", True),
                        ("event_id__isnull", False),
                        ("event_scope_kind", "EVENT"),
                        ("fund_pool__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="finance_movement_leg_shape",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.UniqueConstraint(
                condition=models.Q(("kind", "ALLOCATION_DISBURSEMENT")),
                fields=("allocation",),
                name="finance_movement_one_disbursement",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.UniqueConstraint(
                condition=models.Q(("kind", "POOL_ALLOCATION_DEBIT")),
                fields=("allocation",),
                name="finance_movement_one_debit",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.UniqueConstraint(
                condition=models.Q(("kind", "POOL_WITHDRAWAL")),
                fields=("withdrawal",),
                name="finance_movement_one_withdrawal",
            ),
        ),
    ]
