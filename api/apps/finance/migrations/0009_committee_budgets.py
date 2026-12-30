import uuid
from copy import copy

import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

import apps.finance.models.fields

TABLES = [
    "Budget",
    "BudgetLine",
    "BudgetEncumbrance",
    "EncumbranceEvent",
    "BudgetVarianceOverrideApproval",
    "BudgetVirement",
]
POOL_FIELDS = [
    "allowed_categories",
    "allowed_committee_ids",
    "available_from",
    "encumbered_minor",
    "max_admin_overhead_bps",
    "restriction_expires_on",
    "restriction_kind",
]
POOL_CHECKS = ["finance_pool_known_restriction", "finance_pool_reserves_what_it_holds"]
ASSET_ACCOUNTS = {"KES": "1020-KES", "USD": "1010-USD", "EUR": "1015-EUR", "GBP": "1016-GBP"}


def _pool_checks(pool: type[models.Model]) -> list[models.BaseConstraint]:
    return [check for check in pool._meta.constraints if check.name in POOL_CHECKS]


def _add_asset_account(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    """Archived pools get theirs too, which the guards refuse to an update. A change of the column passes no guard, so
    none is ever off."""
    pool, account = apps.get_model("finance", "FundPool"), apps.get_model("finance", "ChartOfAccount")
    required = pool._meta.get_field("asset_account")
    not_yet_filled = copy(required)
    not_yet_filled.null = True
    schema_editor.add_field(pool, not_yet_filled)

    alias = schema_editor.connection.alias
    has_guards = schema_editor.connection.vendor == "postgresql"
    if has_guards:
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT current_setting('app.is_system', true)")
            as_before = cursor.fetchone()[0] or ""
            cursor.execute("SELECT set_config('app.is_system', 'on', true)")
    held = set(pool.objects.using(alias).values_list("currency", flat=True))
    # A missing or closed account stops the migration here
    usable = account.objects.using(alias).filter(account_type="ASSET", is_posting_allowed=True)
    of_currency = {
        currency: usable.get(code=ASSET_ACCOUNTS[currency], currency_lock=currency).pk for currency in sorted(held)
    }
    if has_guards:
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.is_system', %s, true)", [as_before])
        cases = " ".join(f"WHEN '{currency}' THEN '{found}'::uuid" for currency, found in of_currency.items())
        if cases:
            schema_editor.execute(
                f"ALTER TABLE finance_fundpool ALTER COLUMN asset_account_id TYPE uuid USING CASE currency {cases} END",
                params=None,
            )
    else:
        for currency, found in of_currency.items():
            pool.objects.using(alias).filter(currency=currency).update(asset_account=found)
    schema_editor.alter_field(pool, not_yet_filled, required)


# After every change a migration works out all related tables again, which takes seconds on a small machine. Here that
# comes before the first statement, so the tables in use are locked for the statements only. The links of the new tables
# to people, committees and motions are the last statements of all.
def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for name in TABLES:
        schema_editor.create_model(apps.get_model("finance", name))
    pool, line = apps.get_model("finance", "FundPool"), apps.get_model("finance", "EventBudgetLine")
    _add_asset_account(apps, schema_editor)
    for name in POOL_FIELDS:
        schema_editor.add_field(pool, pool._meta.get_field(name))
    for check in _pool_checks(pool):
        schema_editor.add_constraint(pool, check)
    schema_editor.add_field(line, line._meta.get_field("governance_line"))


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    pool, line = apps.get_model("finance", "FundPool"), apps.get_model("finance", "EventBudgetLine")
    schema_editor.remove_field(line, line._meta.get_field("governance_line"))
    for check in _pool_checks(pool):
        schema_editor.remove_constraint(pool, check)
    for name in [*POOL_FIELDS, "asset_account"]:
        schema_editor.remove_field(pool, pool._meta.get_field(name))
    for name in reversed(TABLES):
        schema_editor.delete_model(apps.get_model("finance", name))


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0008_exchange_rules"),
        ("workspaces", "0003_share_budgets_between_committees"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="Budget",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("version", models.PositiveIntegerField(default=1)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                        ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                        (
                            "hierarchy_level",
                            models.CharField(
                                choices=[
                                    ("ORGANIZATION_MASTER", "Organization master"),
                                    ("COMMITTEE", "Committee"),
                                    ("PROGRAMME_CYCLE", "Programme cycle"),
                                    ("EVENT", "Event"),
                                    ("SCHOOL", "School"),
                                ],
                                max_length=24,
                            ),
                        ),
                        ("subject_id", models.UUIDField(blank=True, null=True)),
                        ("title", models.CharField(max_length=200)),
                        (
                            "currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        ("starts_on", models.DateField()),
                        ("ends_on", models.DateField()),
                        ("minor_virement_max_minor", models.BigIntegerField(default=0)),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("DRAFT", "Draft"),
                                    ("PENDING_RATIFICATION", "Pending ratification"),
                                    ("ACTIVE", "Active"),
                                    ("FROZEN", "Frozen"),
                                    ("CLOSED", "Closed"),
                                ],
                                default="DRAFT",
                                max_length=24,
                            ),
                        ),
                        ("submitted_at", models.DateTimeField(blank=True, null=True)),
                        ("ratified_at", models.DateTimeField(blank=True, null=True)),
                    ],
                ),
                migrations.CreateModel(
                    name="BudgetEncumbrance",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("version", models.PositiveIntegerField(default=1)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                        ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                        (
                            "currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        (
                            "source_type",
                            models.CharField(
                                choices=[
                                    ("PURCHASE_COMMITMENT", "Purchase commitment"),
                                    ("MISSION_ALLOCATION", "Mission allocation"),
                                    ("SCHOLARSHIP_AWARD", "Scholarship award"),
                                    ("IMPREST_ADVANCE", "Imprest advance"),
                                    ("SAFEGUARDING_CASE", "Safeguarding case"),
                                ],
                                max_length=24,
                            ),
                        ),
                        ("source_id", models.UUIDField()),
                        ("description", models.CharField(max_length=300)),
                        ("original_minor", models.BigIntegerField()),
                        ("remaining_minor", models.BigIntegerField()),
                        ("disbursed_minor", models.BigIntegerField(default=0)),
                        ("released_minor", models.BigIntegerField(default=0)),
                    ],
                ),
                migrations.CreateModel(
                    name="BudgetLine",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("version", models.PositiveIntegerField(default=1)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                        ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                        ("position", models.PositiveSmallIntegerField()),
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
                        (
                            "currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        ("is_admin_overhead", models.BooleanField(default=False)),
                        ("original_approved_minor", models.BigIntegerField()),
                        ("approved_minor", models.BigIntegerField()),
                        ("variance_override_minor", models.BigIntegerField(default=0)),
                        ("encumbered_minor", models.BigIntegerField(default=0)),
                        ("disbursed_minor", models.BigIntegerField(default=0)),
                        ("cumulative_virement_out_minor", models.BigIntegerField(default=0)),
                    ],
                ),
                migrations.CreateModel(
                    name="BudgetVarianceOverrideApproval",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("version", models.PositiveIntegerField(default=1)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                        ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                        ("amount_minor", models.BigIntegerField()),
                        ("reason", models.CharField(max_length=300)),
                        (
                            "status",
                            models.CharField(
                                choices=[("REQUESTED", "Requested"), ("APPROVED", "Approved")],
                                default="REQUESTED",
                                max_length=16,
                            ),
                        ),
                        ("approved_at", models.DateTimeField(blank=True, null=True)),
                    ],
                ),
                migrations.CreateModel(
                    name="BudgetVirement",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("version", models.PositiveIntegerField(default=1)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                        ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                        ("amount_minor", models.BigIntegerField()),
                        ("reason", models.CharField(max_length=300)),
                        (
                            "tier",
                            models.CharField(
                                choices=[
                                    ("INTRA_MINOR", "Intra minor"),
                                    ("INTRA_MAJOR", "Intra major"),
                                    ("CROSS_COMMITTEE", "Cross committee"),
                                ],
                                max_length=16,
                            ),
                        ),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("PROPOSED", "Proposed"),
                                    ("SOURCE_APPROVED", "Source approved"),
                                    ("EXECUTED", "Executed"),
                                ],
                                default="PROPOSED",
                                max_length=16,
                            ),
                        ),
                        ("approved_at", models.DateTimeField(blank=True, null=True)),
                        ("accepted_at", models.DateTimeField(blank=True, null=True)),
                        ("executed_at", models.DateTimeField(blank=True, null=True)),
                    ],
                ),
                migrations.CreateModel(
                    name="EncumbranceEvent",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        (
                            "kind",
                            models.CharField(
                                choices=[
                                    ("RESERVED", "Reserved"),
                                    ("RELEASED", "Released"),
                                    ("DISBURSED", "Disbursed"),
                                ],
                                max_length=16,
                            ),
                        ),
                        ("amount_minor", models.BigIntegerField()),
                        ("reason", models.CharField(blank=True, max_length=300)),
                        ("recorded_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                    ],
                ),
                migrations.AddField(
                    model_name="fundpool",
                    name="allowed_categories",
                    field=apps.finance.models.fields.CodeListField(default=list),
                ),
                migrations.AddField(
                    model_name="fundpool",
                    name="allowed_committee_ids",
                    field=apps.finance.models.fields.UuidListField(default=list),
                ),
                migrations.AddField(
                    model_name="fundpool",
                    name="available_from",
                    field=models.DateField(blank=True, null=True),
                ),
                migrations.AddField(
                    model_name="fundpool",
                    name="asset_account",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="pools", to="finance.chartofaccount"
                    ),
                ),
                migrations.AddField(
                    model_name="fundpool",
                    name="encumbered_minor",
                    field=models.BigIntegerField(default=0),
                ),
                migrations.AddField(
                    model_name="fundpool",
                    name="max_admin_overhead_bps",
                    field=models.PositiveSmallIntegerField(blank=True, null=True),
                ),
                migrations.AddField(
                    model_name="fundpool",
                    name="restriction_expires_on",
                    field=models.DateField(blank=True, null=True),
                ),
                migrations.AddField(
                    model_name="fundpool",
                    name="restriction_kind",
                    field=models.CharField(
                        choices=[
                            ("UNRESTRICTED", "Unrestricted"),
                            ("BOARD_DESIGNATED", "Board designated"),
                            ("DONOR_RESTRICTED_PURPOSE", "Donor restricted purpose"),
                            ("DONOR_RESTRICTED_TIME", "Donor restricted time"),
                        ],
                        default="UNRESTRICTED",
                        max_length=32,
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fundpool",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("encumbered_minor__gte", 0), ("encumbered_minor__lte", models.F("balance_minor"))
                        ),
                        name="finance_pool_reserves_what_it_holds",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fundpool",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            (
                                "restriction_kind__in",
                                [
                                    "BOARD_DESIGNATED",
                                    "DONOR_RESTRICTED_PURPOSE",
                                    "DONOR_RESTRICTED_TIME",
                                    "UNRESTRICTED",
                                ],
                            ),
                            models.Q(
                                ("max_admin_overhead_bps__isnull", True),
                                ("max_admin_overhead_bps__lte", 10000),
                                _connector="OR",
                            ),
                            models.Q(
                                ("available_from__isnull", True),
                                ("restriction_expires_on__isnull", True),
                                ("restriction_expires_on__gte", models.F("available_from")),
                                _connector="OR",
                            ),
                            models.Q(
                                models.Q(("restriction_kind", "UNRESTRICTED"), _negated=True),
                                models.Q(
                                    ("allowed_categories", []),
                                    ("allowed_committee_ids", []),
                                    ("available_from__isnull", True),
                                    ("max_admin_overhead_bps__isnull", True),
                                    ("restriction_expires_on__isnull", True),
                                ),
                                _connector="OR",
                            ),
                        ),
                        name="finance_pool_known_restriction",
                    ),
                ),
                migrations.AddField(
                    model_name="budget",
                    name="parent",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="children",
                        to="finance.budget",
                    ),
                ),
                migrations.AddField(
                    model_name="budget",
                    name="prepared_by",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                migrations.AddField(
                    model_name="budget",
                    name="ratified_by",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                migrations.AddField(
                    model_name="budget",
                    name="ratified_motion",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="workspaces.committeemotion",
                    ),
                ),
                migrations.AddField(
                    model_name="budget",
                    name="submitted_by",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                migrations.AddField(
                    model_name="budget",
                    name="workspace",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="budgets",
                        to="workspaces.committeeworkspace",
                    ),
                ),
                migrations.AddField(
                    model_name="budgetencumbrance",
                    name="created_by",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                migrations.AddField(
                    model_name="budgetencumbrance",
                    name="fund_pool",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="encumbrances", to="finance.fundpool"
                    ),
                ),
                migrations.AddField(
                    model_name="budgetline",
                    name="budget",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="finance.budget"
                    ),
                ),
                migrations.AddField(
                    model_name="budgetencumbrance",
                    name="budget_line",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="encumbrances",
                        to="finance.budgetline",
                    ),
                ),
                migrations.AddField(
                    model_name="eventbudgetline",
                    name="governance_line",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="event_lines",
                        to="finance.budgetline",
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvarianceoverrideapproval",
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
                    model_name="budgetvarianceoverrideapproval",
                    name="budget_line",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="overrides", to="finance.budgetline"
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvarianceoverrideapproval",
                    name="ratified_motion",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="workspaces.committeemotion",
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvarianceoverrideapproval",
                    name="requested_by",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvirement",
                    name="accepted_by",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvirement",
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
                    model_name="budgetvirement",
                    name="collaboration_link",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="workspaces.crosscommitteecollaborationlink",
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvirement",
                    name="proposed_by",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvirement",
                    name="ratified_motion",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="workspaces.committeemotion",
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvirement",
                    name="source_line",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="virements_out",
                        to="finance.budgetline",
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvirement",
                    name="source_workspace",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="workspaces.committeeworkspace",
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvirement",
                    name="target_line",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="virements_in",
                        to="finance.budgetline",
                    ),
                ),
                migrations.AddField(
                    model_name="budgetvirement",
                    name="target_workspace",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="workspaces.committeeworkspace",
                    ),
                ),
                migrations.AddField(
                    model_name="encumbranceevent",
                    name="encumbrance",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="events",
                        to="finance.budgetencumbrance",
                    ),
                ),
                migrations.AddField(
                    model_name="encumbranceevent",
                    name="recorded_by",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                migrations.AddIndex(
                    model_name="budget",
                    index=models.Index(fields=["workspace", "-created_at", "-id"], name="finance_budget_by_committee"),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            (
                                "hierarchy_level__in",
                                ["COMMITTEE", "EVENT", "ORGANIZATION_MASTER", "PROGRAMME_CYCLE", "SCHOOL"],
                            ),
                            ("status__in", ["ACTIVE", "CLOSED", "DRAFT", "FROZEN", "PENDING_RATIFICATION"]),
                            ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                        ),
                        name="finance_budget_known_values",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("title"), models.Value("")
                            ),
                            _negated=True,
                        ),
                        name="finance_budget_title_present",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.CheckConstraint(
                        condition=models.Q(("ends_on__gte", models.F("starts_on"))),
                        name="finance_budget_ends_after_start",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("minor_virement_max_minor__gte", 0), ("minor_virement_max_minor__lte", 9007199254740991)
                        ),
                        name="finance_budget_minor_limit_in_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("hierarchy_level__in", ["EVENT", "PROGRAMME_CYCLE", "SCHOOL"]),
                                ("subject_id__isnull", False),
                            ),
                            models.Q(
                                models.Q(
                                    ("hierarchy_level__in", ["EVENT", "PROGRAMME_CYCLE", "SCHOOL"]), _negated=True
                                ),
                                ("subject_id__isnull", True),
                            ),
                            _connector="OR",
                        ),
                        name="finance_budget_names_its_subject",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("ratified_at__isnull", True),
                                ("ratified_by__isnull", True),
                                ("ratified_motion__isnull", True),
                                ("status", "DRAFT"),
                                ("submitted_at__isnull", True),
                                ("submitted_by__isnull", True),
                            ),
                            models.Q(
                                ("ratified_at__isnull", True),
                                ("ratified_by__isnull", True),
                                ("ratified_motion__isnull", True),
                                ("status", "PENDING_RATIFICATION"),
                                ("submitted_at__isnull", False),
                                ("submitted_by__isnull", False),
                            ),
                            models.Q(
                                ("ratified_at__isnull", False),
                                ("ratified_by__isnull", False),
                                ("ratified_motion__isnull", False),
                                ("status__in", ["ACTIVE", "FROZEN", "CLOSED"]),
                                ("submitted_at__isnull", False),
                                ("submitted_by__isnull", False),
                            ),
                            _connector="OR",
                        ),
                        name="finance_budget_state_recorded",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("ratified_by__isnull", True),
                            models.Q(
                                models.Q(("ratified_by", models.F("submitted_by")), _negated=True),
                                models.Q(("ratified_by", models.F("prepared_by")), _negated=True),
                            ),
                            _connector="OR",
                        ),
                        name="finance_budget_ratified_by_another",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.UniqueConstraint(fields=("id", "currency"), name="finance_budget_id_currency"),
                ),
                migrations.AddConstraint(
                    model_name="budget",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("ratified_motion__isnull", False)),
                        fields=("ratified_motion",),
                        name="finance_budget_motion_once",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetline",
                    constraint=models.UniqueConstraint(
                        fields=("budget", "position"), name="finance_budgetline_position"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetline",
                    constraint=models.UniqueConstraint(
                        fields=("id", "currency"), name="finance_budgetline_id_currency"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetline",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            (
                                "category__in",
                                ["ACCOMMODATION", "MATERIALS", "MEALS", "OTHER", "SUPPORT", "TRAVEL", "VENUE"],
                            ),
                            ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                        ),
                        name="finance_budgetline_known_values",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetline",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("description"), models.Value("")
                            ),
                            _negated=True,
                        ),
                        name="finance_budgetline_described",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetline",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("approved_minor__gte", 0),
                            ("approved_minor__lte", 9007199254740991),
                            ("cumulative_virement_out_minor__gte", 0),
                            ("disbursed_minor__gte", 0),
                            ("encumbered_minor__gte", 0),
                            ("original_approved_minor__gt", 0),
                            ("original_approved_minor__lte", 9007199254740991),
                            ("variance_override_minor__gte", 0),
                            ("variance_override_minor__lte", 9007199254740991),
                        ),
                        name="finance_budgetline_amounts_in_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetline",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            (
                                "encumbered_minor__lte",
                                django.db.models.expressions.CombinedExpression(
                                    django.db.models.expressions.CombinedExpression(
                                        models.F("approved_minor"), "+", models.F("variance_override_minor")
                                    ),
                                    "-",
                                    models.F("disbursed_minor"),
                                ),
                            )
                        ),
                        name="finance_budgetline_within_ceiling",
                    ),
                ),
                migrations.AddIndex(
                    model_name="budgetencumbrance",
                    index=models.Index(
                        fields=["budget_line", "-created_at", "-id"], name="finance_encumbrance_by_line"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetencumbrance",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            (
                                "source_type__in",
                                [
                                    "IMPREST_ADVANCE",
                                    "MISSION_ALLOCATION",
                                    "PURCHASE_COMMITMENT",
                                    "SAFEGUARDING_CASE",
                                    "SCHOLARSHIP_AWARD",
                                ],
                            ),
                            ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                        ),
                        name="finance_encumbrance_known_values",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetencumbrance",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("description"), models.Value("")
                            ),
                            _negated=True,
                        ),
                        name="finance_encumbrance_described",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetencumbrance",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("disbursed_minor__gte", 0),
                            (
                                "original_minor",
                                django.db.models.expressions.CombinedExpression(
                                    django.db.models.expressions.CombinedExpression(
                                        models.F("remaining_minor"), "+", models.F("disbursed_minor")
                                    ),
                                    "+",
                                    models.F("released_minor"),
                                ),
                            ),
                            ("original_minor__gt", 0),
                            ("original_minor__lte", 9007199254740991),
                            ("released_minor__gte", 0),
                            ("remaining_minor__gte", 0),
                        ),
                        name="finance_encumbrance_adds_up",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetencumbrance",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("remaining_minor__gt", 0)),
                        fields=("source_type", "source_id", "budget_line", "fund_pool"),
                        name="finance_encumbrance_once_a_source",
                    ),
                ),
                migrations.AddIndex(
                    model_name="budgetvarianceoverrideapproval",
                    index=models.Index(fields=["budget_line", "-created_at", "-id"], name="finance_override_by_line"),
                ),
                migrations.AddConstraint(
                    model_name="budgetvarianceoverrideapproval",
                    constraint=models.CheckConstraint(
                        condition=models.Q(("amount_minor__gt", 0), ("amount_minor__lte", 9007199254740991)),
                        name="finance_override_amount_in_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvarianceoverrideapproval",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("reason"), models.Value("")
                            ),
                            _negated=True,
                        ),
                        name="finance_override_reason_present",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvarianceoverrideapproval",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("approved_at__isnull", True),
                                ("approved_by__isnull", True),
                                ("ratified_motion__isnull", True),
                                ("status", "REQUESTED"),
                            ),
                            models.Q(
                                ("approved_at__isnull", False), ("approved_by__isnull", False), ("status", "APPROVED")
                            ),
                            _connector="OR",
                        ),
                        name="finance_override_state_recorded",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvarianceoverrideapproval",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("approved_by__isnull", True),
                            models.Q(("approved_by", models.F("requested_by")), _negated=True),
                            _connector="OR",
                        ),
                        name="finance_override_approved_by_another",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvarianceoverrideapproval",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("ratified_motion__isnull", False)),
                        fields=("ratified_motion",),
                        name="finance_override_motion_once",
                    ),
                ),
                migrations.AddIndex(
                    model_name="budgetvirement",
                    index=models.Index(
                        fields=["source_workspace", "-created_at", "-id"], name="finance_virement_by_source"
                    ),
                ),
                migrations.AddIndex(
                    model_name="budgetvirement",
                    index=models.Index(
                        fields=["target_workspace", "-created_at", "-id"], name="finance_virement_by_target"
                    ),
                ),
                migrations.AddIndex(
                    model_name="budgetvirement",
                    index=models.Index(fields=["source_line"], name="finance_virement_out"),
                ),
                migrations.AddIndex(
                    model_name="budgetvirement",
                    index=models.Index(fields=["target_line"], name="finance_virement_in"),
                ),
                migrations.AddConstraint(
                    model_name="budgetvirement",
                    constraint=models.CheckConstraint(
                        condition=models.Q(("amount_minor__gt", 0), ("amount_minor__lte", 9007199254740991)),
                        name="finance_virement_amount_in_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvirement",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("tier__in", ["CROSS_COMMITTEE", "INTRA_MAJOR", "INTRA_MINOR"]),
                            ("status__in", ["EXECUTED", "PROPOSED", "SOURCE_APPROVED"]),
                        ),
                        name="finance_virement_known_values",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvirement",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("reason"), models.Value("")
                            ),
                            _negated=True,
                        ),
                        name="finance_virement_reason_present",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvirement",
                    constraint=models.CheckConstraint(
                        condition=models.Q(("source_line", models.F("target_line")), _negated=True),
                        name="finance_virement_between_two_lines",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvirement",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("tier", "CROSS_COMMITTEE"),
                                models.Q(("source_workspace", models.F("target_workspace")), _negated=True),
                            ),
                            models.Q(
                                models.Q(("tier", "CROSS_COMMITTEE"), _negated=True),
                                ("source_workspace", models.F("target_workspace")),
                            ),
                            _connector="OR",
                        ),
                        name="finance_virement_tier_fits_committees",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvirement",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("approved_by__isnull", True),
                                models.Q(("approved_by", models.F("proposed_by")), _negated=True),
                                _connector="OR",
                            ),
                            models.Q(
                                ("accepted_by__isnull", True),
                                models.Q(
                                    models.Q(("accepted_by", models.F("proposed_by")), _negated=True),
                                    models.Q(("accepted_by", models.F("approved_by")), _negated=True),
                                ),
                                _connector="OR",
                            ),
                        ),
                        name="finance_virement_agreed_by_others",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvirement",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("accepted_at__isnull", True),
                                ("accepted_by__isnull", True),
                                ("approved_at__isnull", True),
                                ("approved_by__isnull", True),
                                ("executed_at__isnull", True),
                                ("ratified_motion__isnull", True),
                                ("status", "PROPOSED"),
                            ),
                            models.Q(
                                ("accepted_at__isnull", True),
                                ("accepted_by__isnull", True),
                                ("approved_at__isnull", False),
                                ("approved_by__isnull", False),
                                ("executed_at__isnull", True),
                                ("ratified_motion__isnull", False),
                                ("status", "SOURCE_APPROVED"),
                                ("tier", "CROSS_COMMITTEE"),
                            ),
                            models.Q(
                                ("approved_at__isnull", False),
                                ("approved_by__isnull", False),
                                ("executed_at__isnull", False),
                                ("status", "EXECUTED"),
                            ),
                            _connector="OR",
                        ),
                        name="finance_virement_steps_in_order",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="budgetvirement",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("ratified_motion__isnull", False)),
                        fields=("ratified_motion",),
                        name="finance_virement_motion_once",
                    ),
                ),
                migrations.AddIndex(
                    model_name="encumbranceevent",
                    index=models.Index(
                        fields=["encumbrance", "recorded_at", "id"], name="finance_encumbranceevent_order"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="encumbranceevent",
                    constraint=models.CheckConstraint(
                        condition=models.Q(("kind__in", ["DISBURSED", "RELEASED", "RESERVED"])),
                        name="finance_encumbranceevent_known_kind",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="encumbranceevent",
                    constraint=models.CheckConstraint(
                        condition=models.Q(("amount_minor__gt", 0), ("amount_minor__lte", 9007199254740991)),
                        name="finance_encumbranceevent_amount_in_range",
                    ),
                ),
            ]
        ),
        migrations.RunPython(forward, reverse),
    ]
