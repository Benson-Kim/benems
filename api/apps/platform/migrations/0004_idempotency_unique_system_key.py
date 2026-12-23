from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0003_audit_sequence_and_mfa_reset"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="idempotencyrecord",
            constraint=models.UniqueConstraint(
                condition=models.Q(("actor_id__isnull", True)),
                fields=("key", "method", "path"),
                name="platform_idempotency_unique_system_key",
            ),
        ),
    ]
