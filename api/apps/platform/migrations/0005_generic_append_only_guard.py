"""One trigger function for every append-only table; it names the table it refused."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import run_on_server_database

FORWARD_SQL = [
    """
    CREATE OR REPLACE FUNCTION app_refuse_change() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = '42501';
    END;
    $$
    """,
]
REVERSE_SQL = ["DROP FUNCTION IF EXISTS app_refuse_change()"]


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    run_on_server_database(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    run_on_server_database(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [("platform", "0004_idempotency_unique_system_key")]

    operations = [migrations.RunPython(forward, reverse)]
