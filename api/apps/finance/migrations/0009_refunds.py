import uuid
from typing import Any

import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.db.models import Q

MOVEMENT_KINDS = [
    "ALLOCATION_DISBURSEMENT",
    "ALLOCATION_REFUND",
    "FX_TRANSFER_IN",
    "FX_TRANSFER_OUT",
    "POOL_ALLOCATION_DEBIT",
    "POOL_DEPOSIT",
    "POOL_REFUND",
    "POOL_WITHDRAWAL",
]
POOL_ENTRIES = ["ALLOCATION_DISBURSEMENT", "FX_CONVERSION", "POOL_DEPOSIT", "POOL_REFUND", "POOL_WITHDRAWAL"]
OTHER_ENTRIES = [
    "BANK_FEE_ADJUSTMENT",
    "DONOR_PLEDGE_RECOGNITION",
    "DONOR_REMITTANCE_RECEIPT",
    "EVENT_RECORD",
    "GRANT_CLOSEOUT",
    "GRANT_OVERHEAD_ALLOCATION",
    "IMPREST_ISSUANCE",
    "IMPREST_SETTLEMENT",
    "MANUAL_VOUCHER",
    "NET_ASSET_RELEASE",
    "PAYMENT_EXECUTION",
    "RETURNED_PAYMENT_REVERSAL",
    "REVERSAL",
    "SAFEGUARDING_VOUCHER",
    "SCHOLARSHIP_DISBURSEMENT",
    "SCHOLARSHIP_REFUND",
    "VENDOR_INVOICE_ACCRUAL",
    "YEAR_END_CLOSE",
]
REFUNDS = {"POOL_REFUND", "ALLOCATION_REFUND"}
IN_A_POOL = Q(fund_pool__isnull=False, event_id__isnull=True, event_scope_kind__isnull=True)
ON_AN_EVENT = Q(fund_pool__isnull=True, event_id__isnull=False, event_scope_kind="EVENT")


def _movement_checks(*, with_refunds: bool) -> list[models.CheckConstraint]:
    def leg(kind: str, source: str = "") -> Q:
        names = {f"{name}__isnull": name != source for name in ("allocation", "withdrawal", "fx_transfer")}
        if with_refunds:
            names["refunds__isnull"] = kind not in REFUNDS
        return Q(kind=kind, **names)

    received, paid = Q(delta_minor__gt=0), Q(delta_minor__lt=0)
    refunds = [
        leg("POOL_REFUND", "withdrawal") & received & IN_A_POOL,
        leg("POOL_REFUND", "allocation") & received & IN_A_POOL,
        leg("ALLOCATION_REFUND", "allocation") & paid & ON_AN_EVENT,
    ]
    shapes = [
        leg("POOL_DEPOSIT") & received & IN_A_POOL,
        leg("POOL_WITHDRAWAL", "withdrawal") & paid & IN_A_POOL,
        leg("POOL_ALLOCATION_DEBIT", "allocation") & paid & IN_A_POOL,
        leg("ALLOCATION_DISBURSEMENT", "allocation") & received & ON_AN_EVENT,
        *(refunds if with_refunds else []),
        leg("FX_TRANSFER_OUT", "fx_transfer") & paid & IN_A_POOL,
        leg("FX_TRANSFER_IN", "fx_transfer") & received & IN_A_POOL,
    ]
    shape = Q()
    for one in shapes:
        shape |= one
    kinds = [kind for kind in MOVEMENT_KINDS if with_refunds or kind not in REFUNDS]
    return [
        models.CheckConstraint(
            condition=Q(("kind__in", kinds), ("currency__in", ["EUR", "GBP", "KES", "USD"])),
            name="finance_movement_known_values",
        ),
        models.CheckConstraint(condition=shape, name="finance_movement_leg_shape"),
    ]


def _entry_checks(*, with_refunds: bool) -> list[models.CheckConstraint]:
    pool_entries = [kind for kind in POOL_ENTRIES if with_refunds or kind not in REFUNDS]
    return [
        models.CheckConstraint(
            condition=Q(source_kind__in=sorted([*pool_entries, *OTHER_ENTRIES])), name="finance_batch_known_source"
        ),
        models.CheckConstraint(
            condition=Q(source_kind__in=pool_entries, source_movement__isnull=False, voucher__isnull=True)
            | Q(source_kind="EVENT_RECORD", source_movement__isnull=True, voucher__isnull=True)
            | Q(source_kind="REVERSAL", source_movement__isnull=True)
            | (
                ~Q(source_kind__in=[*pool_entries, "EVENT_RECORD", "REVERSAL"])
                & Q(source_movement__isnull=True, voucher__isnull=False)
            ),
            name="finance_batch_names_what_it_follows",
        ),
    ]


BEFORE = {"fundmovement": _movement_checks(with_refunds=False), "journalbatch": _entry_checks(with_refunds=False)}
AFTER = {"fundmovement": _movement_checks(with_refunds=True), "journalbatch": _entry_checks(with_refunds=True)}
ADDED: dict[str, models.BaseConstraint] = {
    "fxlotrestoration": models.UniqueConstraint(
        fields=("movement", "position"), name="finance_fxrestoration_unique_position"
    ),
    "fxratequote": models.CheckConstraint(
        condition=Q(
            Q(("rejected_at__isnull", True), ("rejected_by__isnull", True), ("rejection_reason", "")),
            Q(
                ("rejected_at__isnull", False),
                ("rejected_by__isnull", False),
                Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("rejection_reason"), models.Value("")
                    ),
                    _negated=True,
                ),
                ("approved_at__isnull", True),
                ("needs_approval", True),
            ),
            _connector="OR",
        ),
        name="finance_fxquote_rejected_while_waiting",
    ),
}
# In the order they are added: the links to people and payments last. Nothing has been put back into lots before this,
# so the position needs no value for earlier rows.
FIELDS: list[tuple[str, str, "models.Field[Any, Any]"]] = [
    ("fxlotrestoration", "position", models.PositiveIntegerField()),
    ("fxratequote", "rejected_at", models.DateTimeField(blank=True, null=True)),
    ("fxratequote", "rejection_reason", models.CharField(blank=True, max_length=300)),
    (
        "fxratequote",
        "rejected_by",
        models.ForeignKey(
            blank=True,
            null=True,
            on_delete=django.db.models.deletion.PROTECT,
            related_name="+",
            to=settings.AUTH_USER_MODEL,
        ),
    ),
    (
        "fundmovement",
        "refunds",
        models.ForeignKey(
            blank=True,
            null=True,
            on_delete=django.db.models.deletion.PROTECT,
            related_name="refunded_by",
            to="finance.fundmovement",
        ),
    ),
]


def _person(*, required: bool = False) -> "models.Field[Any, Any]":
    return models.ForeignKey(
        blank=not required,
        null=not required,
        on_delete=django.db.models.deletion.PROTECT,
        related_name="+",
        to=settings.AUTH_USER_MODEL,
    )


def _filled(name: str) -> Q:
    trimmed = django.db.models.functions.text.Trim(name)
    return Q(django.db.models.lookups.Exact(trimmed, models.Value("")), _negated=True)


UNCONFIRMED = Q(confirmed_by__isnull=True, confirmed_at__isnull=True, movement__isnull=True)
CONFIRMED = Q(confirmed_by__isnull=False, confirmed_at__isnull=False, movement__isnull=False)
STANDING = Q(rejected_by__isnull=True, rejected_at__isnull=True, rejection_reason="")
REJECTED = Q(rejected_by__isnull=False, rejected_at__isnull=False) & _filled("rejection_reason")
REFUND_RECORD = migrations.CreateModel(
    name="FundPoolRefund",
    fields=[
        ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
        ("version", models.PositiveIntegerField(default=1)),
        ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
        ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
        ("amount_minor", models.BigIntegerField()),
        ("reference", models.CharField(blank=True, max_length=64)),
        (
            "status",
            models.CharField(
                choices=[("WAITING", "Waiting"), ("CONFIRMED", "Confirmed"), ("REJECTED", "Rejected")],
                default="WAITING",
                max_length=16,
            ),
        ),
        ("confirmed_at", models.DateTimeField(blank=True, null=True)),
        ("rejected_at", models.DateTimeField(blank=True, null=True)),
        ("rejection_reason", models.CharField(blank=True, max_length=300)),
        ("confirmed_by", _person()),
        (
            "fund_pool",
            models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="refunds", to="finance.fundpool"
            ),
        ),
        (
            "movement",
            models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="refund_record",
                to="finance.fundmovement",
            ),
        ),
        (
            "payment",
            models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="refund_records", to="finance.fundmovement"
            ),
        ),
        ("recorded_by", _person(required=True)),
        ("rejected_by", _person()),
    ],
    options={
        "indexes": [models.Index(fields=["fund_pool", "-created_at", "-id"], name="finance_refund_by_pool")],
        "constraints": [
            models.CheckConstraint(
                condition=Q(amount_minor__gt=0, amount_minor__lte=9_007_199_254_740_991),
                name="finance_refund_amount_in_range",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["CONFIRMED", "REJECTED", "WAITING"]), name="finance_refund_known_status"
            ),
            models.CheckConstraint(
                condition=Q(confirmed_by__isnull=True) | ~Q(confirmed_by=models.F("recorded_by")),
                name="finance_refund_confirmed_by_another",
            ),
            models.CheckConstraint(
                condition=(Q(status="WAITING") & UNCONFIRMED & STANDING)
                | (Q(status="CONFIRMED") & CONFIRMED & STANDING)
                | (Q(status="REJECTED") & UNCONFIRMED & REJECTED),
                name="finance_refund_state_recorded",
            ),
        ],
    },
)


# After every change a migration works out all related tables again, which takes seconds on a small machine. Here that
# comes before the first statement, so the tables in use are locked for the statements only.
def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for model_name, checks in BEFORE.items():
        for check in checks:
            schema_editor.remove_constraint(apps.get_model("finance", model_name), check)
    for model_name, name, _ in FIELDS:
        model = apps.get_model("finance", model_name)
        schema_editor.add_field(model, model._meta.get_field(name))
    for model_name, constraint in ADDED.items():
        schema_editor.add_constraint(apps.get_model("finance", model_name), constraint)
    for model_name, checks in AFTER.items():
        for check in checks:
            schema_editor.add_constraint(apps.get_model("finance", model_name), check)
    schema_editor.create_model(apps.get_model("finance", "fundpoolrefund"))


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    schema_editor.delete_model(apps.get_model("finance", "fundpoolrefund"))
    for model_name, checks in AFTER.items():
        for check in checks:
            schema_editor.remove_constraint(apps.get_model("finance", model_name), check)
    for model_name, constraint in ADDED.items():
        schema_editor.remove_constraint(apps.get_model("finance", model_name), constraint)
    for model_name, name, _ in reversed(FIELDS):
        model = apps.get_model("finance", model_name)
        schema_editor.remove_field(model, model._meta.get_field(name))
    for model_name, checks in BEFORE.items():
        for check in checks:
            schema_editor.add_constraint(apps.get_model("finance", model_name), check)


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0008_exchange_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                REFUND_RECORD,
                *(
                    migrations.RemoveConstraint(model_name, check.name)
                    for model_name, checks in BEFORE.items()
                    for check in checks
                ),
                *(migrations.AddField(model_name, name, field) for model_name, name, field in FIELDS),
                migrations.AlterField(
                    "fundmovement",
                    "kind",
                    models.CharField(
                        choices=[
                            ("POOL_DEPOSIT", "Pool deposit"),
                            ("POOL_WITHDRAWAL", "Pool withdrawal"),
                            ("POOL_ALLOCATION_DEBIT", "Pool allocation debit"),
                            ("ALLOCATION_DISBURSEMENT", "Allocation disbursement"),
                            ("POOL_REFUND", "Pool refund"),
                            ("ALLOCATION_REFUND", "Allocation refund"),
                            ("FX_TRANSFER_OUT", "Fx transfer out"),
                            ("FX_TRANSFER_IN", "Fx transfer in"),
                        ],
                        max_length=24,
                    ),
                ),
                migrations.AlterField(
                    "journalbatch",
                    "source_kind",
                    models.CharField(
                        choices=[
                            ("POOL_DEPOSIT", "Pool deposit"),
                            ("POOL_WITHDRAWAL", "Pool withdrawal"),
                            ("ALLOCATION_DISBURSEMENT", "Allocation disbursement"),
                            ("POOL_REFUND", "Pool refund"),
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
                *(migrations.AddConstraint(model_name, constraint) for model_name, constraint in ADDED.items()),
                *(
                    migrations.AddConstraint(model_name, check)
                    for model_name, checks in AFTER.items()
                    for check in checks
                ),
            ]
        ),
        migrations.RunPython(forward, reverse),
    ]
