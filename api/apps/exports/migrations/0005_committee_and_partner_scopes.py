from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("exports", "0004_alter_exportscope_scope_type"),
    ]

    operations = [
        migrations.AlterField(
            model_name="exportscope",
            name="scope_type",
            field=models.CharField(
                choices=[
                    ("ORGANIZATION", "Organization"),
                    ("EVENT", "Event"),
                    ("SCHOOL", "School"),
                    ("RETREAT_DAY", "Retreat day"),
                    ("RETREAT_SESSION", "Retreat session"),
                    ("GRADUATE", "Graduate"),
                    ("COMMITTEE", "Committee"),
                    ("DONOR_PARTNER", "Donor partner"),
                ],
                max_length=32,
            ),
        ),
    ]
