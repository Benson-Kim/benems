"""The guard looks its names up in a fixed order that ends with temporary objects, and takes a blank id as nobody's."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import REFUSE_UNLESS_RETENTION_PURGE


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor == "postgresql":
        for statement in REFUSE_UNLESS_RETENTION_PURGE[0]:
            schema_editor.execute(statement, params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0010_retention_purge_guard"),
    ]

    # The migration before this one makes the same function, so going back leaves nothing to undo.
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
