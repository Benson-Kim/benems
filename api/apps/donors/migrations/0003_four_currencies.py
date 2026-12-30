from django.conf import settings
from django.db import migrations, models

from apps.platform.db.check_changes import Checks, replace_checks


def _checks(*currencies: str) -> Checks:
    return {
        "donorfundedprogrammelink": models.CheckConstraint(
            condition=models.Q(
                ("programme_kind__in", ["fund_pool", "programme_event", "scholarship_cycle"]),
                ("currency__in", list(currencies)),
            ),
            name="donors_programme_known_values",
        )
    }


class Migration(migrations.Migration):
    dependencies = [
        ("donors", "0002_donor_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="donorfundedprogrammelink",
            name="currency",
            field=models.CharField(
                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        *replace_checks("donors", _checks("KES", "USD"), _checks("EUR", "GBP", "KES", "USD")),
    ]
