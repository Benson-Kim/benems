import uuid

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0002_finance_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ChartOfAccount",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("code", models.CharField(max_length=24)),
                ("name", models.CharField(max_length=150)),
                (
                    "account_type",
                    models.CharField(
                        choices=[
                            ("ASSET", "Asset"),
                            ("LIABILITY", "Liability"),
                            ("NET_ASSETS", "Net assets"),
                            ("REVENUE", "Revenue"),
                            ("EXPENSE", "Expense"),
                        ],
                        max_length=16,
                    ),
                ),
                ("normal_balance", models.CharField(choices=[("DEBIT", "Debit"), ("CREDIT", "Credit")], max_length=8)),
                (
                    "net_asset_class",
                    models.CharField(
                        choices=[
                            ("WITHOUT_DONOR_RESTRICTIONS", "Without donor restrictions"),
                            ("WITH_DONOR_RESTRICTIONS", "With donor restrictions"),
                            ("NOT_APPLICABLE", "Not applicable"),
                        ],
                        default="NOT_APPLICABLE",
                        max_length=32,
                    ),
                ),
                (
                    "functional_expense_class",
                    models.CharField(
                        choices=[
                            ("PROGRAMME_SERVICES", "Programme services"),
                            ("MANAGEMENT_AND_GENERAL", "Management and general"),
                            ("FUNDRAISING", "Fundraising"),
                            ("NOT_APPLICABLE", "Not applicable"),
                        ],
                        default="NOT_APPLICABLE",
                        max_length=32,
                    ),
                ),
                (
                    "currency_lock",
                    models.CharField(
                        blank=True,
                        choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")],
                        max_length=3,
                    ),
                ),
                ("is_posting_allowed", models.BooleanField(default=True)),
                ("is_system_control", models.BooleanField(default=False)),
                (
                    "parent",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="children",
                        to="finance.chartofaccount",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="FiscalPeriod",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("number", models.PositiveSmallIntegerField()),
                ("starts_on", models.DateField()),
                ("ends_on", models.DateField()),
                (
                    "status",
                    models.CharField(
                        choices=[("OPEN", "Open"), ("SOFT_CLOSE", "Soft close"), ("HARD_CLOSED", "Hard closed")],
                        default="OPEN",
                        max_length=16,
                    ),
                ),
                ("soft_closed_at", models.DateTimeField(blank=True, null=True)),
                ("close_requested_at", models.DateTimeField(blank=True, null=True)),
                ("hard_closed_at", models.DateTimeField(blank=True, null=True)),
                ("reopen_expires_at", models.DateTimeField(blank=True, null=True)),
                (
                    "close_requested_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "hard_closed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "soft_closed_by",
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
            name="FiscalPeriodReopenApproval",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("reason", models.CharField(max_length=300)),
                ("hours", models.PositiveSmallIntegerField(default=48)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("expires_at", models.DateTimeField(blank=True, null=True)),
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
                    "fiscal_period",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reopen_approvals",
                        to="finance.fiscalperiod",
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
            name="FiscalYear",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("name", models.CharField(max_length=32)),
                ("starts_on", models.DateField()),
                ("ends_on", models.DateField()),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="fiscalperiod",
            name="fiscal_year",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="periods", to="finance.fiscalyear"
            ),
        ),
        migrations.CreateModel(
            name="JournalBatch",
            fields=[
                ("committee_id", models.UUIDField(blank=True, null=True)),
                ("committee_scope_kind", models.CharField(blank=True, editable=False, max_length=32, null=True)),
                ("is_safeguarding_sealed", models.BooleanField(default=False)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "source_kind",
                    models.CharField(
                        choices=[
                            ("POOL_DEPOSIT", "Pool deposit"),
                            ("POOL_WITHDRAWAL", "Pool withdrawal"),
                            ("ALLOCATION_DISBURSEMENT", "Allocation disbursement"),
                            ("EVENT_RECORD", "Event record"),
                            ("MANUAL_VOUCHER", "Manual voucher"),
                            ("REVERSAL", "Reversal"),
                            ("YEAR_END_CLOSE", "Year end close"),
                            ("FX_CONVERSION", "Fx conversion"),
                            ("NET_ASSET_RELEASE", "Net asset release"),
                            ("SCHOLARSHIP_DISBURSEMENT", "Scholarship disbursement"),
                            ("SCHOLARSHIP_REFUND", "Scholarship refund"),
                            ("VENDOR_INVOICE_ACCRUAL", "Vendor invoice accrual"),
                            ("PAYMENT_EXECUTION", "Payment execution"),
                            ("IMPREST_ISSUANCE", "Imprest issuance"),
                            ("IMPREST_SETTLEMENT", "Imprest settlement"),
                            ("SAFEGUARDING_VOUCHER", "Safeguarding voucher"),
                            ("DONOR_PLEDGE_RECOGNITION", "Donor pledge recognition"),
                            ("DONOR_REMITTANCE_RECEIPT", "Donor remittance receipt"),
                            ("GRANT_OVERHEAD_ALLOCATION", "Grant overhead allocation"),
                            ("GRANT_CLOSEOUT", "Grant closeout"),
                            ("BANK_FEE_ADJUSTMENT", "Bank fee adjustment"),
                            ("RETURNED_PAYMENT_REVERSAL", "Returned payment reversal"),
                        ],
                        max_length=32,
                    ),
                ),
                ("description", models.CharField(max_length=300)),
                ("accounting_date", models.DateField()),
                ("line_count", models.PositiveSmallIntegerField()),
                ("posted_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "fiscal_period",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="batches", to="finance.fiscalperiod"
                    ),
                ),
                (
                    "origin_batch",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="later_batches",
                        to="finance.journalbatch",
                    ),
                ),
                (
                    "posted_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "reverses_batch",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reversed_by",
                        to="finance.journalbatch",
                    ),
                ),
                (
                    "source_financial_record",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="journal_batch",
                        to="finance.financialrecord",
                    ),
                ),
                (
                    "source_movement",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="journal_batch",
                        to="finance.fundmovement",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="JournalLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("position", models.PositiveSmallIntegerField()),
                (
                    "currency",
                    models.CharField(
                        choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                    ),
                ),
                ("debit_minor", models.BigIntegerField(default=0)),
                ("credit_minor", models.BigIntegerField(default=0)),
                ("functional_debit_minor", models.BigIntegerField(default=0)),
                ("functional_credit_minor", models.BigIntegerField(default=0)),
                ("fx_rate_scaled", models.BigIntegerField(default=100000000)),
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="finance.chartofaccount"
                    ),
                ),
                (
                    "batch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="finance.journalbatch"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ManualJournalVoucher",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("committee_id", models.UUIDField(blank=True, null=True)),
                ("committee_scope_kind", models.CharField(blank=True, editable=False, max_length=32, null=True)),
                ("is_safeguarding_sealed", models.BooleanField(default=False)),
                ("description", models.CharField(max_length=300)),
                ("accounting_date", models.DateField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("DRAFT", "Draft"),
                            ("PENDING_APPROVAL", "Pending approval"),
                            ("POSTED", "Posted"),
                            ("CANCELLED", "Cancelled"),
                        ],
                        default="DRAFT",
                        max_length=20,
                    ),
                ),
                ("submitted_at", models.DateTimeField(blank=True, null=True)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("cancelled_at", models.DateTimeField(blank=True, null=True)),
                ("cancel_reason", models.CharField(blank=True, max_length=500)),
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
                    "cancelled_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "fiscal_period",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="vouchers",
                        to="finance.fiscalperiod",
                    ),
                ),
                (
                    "prepared_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "reverses_batch",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reversal_vouchers",
                        to="finance.journalbatch",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="journalbatch",
            name="voucher",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="batch",
                to="finance.manualjournalvoucher",
            ),
        ),
        migrations.CreateModel(
            name="ManualJournalVoucherLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("position", models.PositiveSmallIntegerField()),
                (
                    "currency",
                    models.CharField(
                        choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                    ),
                ),
                ("debit_minor", models.BigIntegerField(default=0)),
                ("credit_minor", models.BigIntegerField(default=0)),
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="finance.chartofaccount"
                    ),
                ),
                (
                    "voucher",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="lines",
                        to="finance.manualjournalvoucher",
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="chartofaccount",
            constraint=models.UniqueConstraint(fields=("code",), name="finance_account_unique_code"),
        ),
        migrations.AddConstraint(
            model_name="chartofaccount",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        django.db.models.lookups.Exact(django.db.models.functions.text.Trim("code"), models.Value("")),
                        _negated=True,
                    ),
                    models.Q(
                        django.db.models.lookups.Exact(django.db.models.functions.text.Trim("name"), models.Value("")),
                        _negated=True,
                    ),
                ),
                name="finance_account_text_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="chartofaccount",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("account_type__in", ["ASSET", "EXPENSE", "LIABILITY", "NET_ASSETS", "REVENUE"]),
                    ("normal_balance__in", ["CREDIT", "DEBIT"]),
                    (
                        "net_asset_class__in",
                        ["NOT_APPLICABLE", "WITHOUT_DONOR_RESTRICTIONS", "WITH_DONOR_RESTRICTIONS"],
                    ),
                    (
                        "functional_expense_class__in",
                        ["FUNDRAISING", "MANAGEMENT_AND_GENERAL", "NOT_APPLICABLE", "PROGRAMME_SERVICES"],
                    ),
                    models.Q(
                        ("currency_lock", ""), ("currency_lock__in", ["EUR", "GBP", "KES", "USD"]), _connector="OR"
                    ),
                ),
                name="finance_account_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="chartofaccount",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("account_type", "EXPENSE"),
                        models.Q(("functional_expense_class", "NOT_APPLICABLE"), _negated=True),
                    ),
                    models.Q(
                        models.Q(("account_type", "EXPENSE"), _negated=True),
                        ("functional_expense_class", "NOT_APPLICABLE"),
                    ),
                    _connector="OR",
                ),
                name="finance_account_expenses_have_a_function",
            ),
        ),
        migrations.AddConstraint(
            model_name="chartofaccount",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("account_type__in", ["NET_ASSETS", "REVENUE"]),
                        models.Q(("net_asset_class", "NOT_APPLICABLE"), _negated=True),
                    ),
                    models.Q(
                        models.Q(("account_type__in", ["NET_ASSETS", "REVENUE"]), _negated=True),
                        ("net_asset_class", "NOT_APPLICABLE"),
                    ),
                    _connector="OR",
                ),
                name="finance_account_restriction_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="chartofaccount",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("is_system_control", False),
                    models.Q(models.Q(("currency_lock", ""), _negated=True), ("is_posting_allowed", True)),
                    _connector="OR",
                ),
                name="finance_account_control_is_in_one_currency",
            ),
        ),
        migrations.AddIndex(
            model_name="fiscalperiodreopenapproval",
            index=models.Index(fields=["fiscal_period", "-created_at"], name="finance_reopen_by_period"),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiodreopenapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("reason"), models.Value("")),
                    _negated=True,
                ),
                name="finance_reopen_reason_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiodreopenapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(("hours__gte", 1), ("hours__lte", 72)), name="finance_reopen_hours_in_range"
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiodreopenapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approved_by__isnull", True),
                    models.Q(("approved_by", models.F("requested_by")), _negated=True),
                    _connector="OR",
                ),
                name="finance_reopen_allowed_by_another",
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiodreopenapproval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("approved_at__isnull", True), ("approved_by__isnull", True), ("expires_at__isnull", True)
                    ),
                    models.Q(
                        ("approved_at__isnull", False), ("approved_by__isnull", False), ("expires_at__isnull", False)
                    ),
                    _connector="OR",
                ),
                name="finance_reopen_approval_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalyear",
            constraint=models.UniqueConstraint(fields=("name",), name="finance_year_unique_name"),
        ),
        migrations.AddConstraint(
            model_name="fiscalyear",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("name"), models.Value("")),
                    _negated=True,
                ),
                name="finance_year_name_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalyear",
            constraint=models.CheckConstraint(
                condition=models.Q(("ends_on__gt", models.F("starts_on"))), name="finance_year_ends_after_it_starts"
            ),
        ),
        migrations.AddIndex(
            model_name="fiscalperiod",
            index=models.Index(fields=["starts_on", "number"], name="finance_period_by_date"),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.UniqueConstraint(fields=("fiscal_year", "number"), name="finance_period_unique_number"),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.CheckConstraint(
                condition=models.Q(("number__gte", 1), ("number__lte", 13)), name="finance_period_number_in_range"
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.CheckConstraint(
                condition=models.Q(("ends_on__gte", models.F("starts_on"))), name="finance_period_ends_after_it_starts"
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["HARD_CLOSED", "OPEN", "SOFT_CLOSE"])),
                name="finance_period_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("status", "HARD_CLOSED"),
                        ("close_requested_at__isnull", False),
                        ("close_requested_by__isnull", False),
                        ("hard_closed_at__isnull", False),
                        ("hard_closed_by__isnull", False),
                    ),
                    models.Q(
                        ("status", "SOFT_CLOSE"),
                        models.Q(
                            models.Q(("close_requested_at__isnull", False), ("close_requested_by__isnull", False)),
                            models.Q(("close_requested_at__isnull", True), ("close_requested_by__isnull", True)),
                            _connector="OR",
                        ),
                        ("hard_closed_at__isnull", True),
                        ("hard_closed_by__isnull", True),
                    ),
                    models.Q(
                        ("status", "OPEN"),
                        ("close_requested_at__isnull", True),
                        ("close_requested_by__isnull", True),
                        ("hard_closed_at__isnull", True),
                        ("hard_closed_by__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="finance_period_close_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("hard_closed_by__isnull", True),
                    models.Q(("hard_closed_by", models.F("close_requested_by")), _negated=True),
                    _connector="OR",
                ),
                name="finance_period_closed_by_two_people",
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.CheckConstraint(
                condition=models.Q(("status", "OPEN"), ("reopen_expires_at__isnull", True), _connector="OR"),
                name="finance_period_only_open_ones_expire",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalline",
            constraint=models.UniqueConstraint(
                fields=("batch", "position"), name="finance_journalline_unique_position"
            ),
        ),
        migrations.AddConstraint(
            model_name="journalline",
            constraint=models.CheckConstraint(
                condition=models.Q(("currency__in", ["EUR", "GBP", "KES", "USD"])),
                name="finance_journalline_known_currency",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("credit_minor", 0), ("debit_minor__gt", 0), ("debit_minor__lte", 9007199254740991)),
                    models.Q(("credit_minor__gt", 0), ("credit_minor__lte", 9007199254740991), ("debit_minor", 0)),
                    _connector="OR",
                ),
                name="finance_journalline_debit_or_credit",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("functional_credit_minor", 0),
                        ("functional_debit_minor__gt", 0),
                        ("functional_debit_minor__lte", 9007199254740991),
                    ),
                    models.Q(
                        ("functional_credit_minor__gt", 0),
                        ("functional_credit_minor__lte", 9007199254740991),
                        ("functional_debit_minor", 0),
                    ),
                    _connector="OR",
                ),
                name="finance_journalline_worth_debit_or_credit",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("debit_minor__gt", 0), ("functional_debit_minor__gt", 0)),
                    models.Q(("credit_minor__gt", 0), ("functional_credit_minor__gt", 0)),
                    _connector="OR",
                ),
                name="finance_journalline_worth_on_the_same_side",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalline",
            constraint=models.CheckConstraint(
                condition=models.Q(("fx_rate_scaled__gt", 0), ("fx_rate_scaled__lte", 10000000000000)),
                name="finance_journalline_rate_in_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("currency", "KES"), _negated=True),
                    models.Q(
                        ("functional_credit_minor", models.F("credit_minor")),
                        ("functional_debit_minor", models.F("debit_minor")),
                        ("fx_rate_scaled", 100000000),
                    ),
                    _connector="OR",
                ),
                name="finance_journalline_functional_is_itself",
            ),
        ),
        migrations.AddIndex(
            model_name="manualjournalvoucher",
            index=models.Index(fields=["-created_at", "-id"], name="finance_voucher_newest"),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("committee_id__isnull", True), ("committee_scope_kind__isnull", True)),
                    models.Q(("committee_id__isnull", False), ("committee_scope_kind", "COMMITTEE")),
                    _connector="OR",
                ),
                name="finance_voucher_names_a_committee",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["CANCELLED", "DRAFT", "PENDING_APPROVAL", "POSTED"])),
                name="finance_voucher_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("description"), models.Value("")
                    ),
                    _negated=True,
                ),
                name="finance_voucher_description_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("approved_by__isnull", True),
                    models.Q(("approved_by", models.F("prepared_by")), _negated=True),
                    _connector="OR",
                ),
                name="finance_voucher_approved_by_another",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("accounting_date__isnull", False),
                        ("fiscal_period__isnull", False),
                        ("reverses_batch__isnull", True),
                    ),
                    models.Q(
                        ("accounting_date__isnull", True),
                        ("fiscal_period__isnull", True),
                        ("reverses_batch__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="finance_voucher_dated_or_reversing",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approved_at__isnull", True), ("status", "DRAFT"), ("submitted_at__isnull", True)),
                    models.Q(
                        ("approved_at__isnull", True), ("status", "PENDING_APPROVAL"), ("submitted_at__isnull", False)
                    ),
                    models.Q(("approved_at__isnull", False), ("status", "POSTED"), ("submitted_at__isnull", False)),
                    models.Q(("approved_at__isnull", True), ("status", "CANCELLED")),
                    _connector="OR",
                ),
                name="finance_voucher_approval_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("approved_at__isnull", True), ("approved_by__isnull", True)),
                    models.Q(("approved_at__isnull", False), ("approved_by__isnull", False)),
                    _connector="OR",
                ),
                name="finance_voucher_approver_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("cancelled_at__isnull", False),
                        ("cancelled_by__isnull", False),
                        ("status", "CANCELLED"),
                        models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("cancel_reason"), models.Value("")
                            ),
                            _negated=True,
                        ),
                    ),
                    models.Q(
                        models.Q(("status", "CANCELLED"), _negated=True),
                        ("cancel_reason", ""),
                        ("cancelled_at__isnull", True),
                        ("cancelled_by__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="finance_voucher_cancellation_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucher",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "CANCELLED"), _negated=True),
                fields=("reverses_batch",),
                name="finance_voucher_one_reversal_per_entry",
            ),
        ),
        migrations.AddIndex(
            model_name="journalbatch",
            index=models.Index(fields=["-accounting_date", "-posted_at", "-id"], name="finance_batch_newest"),
        ),
        migrations.AddIndex(
            model_name="journalbatch",
            index=models.Index(fields=["committee_id", "-accounting_date"], name="finance_batch_by_committee"),
        ),
        migrations.AddConstraint(
            model_name="journalbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("committee_id__isnull", True), ("committee_scope_kind__isnull", True)),
                    models.Q(("committee_id__isnull", False), ("committee_scope_kind", "COMMITTEE")),
                    _connector="OR",
                ),
                name="finance_batch_names_a_committee",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "source_kind__in",
                        [
                            "ALLOCATION_DISBURSEMENT",
                            "BANK_FEE_ADJUSTMENT",
                            "DONOR_PLEDGE_RECOGNITION",
                            "DONOR_REMITTANCE_RECEIPT",
                            "EVENT_RECORD",
                            "FX_CONVERSION",
                            "GRANT_CLOSEOUT",
                            "GRANT_OVERHEAD_ALLOCATION",
                            "IMPREST_ISSUANCE",
                            "IMPREST_SETTLEMENT",
                            "MANUAL_VOUCHER",
                            "NET_ASSET_RELEASE",
                            "PAYMENT_EXECUTION",
                            "POOL_DEPOSIT",
                            "POOL_WITHDRAWAL",
                            "RETURNED_PAYMENT_REVERSAL",
                            "REVERSAL",
                            "SAFEGUARDING_VOUCHER",
                            "SCHOLARSHIP_DISBURSEMENT",
                            "SCHOLARSHIP_REFUND",
                            "VENDOR_INVOICE_ACCRUAL",
                            "YEAR_END_CLOSE",
                        ],
                    )
                ),
                name="finance_batch_known_source",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("description"), models.Value("")
                    ),
                    _negated=True,
                ),
                name="finance_batch_description_present",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(("line_count__gte", 2), ("line_count__lte", 100)), name="finance_batch_has_lines"
            ),
        ),
        migrations.AddConstraint(
            model_name="journalbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("reverses_batch__isnull", False),
                        ("source_kind", "REVERSAL"),
                        ("origin_batch__isnull", True),
                        ("source_financial_record__isnull", True),
                        ("source_movement__isnull", True),
                    ),
                    models.Q(models.Q(("source_kind", "REVERSAL"), _negated=True), ("reverses_batch__isnull", True)),
                    _connector="OR",
                ),
                name="finance_batch_reversal_names_its_entry",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("source_kind", "EVENT_RECORD"),
                        ("source_movement__isnull", True),
                        models.Q(
                            models.Q(("origin_batch__isnull", True), ("source_financial_record__isnull", False)),
                            models.Q(("origin_batch__isnull", False), ("source_financial_record__isnull", True)),
                            _connector="OR",
                        ),
                    ),
                    models.Q(
                        models.Q(("source_kind", "EVENT_RECORD"), _negated=True),
                        ("origin_batch__isnull", True),
                        ("source_financial_record__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="finance_batch_record_names_its_source",
            ),
        ),
        migrations.AddConstraint(
            model_name="journalbatch",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        (
                            "source_kind__in",
                            ["ALLOCATION_DISBURSEMENT", "FX_CONVERSION", "POOL_DEPOSIT", "POOL_WITHDRAWAL"],
                        ),
                        ("source_movement__isnull", False),
                        ("voucher__isnull", True),
                    ),
                    models.Q(
                        ("source_kind", "EVENT_RECORD"), ("source_movement__isnull", True), ("voucher__isnull", True)
                    ),
                    models.Q(("source_kind", "REVERSAL"), ("source_movement__isnull", True)),
                    models.Q(
                        models.Q(
                            (
                                "source_kind__in",
                                [
                                    "ALLOCATION_DISBURSEMENT",
                                    "FX_CONVERSION",
                                    "POOL_DEPOSIT",
                                    "POOL_WITHDRAWAL",
                                    "EVENT_RECORD",
                                    "REVERSAL",
                                ],
                            ),
                            _negated=True,
                        ),
                        ("source_movement__isnull", True),
                        ("voucher__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="finance_batch_names_what_it_follows",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucherline",
            constraint=models.UniqueConstraint(
                fields=("voucher", "position"), name="finance_voucherline_unique_position"
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucherline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("credit_minor", 0), ("debit_minor__gt", 0), ("debit_minor__lte", 9007199254740991)),
                    models.Q(("credit_minor__gt", 0), ("credit_minor__lte", 9007199254740991), ("debit_minor", 0)),
                    _connector="OR",
                ),
                name="finance_voucherline_debit_or_credit",
            ),
        ),
        migrations.AddConstraint(
            model_name="manualjournalvoucherline",
            constraint=models.CheckConstraint(
                condition=models.Q(("currency__in", ["EUR", "GBP", "KES", "USD"])),
                name="finance_voucherline_known_currency",
            ),
        ),
    ]
