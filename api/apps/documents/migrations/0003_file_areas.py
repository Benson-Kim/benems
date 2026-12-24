"""An unchecked original and its rebuilt copy can never stand in for each other."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("documents", "0002_row_security")]

    operations = [
        migrations.AddConstraint(
            model_name="document",
            constraint=models.CheckConstraint(
                condition=models.Q(("output_key", ""), ("output_key__startswith", "clean/"), _connector="OR"),
                name="documents_document_output_area",
            ),
        ),
        migrations.AddConstraint(
            model_name="document",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("quarantine_key", ""), ("quarantine_key__startswith", "quarantine/"), _connector="OR"
                ),
                name="documents_document_quarantine_area",
            ),
        ),
    ]
