"""A person uses a key once for each address, whatever access they have when they repeat the request."""

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

# A key already used under several grants stays with the latest use. The others are kept for the purge, as an expired
# reply is, and repeating one of them is refused.
KEEP_THE_LATEST = """
UPDATE platform_idempotencyrecord SET key = 'expired:' || id
WHERE actor_id IS NOT NULL AND EXISTS (
    SELECT 1 FROM platform_idempotencyrecord later
    WHERE later.actor_id = platform_idempotencyrecord.actor_id AND later.key = platform_idempotencyrecord.key
      AND later.method = platform_idempotencyrecord.method AND later.path = platform_idempotencyrecord.path
      AND (later.created_at, later.id) > (platform_idempotencyrecord.created_at, platform_idempotencyrecord.id)
)
"""


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    as_system = schema_editor.connection.vendor == "postgresql"
    if as_system:
        # Row security binds the owner of the table too.
        schema_editor.execute("SELECT set_config('app.is_system', 'on', true)", params=None)
    schema_editor.execute(KEEP_THE_LATEST, params=None)
    if as_system:
        schema_editor.execute("SELECT set_config('app.is_system', 'off', true)", params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0011_retention_purge_guard_names_and_blanks"),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="idempotencyrecord",
            name="platform_idempotency_unique_key",
        ),
        migrations.AddConstraint(
            model_name="idempotencyrecord",
            constraint=models.UniqueConstraint(
                condition=models.Q(("actor_id__isnull", False)),
                fields=("actor_id", "key", "method", "path"),
                name="platform_idempotency_unique_key",
            ),
        ),
    ]
