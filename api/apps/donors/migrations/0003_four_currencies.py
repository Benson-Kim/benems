from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("donors", "0002_donor_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="donorfundedprogrammelink",
            name="donors_programme_known_values",
        ),
        migrations.AlterField(
            model_name="donorfundedprogrammelink",
            name="currency",
            field=models.CharField(
                choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        migrations.AddConstraint(
            model_name="donorfundedprogrammelink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("programme_kind__in", ["fund_pool", "programme_event", "scholarship_cycle"]),
                    ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                ),
                name="donors_programme_known_values",
            ),
        ),
    ]
