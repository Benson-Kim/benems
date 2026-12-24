"""A grant scheduled ahead may wait beside the one in force; still one active grant otherwise."""

import datetime
import uuid

import django.db.models.functions.comparison
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0007_account_table_security"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="rolegrant",
            name="identity_grant_unique_active",
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.UniqueConstraint(
                models.F("user"),
                models.F("role"),
                models.F("scope_type"),
                django.db.models.functions.comparison.Coalesce(
                    "scope_id",
                    models.Value(uuid.UUID("00000000-0000-0000-0000-000000000000"), output_field=models.UUIDField()),
                ),
                models.F("scope_key"),
                models.Case(
                    models.When(then=models.F("valid_from"), valid_from__gt=models.F("created_at")),
                    default=models.Value(datetime.datetime(1970, 1, 1, 0, 0, tzinfo=datetime.UTC)),
                ),
                condition=models.Q(("revoked_at__isnull", True)),
                name="identity_grant_unique_active",
            ),
        ),
    ]
