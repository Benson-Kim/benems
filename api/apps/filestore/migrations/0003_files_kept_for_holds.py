from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("filestore", "0002_row_security"),
    ]

    operations = [
        migrations.RemoveIndex(
            model_name="discardedobject",
            name="filestore_discarded_due_idx",
        ),
        migrations.AddField(
            model_name="discardedobject",
            name="recall",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="discardedobject",
            name="record_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="discardedobject",
            name="removed",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="discardedobject",
            name="scope_id",
            field=models.UUIDField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="discardedobject",
            name="swept_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddIndex(
            model_name="discardedobject",
            index=models.Index(
                condition=models.Q(("recall", False), ("removed", False)),
                fields=["delete_after"],
                name="filestore_discarded_due_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="discardedobject",
            index=models.Index(
                condition=models.Q(("removed", True)), fields=["swept_at"], name="filestore_discarded_swept_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="discardedobject",
            index=models.Index(
                condition=models.Q(("recall", True)), fields=["key"], name="filestore_discarded_recall_idx"
            ),
        ),
    ]
