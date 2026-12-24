import uuid

import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import apps.finance.fields


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("identity", "0005_actor_grant_check"),
        ("missions", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="FundPool",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=128)),
                ("currency", models.CharField(choices=[("KES", "KES"), ("USD", "USD")], max_length=3)),
                ("pool_balance_minor", models.BigIntegerField(default=0)),
                ("reserved_minor", models.BigIntegerField(default=0)),
                ("spent_minor", models.BigIntegerField(default=0)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        django.db.models.functions.text.Lower("name"), name="finance_pool_unique_name"
                    ),
                    models.UniqueConstraint(fields=("id", "currency"), name="finance_pool_id_currency"),
                    models.CheckConstraint(
                        condition=models.Q(("currency__in", ["KES", "USD"])), name="finance_pool_known_currency"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("pool_balance_minor__gte", 0), ("reserved_minor__gte", 0), ("spent_minor__gte", 0)
                        ),
                        name="finance_pool_amounts_not_negative",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "pool_balance_minor__gte",
                                django.db.models.expressions.CombinedExpression(
                                    models.F("spent_minor"), "+", models.F("reserved_minor")
                                ),
                            )
                        ),
                        name="finance_pool_never_overdrawn",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="EventBudgetLine",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("currency", models.CharField(choices=[("KES", "KES"), ("USD", "USD")], max_length=3)),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("TRAVEL", "TRAVEL"),
                            ("ACCOMMODATION", "ACCOMMODATION"),
                            ("MEALS", "MEALS"),
                            ("VENUE", "VENUE"),
                            ("MATERIALS", "MATERIALS"),
                            ("SUPPORT", "SUPPORT"),
                            ("OTHER", "OTHER"),
                        ],
                        max_length=16,
                    ),
                ),
                ("description", models.CharField(max_length=200)),
                ("planned_minor", models.BigIntegerField()),
                ("reserved_minor", models.BigIntegerField(default=0)),
                ("spent_minor", models.BigIntegerField(default=0)),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="budget_lines",
                        to="missions.programmeevent",
                    ),
                ),
                (
                    "fund_pool",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="budget_lines",
                        to="finance.fundpool",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="MissionAllocation",
            fields=[
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("currency", models.CharField(choices=[("KES", "KES"), ("USD", "USD")], max_length=3)),
                ("amount_minor", models.BigIntegerField()),
                ("purpose", models.CharField(max_length=300)),
                (
                    "support_kind",
                    models.CharField(choices=[("SCHOLARSHIP", "SCHOLARSHIP"), ("SUPPORT", "SUPPORT")], max_length=16),
                ),
                (
                    "recipient_kind",
                    models.CharField(
                        choices=[("BENEFICIARY", "BENEFICIARY"), ("SCHOOL", "SCHOOL"), ("NEED", "NEED")], max_length=16
                    ),
                ),
                ("beneficiary_id", models.UUIDField(blank=True, null=True)),
                ("school_kind", models.CharField(blank=True, max_length=32, null=True)),
                ("need", models.CharField(blank=True, max_length=80)),
                ("people_count", models.PositiveIntegerField(blank=True, null=True)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("DRAFT", "DRAFT"),
                            ("APPROVED", "APPROVED"),
                            ("PAID", "PAID"),
                            ("REVERSED", "REVERSED"),
                            ("DISCARDED", "DISCARDED"),
                        ],
                        default="DRAFT",
                        max_length=16,
                    ),
                ),
                ("contributor_user_ids", apps.finance.fields.UuidListField()),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("closed_reason", models.CharField(blank=True, max_length=300)),
                (
                    "approved_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="allocations_approved",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "budget_line",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="allocations",
                        to="finance.eventbudgetline",
                    ),
                ),
                (
                    "mission",
                    models.ForeignKey(
                        db_column="event_id",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="allocations",
                        to="missions.missiontrip",
                    ),
                ),
                (
                    "school",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="identity.scopenode",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="FundMovement",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("DEPOSIT", "DEPOSIT"),
                            ("WITHDRAWAL", "WITHDRAWAL"),
                            ("RESERVE", "RESERVE"),
                            ("RELEASE", "RELEASE"),
                            ("SPEND", "SPEND"),
                            ("REFUND", "REFUND"),
                        ],
                        max_length=16,
                    ),
                ),
                ("amount_minor", models.BigIntegerField()),
                ("reason", models.CharField(blank=True, max_length=300)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "budget_line",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="movements",
                        to="finance.eventbudgetline",
                    ),
                ),
                (
                    "fund_pool",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="movements", to="finance.fundpool"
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
            index=models.Index(fields=["event", "created_at", "id"], name="finance_line_event_idx"),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.UniqueConstraint(
                fields=("id", "event", "currency"), name="finance_line_id_event_currency"
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(("currency__in", ["KES", "USD"])), name="finance_line_known_currency"
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("category__in", ["ACCOMMODATION", "MATERIALS", "MEALS", "OTHER", "SUPPORT", "TRAVEL", "VENUE"])
                ),
                name="finance_line_known_category",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(("planned_minor__gt", 0), ("reserved_minor__gte", 0), ("spent_minor__gte", 0)),
                name="finance_line_amounts_not_negative",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "planned_minor__gte",
                        django.db.models.expressions.CombinedExpression(
                            models.F("spent_minor"), "+", models.F("reserved_minor")
                        ),
                    )
                ),
                name="finance_line_within_plan",
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("fund_pool__isnull", False), models.Q(("reserved_minor", 0), ("spent_minor", 0)), _connector="OR"
                ),
                name="finance_line_money_needs_pool",
            ),
        ),
        migrations.AddIndex(
            model_name="missionallocation",
            index=models.Index(fields=["mission", "created_at", "id"], name="finance_allocation_event_idx"),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(("currency__in", ["KES", "USD"])), name="finance_allocation_known_currency"
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount_minor__gt", 0)), name="finance_allocation_amount_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status__in", ["APPROVED", "DISCARDED", "DRAFT", "PAID", "REVERSED"]),
                    ("support_kind__in", ["SCHOLARSHIP", "SUPPORT"]),
                ),
                name="finance_allocation_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("status__in", ["APPROVED", "PAID"]),
                        ("approved_at__isnull", False),
                        ("approved_by__isnull", False),
                    ),
                    models.Q(
                        ("status__in", ["DRAFT", "DISCARDED"]),
                        ("approved_at__isnull", True),
                        ("approved_by__isnull", True),
                    ),
                    models.Q(("approved_at__isnull", False), ("approved_by__isnull", False), ("status", "REVERSED")),
                    _connector="OR",
                ),
                name="finance_allocation_approver_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("closed_reason", ""), ("status__in", ["DRAFT", "APPROVED", "PAID"])),
                    models.Q(
                        ("closed_reason", django.db.models.functions.text.Trim(models.F("closed_reason"))),
                        ("status__in", ["REVERSED", "DISCARDED"]),
                        models.Q(("closed_reason", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="finance_allocation_reason_when_closed",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("beneficiary_id__isnull", False),
                        ("need", ""),
                        ("people_count__isnull", True),
                        ("recipient_kind", "BENEFICIARY"),
                        ("school__isnull", True),
                        ("school_kind__isnull", True),
                    ),
                    models.Q(
                        ("beneficiary_id__isnull", True),
                        ("need", ""),
                        ("people_count__gt", 0),
                        ("people_count__isnull", False),
                        ("recipient_kind", "SCHOOL"),
                        ("school__isnull", False),
                        ("school_kind", "SCHOOL"),
                        ("school_kind__isnull", False),
                    ),
                    models.Q(
                        ("beneficiary_id__isnull", True),
                        ("people_count__gt", 0),
                        ("people_count__isnull", False),
                        ("recipient_kind", "NEED"),
                        ("school__isnull", True),
                        ("school_kind__isnull", True),
                        models.Q(("need", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="finance_allocation_recipient_matches_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.UniqueConstraint(
                condition=models.Q(("beneficiary_id__isnull", False), ("status__in", ["DRAFT", "APPROVED", "PAID"])),
                fields=("mission", "beneficiary_id", "support_kind"),
                name="finance_one_live_allocation_per_student",
            ),
        ),
        migrations.AddIndex(
            model_name="fundmovement",
            index=models.Index(fields=["fund_pool", "created_at", "id"], name="finance_movement_pool_idx"),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.CheckConstraint(
                condition=models.Q(("amount_minor__gt", 0)), name="finance_movement_amount_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("allocation__isnull", True),
                        ("budget_line__isnull", True),
                        ("kind__in", ["DEPOSIT", "WITHDRAWAL"]),
                    ),
                    models.Q(
                        ("allocation__isnull", False),
                        ("budget_line__isnull", False),
                        ("kind__in", ["RESERVE", "RELEASE", "SPEND", "REFUND"]),
                    ),
                    _connector="OR",
                ),
                name="finance_movement_names_its_allocation",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.UniqueConstraint(
                condition=models.Q(("allocation__isnull", False)),
                fields=("allocation", "kind"),
                name="finance_movement_once_per_step",
            ),
        ),
    ]
