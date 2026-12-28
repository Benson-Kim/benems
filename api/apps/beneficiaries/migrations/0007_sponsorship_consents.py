import uuid

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0006_adult_transition_rules"),
    ]

    operations = [
        migrations.CreateModel(
            name="BeneficiarySponsorshipConsent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "consent_action",
                    models.CharField(choices=[("GRANTED", "GRANTED"), ("REVOKED", "REVOKED")], max_length=16),
                ),
                ("cross_border_acknowledged", models.BooleanField(default=False)),
                ("granted_scopes_json", models.JSONField(default=list)),
                ("sealed_note", models.TextField(blank=True)),
                ("expires_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "beneficiary",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="sponsorship_consents",
                        to="beneficiaries.beneficiary",
                    ),
                ),
            ],
        ),
    ]
