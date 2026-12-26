import uuid

import django.db.models.functions.comparison
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0008_restore_control_copies"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="idempotencyrecord",
            name="platform_idempotency_unique_key",
        ),
        migrations.AddField(
            model_name="idempotencyrecord",
            name="active_grant_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="idempotencyrecord",
            name="authorization_revision",
            field=models.PositiveIntegerField(default=1),
        ),
        migrations.AddConstraint(
            model_name="idempotencyrecord",
            constraint=models.UniqueConstraint(
                models.F("actor_id"),
                django.db.models.functions.comparison.Coalesce(
                    "active_grant_id",
                    models.Value(uuid.UUID("00000000-0000-0000-0000-000000000000"), output_field=models.UUIDField()),
                ),
                models.F("authorization_revision"),
                models.F("key"),
                models.F("method"),
                models.F("path"),
                condition=models.Q(("actor_id__isnull", False)),
                name="platform_idempotency_unique_key",
            ),
        ),
    ]
