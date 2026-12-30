from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0012_one_use_of_a_key_whatever_the_access"),
    ]

    operations = [
        migrations.AlterField(
            model_name="outboxmessage",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("sent", "Sent"),
                    ("failed", "Failed"),
                    ("closed", "Closed without sending"),
                    ("unknown", "Sent, with no answer"),
                ],
                default="pending",
                max_length=16,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="outboxmessage",
            name="platform_outbox_sent_without_token",
        ),
        migrations.AddConstraint(
            model_name="outboxmessage",
            constraint=models.CheckConstraint(
                condition=models.Q(("status", "pending"))
                | models.Q(("payload__has_any_keys", ["email", "sealed_token"]), _negated=True),
                name="platform_outbox_delivery_only_while_pending",
            ),
        ),
        migrations.RemoveIndex(
            model_name="outboxmessage",
            name="platform_outbox_due_idx",
        ),
        migrations.AddIndex(
            model_name="outboxmessage",
            index=models.Index(
                fields=["event_type", "status", "available_at"],
                name="platform_outbox_kind_idx",
            ),
        ),
    ]
