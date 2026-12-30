from django.conf import settings
from django.db import migrations, models

from apps.platform.db.check_changes import Checks, replace_checks


def _checks(*currencies: str) -> Checks:
    known = ("currency__in", list(currencies))
    return {
        "eventbudgetline": models.CheckConstraint(
            condition=models.Q(
                ("category__in", ["ACCOMMODATION", "MATERIALS", "MEALS", "OTHER", "SUPPORT", "TRAVEL", "VENUE"]), known
            ),
            name="finance_line_known_values",
        ),
        "financialrecord": models.CheckConstraint(
            condition=models.Q(("kind__in", ["EXPENSE", "INCOME"]), known), name="finance_record_known_values"
        ),
        "fundmovement": models.CheckConstraint(
            condition=models.Q(
                ("kind__in", ["ALLOCATION_DISBURSEMENT", "POOL_ALLOCATION_DEBIT", "POOL_DEPOSIT", "POOL_WITHDRAWAL"]),
                known,
            ),
            name="finance_movement_known_values",
        ),
        "fundpool": models.CheckConstraint(condition=models.Q(known), name="finance_pool_known_currency"),
        "fundpoolwithdrawal": models.CheckConstraint(
            condition=models.Q(known, ("status__in", ["APPROVED", "CANCELLED", "EXECUTED", "PENDING", "REJECTED"])),
            name="finance_withdrawal_known_values",
        ),
        "missionallocation": models.CheckConstraint(
            condition=models.Q(
                ("recipient_kind__in", ["BENEFICIARY", "NEED", "SCHOOL"]),
                ("support_kind__in", ["SCHOLARSHIP", "SUPPORT"]),
                known,
                ("status__in", ["APPROVED", "DISBURSED", "DRAFT"]),
            ),
            name="finance_allocation_known_values",
        ),
    }


BEFORE, AFTER = _checks("KES", "USD"), _checks("EUR", "GBP", "KES", "USD")


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0008_sponsorship_consent_links"),
        ("documents", "0008_donor_reports"),
        ("finance", "0005_ledger_rules"),
        ("schools", "0002_row_access"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        *(
            migrations.AlterField(
                model_name=model_name,
                name="currency",
                field=models.CharField(
                    choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
                ),
            )
            for model_name in AFTER
        ),
        *replace_checks("finance", BEFORE, AFTER),
    ]
