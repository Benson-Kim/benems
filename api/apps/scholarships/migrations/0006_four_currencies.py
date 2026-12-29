from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("scholarships", "0005_rubric_and_score_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="scholarshipaward",
            name="scholarships_award_amount_and_currency",
        ),
        migrations.AlterField(
            model_name="scholarshipaward",
            name="currency",
            field=models.CharField(
                blank=True, choices=[("KES", "Kes"), ("USD", "Usd"), ("EUR", "Eur"), ("GBP", "Gbp")], max_length=3
            ),
        ),
        migrations.AddConstraint(
            model_name="scholarshipaward",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("amount_minor__isnull", True), ("currency", "")),
                    models.Q(
                        ("amount_minor__gt", 0),
                        ("amount_minor__isnull", False),
                        ("currency__in", ["EUR", "GBP", "KES", "USD"]),
                    ),
                    _connector="OR",
                ),
                name="scholarships_award_amount_and_currency",
            ),
        ),
    ]
