from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("filestore", "0003_files_kept_for_holds"),
    ]

    operations = [
        migrations.AddField(
            model_name="discardedobject",
            name="lease_until",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
