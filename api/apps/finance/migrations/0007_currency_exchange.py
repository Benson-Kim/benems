import uuid

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

MOVEMENT_CHECKS_BEFORE: list[models.BaseConstraint] = [
    models.CheckConstraint(
        condition=models.Q(
            ("kind__in", ["ALLOCATION_DISBURSEMENT", "POOL_ALLOCATION_DEBIT", "POOL_DEPOSIT", "POOL_WITHDRAWAL"]),
            ("currency__in", ["EUR", "GBP", "KES", "USD"]),
        ),
        name="finance_movement_known_values",
    ),
    models.CheckConstraint(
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
]
MOVEMENT_CHECKS: list[models.BaseConstraint] = [
    models.CheckConstraint(
        condition=models.Q(
            (
                "kind__in",
                [
                    "ALLOCATION_DISBURSEMENT",
                    "FX_TRANSFER_IN",
                    "FX_TRANSFER_OUT",
                    "POOL_ALLOCATION_DEBIT",
                    "POOL_DEPOSIT",
                    "POOL_WITHDRAWAL",
                ],
            ),
            ("currency__in", ["EUR", "GBP", "KES", "USD"]),
        ),
        name="finance_movement_known_values",
    ),
    models.CheckConstraint(
        condition=models.Q(
            models.Q(
                ("allocation__isnull", True),
                ("fx_transfer__isnull", True),
                ("kind", "POOL_DEPOSIT"),
                ("withdrawal__isnull", True),
                ("delta_minor__gt", 0),
                ("event_id__isnull", True),
                ("event_scope_kind__isnull", True),
                ("fund_pool__isnull", False),
            ),
            models.Q(
                ("allocation__isnull", True),
                ("fx_transfer__isnull", True),
                ("kind", "POOL_WITHDRAWAL"),
                ("withdrawal__isnull", False),
                ("delta_minor__lt", 0),
                ("event_id__isnull", True),
                ("event_scope_kind__isnull", True),
                ("fund_pool__isnull", False),
            ),
            models.Q(
                ("allocation__isnull", False),
                ("fx_transfer__isnull", True),
                ("kind", "POOL_ALLOCATION_DEBIT"),
                ("withdrawal__isnull", True),
                ("delta_minor__lt", 0),
                ("event_id__isnull", True),
                ("event_scope_kind__isnull", True),
                ("fund_pool__isnull", False),
            ),
            models.Q(
                ("allocation__isnull", False),
                ("fx_transfer__isnull", True),
                ("kind", "ALLOCATION_DISBURSEMENT"),
                ("withdrawal__isnull", True),
                ("delta_minor__gt", 0),
                ("event_id__isnull", False),
                ("event_scope_kind", "EVENT"),
                ("fund_pool__isnull", True),
            ),
            models.Q(
                ("allocation__isnull", True),
                ("fx_transfer__isnull", False),
                ("kind", "FX_TRANSFER_OUT"),
                ("withdrawal__isnull", True),
                ("delta_minor__lt", 0),
                ("event_id__isnull", True),
                ("event_scope_kind__isnull", True),
                ("fund_pool__isnull", False),
            ),
            models.Q(
                ("allocation__isnull", True),
                ("fx_transfer__isnull", False),
                ("kind", "FX_TRANSFER_IN"),
                ("withdrawal__isnull", True),
                ("delta_minor__gt", 0),
                ("event_id__isnull", True),
                ("event_scope_kind__isnull", True),
                ("fund_pool__isnull", False),
            ),
            _connector="OR",
        ),
        name="finance_movement_leg_shape",
    ),
    models.UniqueConstraint(
        condition=models.Q(("fx_transfer__isnull", False)),
        fields=("fx_transfer", "kind"),
        name="finance_movement_one_exchange_leg",
    ),
]
TABLES = ["FXRateQuote", "FXConversionTransfer", "FXLot", "FXLotConsumption", "FXLotRestoration"]


# After every change a migration works out all related tables again, which takes seconds on a small machine. Here that
# comes before the first statement, so the tables in use are locked for the statements only. The links of the new tables
# to people and pools are the last statements of all.
def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for name in TABLES:
        schema_editor.create_model(apps.get_model("finance", name))
    movement = apps.get_model("finance", "FundMovement")
    for constraint in MOVEMENT_CHECKS_BEFORE:
        schema_editor.remove_constraint(movement, constraint)
    schema_editor.add_field(movement, movement._meta.get_field("fx_transfer"))
    for constraint in MOVEMENT_CHECKS:
        schema_editor.add_constraint(movement, constraint)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    movement = apps.get_model("finance", "FundMovement")
    for constraint in MOVEMENT_CHECKS:
        schema_editor.remove_constraint(movement, constraint)
    schema_editor.remove_field(movement, movement._meta.get_field("fx_transfer"))
    for constraint in MOVEMENT_CHECKS_BEFORE:
        schema_editor.add_constraint(movement, constraint)
    for name in reversed(TABLES):
        schema_editor.delete_model(apps.get_model("finance", name))


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0006_four_currencies"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="FXConversionTransfer",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("version", models.PositiveIntegerField(default=1)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                        ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                        (
                            "source_currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        (
                            "dest_currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        ("rate_scaled", models.BigIntegerField()),
                        ("functional_rate_scaled", models.BigIntegerField(blank=True, null=True)),
                        ("source_debited_minor", models.BigIntegerField()),
                        ("source_wire_fee_minor", models.BigIntegerField(default=0)),
                        ("intermediary_fee_minor", models.BigIntegerField(default=0)),
                        ("net_converted_minor", models.BigIntegerField()),
                        ("gross_dest_minor", models.BigIntegerField()),
                        ("dest_receiving_fee_minor", models.BigIntegerField(default=0)),
                        ("settled_dest_minor", models.BigIntegerField()),
                        ("reference", models.CharField(blank=True, max_length=64)),
                        (
                            "status",
                            models.CharField(
                                choices=[
                                    ("INITIATED", "Initiated"),
                                    ("APPROVED", "Approved"),
                                    ("SETTLED", "Settled"),
                                    ("CANCELLED", "Cancelled"),
                                ],
                                default="INITIATED",
                                max_length=16,
                            ),
                        ),
                        ("approved_at", models.DateTimeField(blank=True, null=True)),
                        ("settled_at", models.DateTimeField(blank=True, null=True)),
                        ("cancelled_at", models.DateTimeField(blank=True, null=True)),
                        ("cancel_reason", models.CharField(blank=True, max_length=300)),
                    ],
                ),
                migrations.CreateModel(
                    name="FXLot",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        (
                            "currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        (
                            "origin_currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        ("acquired_on", models.DateField()),
                        ("acquired_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                        ("acquired_lot_minor", models.BigIntegerField()),
                        ("acquired_origin_basis_minor", models.BigIntegerField()),
                        ("acquired_functional_kes_minor", models.BigIntegerField()),
                        ("remaining_lot_minor", models.BigIntegerField()),
                        ("remaining_origin_basis_minor", models.BigIntegerField()),
                        ("remaining_functional_kes_minor", models.BigIntegerField()),
                    ],
                ),
                migrations.CreateModel(
                    name="FXLotConsumption",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("position", models.PositiveIntegerField()),
                        ("lot_minor", models.BigIntegerField()),
                        ("origin_basis_minor", models.BigIntegerField()),
                        ("functional_kes_minor", models.BigIntegerField()),
                        ("recorded_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                    ],
                ),
                migrations.CreateModel(
                    name="FXLotRestoration",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("lot_minor", models.BigIntegerField()),
                        ("origin_basis_minor", models.BigIntegerField()),
                        ("functional_kes_minor", models.BigIntegerField()),
                        ("recorded_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                    ],
                ),
                migrations.CreateModel(
                    name="FXRateQuote",
                    fields=[
                        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                        ("version", models.PositiveIntegerField(default=1)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                        ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                        (
                            "base_currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        (
                            "quote_currency",
                            models.CharField(
                                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                            ),
                        ),
                        ("rate_scaled", models.BigIntegerField()),
                        ("effective_date", models.DateField()),
                        ("quote_source", models.CharField(max_length=100)),
                        ("prior_rate_scaled", models.BigIntegerField(blank=True, null=True)),
                        ("needs_approval", models.BooleanField()),
                        ("approved_at", models.DateTimeField(blank=True, null=True)),
                    ],
                ),
                migrations.AddField(
                    model_name="fxconversiontransfer",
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
                    model_name="fxconversiontransfer",
                    name="cancelled_by",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                migrations.AddField(
                    model_name="fxconversiontransfer",
                    name="dest_pool",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="exchanges_in", to="finance.fundpool"
                    ),
                ),
                migrations.AddField(
                    model_name="fxconversiontransfer",
                    name="initiated_by",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                migrations.AddField(
                    model_name="fxconversiontransfer",
                    name="journal_batch",
                    field=models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fx_transfer",
                        to="finance.journalbatch",
                    ),
                ),
                migrations.AddField(
                    model_name="fxconversiontransfer",
                    name="settled_by",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                migrations.AddField(
                    model_name="fxconversiontransfer",
                    name="source_pool",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="exchanges_out", to="finance.fundpool"
                    ),
                ),
                migrations.AddField(
                    model_name="fxlot",
                    name="fund_pool",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="lots", to="finance.fundpool"
                    ),
                ),
                migrations.AddField(
                    model_name="fxlot",
                    name="movement",
                    field=models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="opened_lot",
                        to="finance.fundmovement",
                    ),
                ),
                migrations.AddField(
                    model_name="fxlotconsumption",
                    name="lot",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="consumptions", to="finance.fxlot"
                    ),
                ),
                migrations.AddField(
                    model_name="fxlotconsumption",
                    name="movement",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="lot_consumptions",
                        to="finance.fundmovement",
                    ),
                ),
                migrations.AddField(
                    model_name="fxlotrestoration",
                    name="consumption",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="restorations",
                        to="finance.fxlotconsumption",
                    ),
                ),
                migrations.AddField(
                    model_name="fxlotrestoration",
                    name="movement",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="lot_restorations",
                        to="finance.fundmovement",
                    ),
                ),
                migrations.AddField(
                    model_name="fxratequote",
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
                    model_name="fxratequote",
                    name="prior_quote",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="finance.fxratequote",
                    ),
                ),
                migrations.AddField(
                    model_name="fxratequote",
                    name="recorded_by",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                migrations.AddField(
                    model_name="fxconversiontransfer",
                    name="functional_quote",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="finance.fxratequote",
                    ),
                ),
                migrations.AddField(
                    model_name="fxconversiontransfer",
                    name="rate_quote",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="finance.fxratequote"
                    ),
                ),
                migrations.AddIndex(
                    model_name="fxlot",
                    index=models.Index(
                        condition=models.Q(("remaining_lot_minor__gt", 0)),
                        fields=["fund_pool", "acquired_on", "acquired_at", "id"],
                        name="idx_finance_fxlot_fifo_open",
                    ),
                ),
                migrations.AddIndex(
                    model_name="fxlot",
                    index=models.Index(
                        fields=["fund_pool", "-acquired_on", "-acquired_at", "-id"], name="finance_fxlot_newest"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlot",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                            ("origin_currency__in", ["EUR", "GBP", "KES", "USD"]),
                        ),
                        name="finance_fxlot_known_currencies",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlot",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("acquired_lot_minor__gte", 1),
                            ("acquired_lot_minor__lte", 9007199254740991),
                            ("acquired_origin_basis_minor__gte", 1),
                            ("acquired_origin_basis_minor__lte", 9007199254740991),
                            ("acquired_functional_kes_minor__gte", 1),
                            ("acquired_functional_kes_minor__lte", 9007199254740991),
                        ),
                        name="finance_fxlot_acquired_in_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlot",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("remaining_lot_minor__lte", models.F("acquired_lot_minor")),
                            ("remaining_origin_basis_minor__lte", models.F("acquired_origin_basis_minor")),
                            ("remaining_functional_kes_minor__lte", models.F("acquired_functional_kes_minor")),
                        ),
                        name="finance_fxlot_remaining_within_acquired",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlot",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("remaining_functional_kes_minor", 0),
                                ("remaining_lot_minor", 0),
                                ("remaining_origin_basis_minor", 0),
                            ),
                            models.Q(
                                ("remaining_functional_kes_minor__gte", 0),
                                ("remaining_lot_minor__gt", 0),
                                ("remaining_origin_basis_minor__gte", 0),
                            ),
                            _connector="OR",
                        ),
                        name="finance_fxlot_basis_leaves_with_the_money",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlot",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("origin_currency", models.F("currency")), _negated=True),
                            models.Q(
                                ("acquired_origin_basis_minor", models.F("acquired_lot_minor")),
                                ("remaining_origin_basis_minor", models.F("remaining_lot_minor")),
                            ),
                            _connector="OR",
                        ),
                        name="finance_fxlot_own_currency_costs_itself",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlot",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("currency", "KES"), _negated=True),
                            models.Q(
                                ("acquired_functional_kes_minor", models.F("acquired_lot_minor")),
                                ("remaining_functional_kes_minor", models.F("remaining_lot_minor")),
                            ),
                            _connector="OR",
                        ),
                        name="finance_fxlot_shillings_are_worth_themselves",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlot",
                    constraint=models.UniqueConstraint(
                        condition=models.Q(("movement__isnull", True)),
                        fields=("fund_pool",),
                        name="finance_fxlot_one_opening_lot",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlotconsumption",
                    constraint=models.UniqueConstraint(
                        fields=("movement", "position"), name="finance_fxconsumption_unique_position"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlotconsumption",
                    constraint=models.UniqueConstraint(
                        fields=("movement", "lot"), name="finance_fxconsumption_one_per_lot"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlotconsumption",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("lot_minor__gte", 1),
                            ("lot_minor__lte", 9007199254740991),
                            ("origin_basis_minor__gte", 0),
                            ("origin_basis_minor__lte", 9007199254740991),
                            ("functional_kes_minor__gte", 0),
                            ("functional_kes_minor__lte", 9007199254740991),
                        ),
                        name="finance_fxconsumption_in_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlotrestoration",
                    constraint=models.UniqueConstraint(
                        fields=("movement", "consumption"), name="finance_fxrestoration_one_per_draw"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxlotrestoration",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("lot_minor__gte", 1),
                            ("lot_minor__lte", 9007199254740991),
                            ("origin_basis_minor__gte", 0),
                            ("origin_basis_minor__lte", 9007199254740991),
                            ("functional_kes_minor__gte", 0),
                            ("functional_kes_minor__lte", 9007199254740991),
                        ),
                        name="finance_fxrestoration_in_range",
                    ),
                ),
                migrations.AddIndex(
                    model_name="fxratequote",
                    index=models.Index(
                        fields=["base_currency", "quote_currency", "-effective_date"],
                        name="finance_fxquote_latest",
                    ),
                ),
                migrations.AddIndex(
                    model_name="fxratequote",
                    index=models.Index(fields=["-effective_date", "-created_at", "-id"], name="finance_fxquote_newest"),
                ),
                migrations.AddConstraint(
                    model_name="fxratequote",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("base_currency__in", ["EUR", "GBP", "KES", "USD"]),
                            ("quote_currency__in", ["EUR", "GBP", "KES", "USD"]),
                            models.Q(("base_currency", models.F("quote_currency")), _negated=True),
                        ),
                        name="finance_fxquote_two_known_currencies",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxratequote",
                    constraint=models.CheckConstraint(
                        condition=models.Q(("rate_scaled__gte", 1), ("rate_scaled__lte", 10000000000000)),
                        name="finance_fxquote_rate_in_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxratequote",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Trim("quote_source"), models.Value("")
                            ),
                            _negated=True,
                        ),
                        name="finance_fxquote_source_present",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxratequote",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("needs_approval", True),
                                ("prior_quote__isnull", True),
                                ("prior_rate_scaled__isnull", True),
                            ),
                            models.Q(("prior_quote__isnull", False), ("prior_rate_scaled__isnull", False)),
                            _connector="OR",
                        ),
                        name="finance_fxquote_first_needs_approval",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxratequote",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("approved_at__isnull", True), ("approved_by__isnull", True)),
                            models.Q(
                                ("approved_at__isnull", False),
                                ("approved_by__isnull", False),
                                ("needs_approval", True),
                                models.Q(("approved_by", models.F("recorded_by")), _negated=True),
                            ),
                            _connector="OR",
                        ),
                        name="finance_fxquote_approved_by_another",
                    ),
                ),
                migrations.AddIndex(
                    model_name="fxconversiontransfer",
                    index=models.Index(fields=["-created_at", "-id"], name="finance_fxtransfer_newest"),
                ),
                migrations.AddIndex(
                    model_name="fxconversiontransfer",
                    index=models.Index(fields=["source_pool", "-created_at"], name="finance_fxtransfer_by_source"),
                ),
                migrations.AddIndex(
                    model_name="fxconversiontransfer",
                    index=models.Index(fields=["dest_pool", "-created_at"], name="finance_fxtransfer_by_dest"),
                ),
                migrations.AddConstraint(
                    model_name="fxconversiontransfer",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("source_currency__in", ["EUR", "GBP", "KES", "USD"]),
                            ("dest_currency__in", ["EUR", "GBP", "KES", "USD"]),
                            ("status__in", ["APPROVED", "CANCELLED", "INITIATED", "SETTLED"]),
                            models.Q(("source_currency", models.F("dest_currency")), _negated=True),
                        ),
                        name="finance_fxtransfer_known_values",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxconversiontransfer",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("source_debited_minor__gte", 1),
                            ("source_debited_minor__lte", 9007199254740991),
                            ("net_converted_minor__gte", 1),
                            ("net_converted_minor__lte", 9007199254740991),
                            ("gross_dest_minor__gte", 1),
                            ("gross_dest_minor__lte", 9007199254740991),
                            ("settled_dest_minor__gte", 1),
                            ("settled_dest_minor__lte", 9007199254740991),
                            ("source_wire_fee_minor__gte", 0),
                            ("source_wire_fee_minor__lte", 9007199254740991),
                            ("intermediary_fee_minor__gte", 0),
                            ("intermediary_fee_minor__lte", 9007199254740991),
                            ("dest_receiving_fee_minor__gte", 0),
                            ("dest_receiving_fee_minor__lte", 9007199254740991),
                            ("rate_scaled__gte", 1),
                            ("rate_scaled__lte", 10000000000000),
                        ),
                        name="finance_fxtransfer_figures_in_range",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxconversiontransfer",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                models.Q(("source_currency", "KES"), ("dest_currency", "KES"), _connector="OR"),
                                ("functional_quote__isnull", True),
                                ("functional_rate_scaled__isnull", True),
                            ),
                            models.Q(
                                models.Q(("source_currency", "KES"), _negated=True),
                                models.Q(("dest_currency", "KES"), _negated=True),
                                ("functional_quote__isnull", False),
                                ("functional_rate_scaled__isnull", False),
                                ("functional_rate_scaled__gte", 1),
                                ("functional_rate_scaled__lte", 10000000000000),
                            ),
                            _connector="OR",
                        ),
                        name="finance_fxtransfer_values_the_source",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxconversiontransfer",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("approved_by__isnull", True),
                            models.Q(("approved_by", models.F("initiated_by")), _negated=True),
                            _connector="OR",
                        ),
                        name="finance_fxtransfer_approved_by_another",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxconversiontransfer",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            ("settled_by__isnull", True),
                            models.Q(("settled_by", models.F("initiated_by")), _negated=True),
                            _connector="OR",
                        ),
                        name="finance_fxtransfer_settled_by_another",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="fxconversiontransfer",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("cancel_reason", ""),
                                ("status", "INITIATED"),
                                ("approved_at__isnull", True),
                                ("approved_by__isnull", True),
                                ("settled_at__isnull", True),
                                ("settled_by__isnull", True),
                                ("cancelled_at__isnull", True),
                                ("cancelled_by__isnull", True),
                                ("journal_batch__isnull", True),
                            ),
                            models.Q(
                                ("cancel_reason", ""),
                                ("status", "APPROVED"),
                                ("approved_at__isnull", False),
                                ("approved_by__isnull", False),
                                ("cancelled_at__isnull", True),
                                ("cancelled_by__isnull", True),
                                ("journal_batch__isnull", True),
                                ("settled_at__isnull", True),
                                ("settled_by__isnull", True),
                            ),
                            models.Q(
                                ("cancel_reason", ""),
                                ("status", "SETTLED"),
                                ("approved_at__isnull", False),
                                ("approved_by__isnull", False),
                                ("journal_batch__isnull", False),
                                ("settled_at__isnull", False),
                                ("settled_by__isnull", False),
                                ("cancelled_at__isnull", True),
                                ("cancelled_by__isnull", True),
                            ),
                            models.Q(
                                ("status", "CANCELLED"),
                                models.Q(
                                    django.db.models.lookups.Exact(
                                        django.db.models.functions.text.Trim("cancel_reason"), models.Value("")
                                    ),
                                    _negated=True,
                                ),
                                ("cancelled_at__isnull", False),
                                ("cancelled_by__isnull", False),
                                ("journal_batch__isnull", True),
                                ("settled_at__isnull", True),
                                ("settled_by__isnull", True),
                                models.Q(
                                    models.Q(("approved_at__isnull", False), ("approved_by__isnull", False)),
                                    models.Q(("approved_at__isnull", True), ("approved_by__isnull", True)),
                                    _connector="OR",
                                ),
                            ),
                            _connector="OR",
                        ),
                        name="finance_fxtransfer_state_recorded",
                    ),
                ),
                migrations.AlterField(
                    model_name="fundmovement",
                    name="kind",
                    field=models.CharField(
                        choices=[
                            ("POOL_DEPOSIT", "Pool deposit"),
                            ("POOL_WITHDRAWAL", "Pool withdrawal"),
                            ("POOL_ALLOCATION_DEBIT", "Pool allocation debit"),
                            ("ALLOCATION_DISBURSEMENT", "Allocation disbursement"),
                            ("FX_TRANSFER_OUT", "Fx transfer out"),
                            ("FX_TRANSFER_IN", "Fx transfer in"),
                        ],
                        max_length=24,
                    ),
                ),
                *(migrations.RemoveConstraint("fundmovement", check.name) for check in MOVEMENT_CHECKS_BEFORE),
                migrations.AddField(
                    model_name="fundmovement",
                    name="fx_transfer",
                    field=models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movements",
                        to="finance.fxconversiontransfer",
                    ),
                ),
                *(migrations.AddConstraint("fundmovement", check) for check in MOVEMENT_CHECKS),
            ]
        ),
        migrations.RunPython(forward, reverse),
    ]
