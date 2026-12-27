import datetime

import django.db.models.deletion
import django.db.models.expressions
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0007_sponsorship_consents"),
        ("donors", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="beneficiarysponsorshipconsent",
            name="donor_partner",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="consents", to="donors.donorpartner"
            ),
        ),
        migrations.AddField(
            model_name="beneficiarysponsorshipconsent",
            name="policy",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="consents", to="donors.namedsponsorshippolicy"
            ),
        ),
        migrations.AddField(
            model_name="beneficiarysponsorshipconsent",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AddField(
            model_name="beneficiarysponsorshipconsent",
            name="recorded_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddIndex(
            model_name="beneficiarysponsorshipconsent",
            index=models.Index(
                fields=["beneficiary", "donor_partner", "-created_at"], name="beneficiaries_sponsor_recent"
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarysponsorshipconsent",
            constraint=models.CheckConstraint(
                condition=models.Q(("consent_action__in", ["GRANTED", "REVOKED"])),
                name="beneficiaries_sponsorship_known_action",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarysponsorshipconsent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("consent_action", "GRANTED"), _negated=True),
                    ("cross_border_acknowledged", True),
                    _connector="OR",
                ),
                name="beneficiaries_sponsorship_border_told",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarysponsorshipconsent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("consent_action", "GRANTED"),
                        ("expires_at__gt", models.F("created_at")),
                        ("expires_at__isnull", False),
                        (
                            "expires_at__lte",
                            django.db.models.expressions.CombinedExpression(
                                models.F("created_at"), "+", models.Value(datetime.timedelta(days=366))
                            ),
                        ),
                    ),
                    models.Q(("consent_action", "REVOKED"), ("expires_at__isnull", True)),
                    _connector="OR",
                ),
                name="beneficiaries_sponsorship_ends",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarysponsorshipconsent",
            constraint=models.CheckConstraint(
                condition=models.Q(("sealed_note", ""), ("sealed_note__startswith", "gAAAA"), _connector="OR"),
                name="beneficiaries_sponsorship_note_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="beneficiarysponsorshipconsent",
            constraint=models.CheckConstraint(
                condition=models.Q(("recorded_by__isnull", True), ("consent_action", "REVOKED"), _connector="OR"),
                name="beneficiaries_sponsorship_own_yes",
            ),
        ),
    ]
