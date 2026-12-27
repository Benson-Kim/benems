from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("publications", "0003_kept_figures")]

    operations = [
        migrations.AddField(
            model_name="snapshotcohort",
            name="joins_digest",
            field=models.CharField(blank=True, default="", editable=False, max_length=64),
        ),
    ]
