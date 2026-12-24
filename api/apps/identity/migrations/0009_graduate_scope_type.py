from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0008_grants_scheduled_ahead"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="invitation",
            name="identity_invitation_known_scope_type",
        ),
        migrations.RemoveConstraint(
            model_name="rolegrant",
            name="identity_grant_known_scope_type",
        ),
        migrations.RemoveConstraint(
            model_name="scopenode",
            name="identity_scope_known_kind",
        ),
        migrations.AlterField(
            model_name="invitation",
            name="scope_type",
            field=models.CharField(
                choices=[
                    ("ORGANIZATION", "Organization"),
                    ("EVENT", "Event"),
                    ("SCHOOL", "School"),
                    ("RETREAT_DAY", "Retreat day"),
                    ("RETREAT_SESSION", "Retreat session"),
                    ("GRADUATE", "Graduate"),
                ],
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="rolegrant",
            name="scope_type",
            field=models.CharField(
                choices=[
                    ("ORGANIZATION", "Organization"),
                    ("EVENT", "Event"),
                    ("SCHOOL", "School"),
                    ("RETREAT_DAY", "Retreat day"),
                    ("RETREAT_SESSION", "Retreat session"),
                    ("GRADUATE", "Graduate"),
                ],
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="scopenode",
            name="kind",
            field=models.CharField(
                choices=[
                    ("ORGANIZATION", "Organization"),
                    ("EVENT", "Event"),
                    ("SCHOOL", "School"),
                    ("RETREAT_DAY", "Retreat day"),
                    ("RETREAT_SESSION", "Retreat session"),
                    ("GRADUATE", "Graduate"),
                ],
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="scopenode",
            name="parent_kind",
            field=models.CharField(
                blank=True,
                choices=[
                    ("ORGANIZATION", "Organization"),
                    ("EVENT", "Event"),
                    ("SCHOOL", "School"),
                    ("RETREAT_DAY", "Retreat day"),
                    ("RETREAT_SESSION", "Retreat session"),
                    ("GRADUATE", "Graduate"),
                ],
                max_length=32,
                null=True,
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_type", "GRADUATE"), _negated=True), ("scope_id__isnull", False), _connector="OR"
                ),
                name="identity_invitation_graduate_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "scope_type__in",
                        ["EVENT", "GRADUATE", "ORGANIZATION", "RETREAT_DAY", "RETREAT_SESSION", "SCHOOL"],
                    )
                ),
                name="identity_invitation_known_scope_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_type", "GRADUATE"), _negated=True), ("scope_id__isnull", False), _connector="OR"
                ),
                name="identity_grant_graduate_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "scope_type__in",
                        ["EVENT", "GRADUATE", "ORGANIZATION", "RETREAT_DAY", "RETREAT_SESSION", "SCHOOL"],
                    )
                ),
                name="identity_grant_known_scope_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("kind__in", ["EVENT", "GRADUATE", "ORGANIZATION", "RETREAT_DAY", "RETREAT_SESSION", "SCHOOL"])
                ),
                name="identity_scope_known_kind",
            ),
        ),
    ]
