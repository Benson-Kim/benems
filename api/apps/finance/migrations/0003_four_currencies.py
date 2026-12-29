from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0008_sponsorship_consent_links"),
        ("documents", "0008_donor_reports"),
        ("finance", "0002_finance_rules"),
        ("schools", "0002_row_access"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="eventbudgetline",
            name="finance_line_known_values",
        ),
        migrations.RemoveConstraint(
            model_name="financialrecord",
            name="finance_record_known_values",
        ),
        migrations.RemoveConstraint(
            model_name="fundmovement",
            name="finance_movement_known_values",
        ),
        migrations.RemoveConstraint(
            model_name="fundpool",
            name="finance_pool_known_currency",
        ),
        migrations.RemoveConstraint(
            model_name="fundpoolwithdrawal",
            name="finance_withdrawal_known_values",
        ),
        migrations.RemoveConstraint(
            model_name="missionallocation",
            name="finance_allocation_known_values",
        ),
        migrations.AlterField(
            model_name="eventbudgetline",
            name="currency",
            field=models.CharField(
                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        migrations.AlterField(
            model_name="financialrecord",
            name="currency",
            field=models.CharField(
                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        migrations.AlterField(
            model_name="fundmovement",
            name="currency",
            field=models.CharField(
                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        migrations.AlterField(
            model_name="fundpool",
            name="currency",
            field=models.CharField(
                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        migrations.AlterField(
            model_name="fundpoolwithdrawal",
            name="currency",
            field=models.CharField(
                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        migrations.AlterField(
            model_name="missionallocation",
            name="currency",
            field=models.CharField(
                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        migrations.AddConstraint(
            model_name="eventbudgetline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("category__in", ["ACCOMMODATION", "MATERIALS", "MEALS", "OTHER", "SUPPORT", "TRAVEL", "VENUE"]),
                    ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                ),
                name="finance_line_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="financialrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["EXPENSE", "INCOME"]), ("currency__in", ["EUR", "GBP", "KES", "USD"])),
                name="finance_record_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundmovement",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        ["ALLOCATION_DISBURSEMENT", "POOL_ALLOCATION_DEBIT", "POOL_DEPOSIT", "POOL_WITHDRAWAL"],
                    ),
                    ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                ),
                name="finance_movement_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpool",
            constraint=models.CheckConstraint(
                condition=models.Q(("currency__in", ["EUR", "GBP", "KES", "USD"])), name="finance_pool_known_currency"
            ),
        ),
        migrations.AddConstraint(
            model_name="fundpoolwithdrawal",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                    ("status__in", ["APPROVED", "CANCELLED", "EXECUTED", "PENDING", "REJECTED"]),
                ),
                name="finance_withdrawal_known_values",
            ),
        ),
        migrations.AddConstraint(
            model_name="missionallocation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("recipient_kind__in", ["BENEFICIARY", "NEED", "SCHOOL"]),
                    ("support_kind__in", ["SCHOLARSHIP", "SUPPORT"]),
                    ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                    ("status__in", ["APPROVED", "DISBURSED", "DRAFT"]),
                ),
                name="finance_allocation_known_values",
            ),
        ),
    ]
