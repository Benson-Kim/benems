from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="DiscardedObject",
            fields=[
                ("key", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("delete_after", models.DateTimeField()),
            ],
            options={
                "indexes": [models.Index(fields=["delete_after"], name="filestore_discarded_due_idx")],
            },
        ),
    ]
