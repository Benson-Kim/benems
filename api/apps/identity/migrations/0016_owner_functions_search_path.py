"""A function that runs with its owner's rights looks temporary objects up last.

Unless its path names them, they come first, and whoever calls it could put a table of their own in front of ours.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

FUNCTIONS = (
    "app_actor_auth_revision()",
    "app_live_grant_rows(text[])",
    "app_is_safeguarding_cleared()",
    "app_is_staff_over(uuid, text[])",
)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor == "postgresql":
        for name in FUNCTIONS:
            schema_editor.execute(f"ALTER FUNCTION {name} SET search_path = pg_catalog, public, pg_temp", params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0015_owner_functions_not_public"),
    ]

    # The migrations that make these functions give them the same path, so going back leaves nothing to undo.
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
