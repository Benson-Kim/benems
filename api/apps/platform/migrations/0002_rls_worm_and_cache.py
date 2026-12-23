"""Shared cache table, RLS helper functions, WORM audit trigger and platform RLS policies.

Every statement is skipped on engines without row-level security, so the in-memory unit test database
migrates cleanly. The RLS settings
are transaction-local (see apps.platform.services.rls), read through NULLIF(..., '') so an unset
value is NULL rather than an invalid uuid cast.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

FORWARD_SQL = [
    # The table layout the database cache backend expects.
    """
    CREATE TABLE IF NOT EXISTS platform_cache (
        cache_key varchar(255) NOT NULL PRIMARY KEY,
        value text NOT NULL,
        expires timestamp with time zone NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS platform_cache_expires ON platform_cache (expires)",
    """
    CREATE OR REPLACE FUNCTION app_actor_id() RETURNS uuid
    LANGUAGE sql STABLE AS $$
        SELECT NULLIF(current_setting('app.actor_id', true), '')::uuid
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION app_is_system() RETURNS boolean
    LANGUAGE sql STABLE AS $$
        SELECT COALESCE(current_setting('app.is_system', true), '') = 'on'
    $$
    """,
    """
    CREATE OR REPLACE FUNCTION platform_auditevent_worm_guard() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'platform_auditevent is append-only' USING ERRCODE = '42501';
    END;
    $$
    """,
    "DROP TRIGGER IF EXISTS platform_auditevent_worm ON platform_auditevent",
    """
    CREATE TRIGGER platform_auditevent_worm
    BEFORE UPDATE OR DELETE ON platform_auditevent
    FOR EACH ROW EXECUTE FUNCTION platform_auditevent_worm_guard()
    """,
    # Audit events: written and read only by the platform service in a system-scoped transaction.
    "ALTER TABLE platform_auditevent ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE platform_auditevent FORCE ROW LEVEL SECURITY",
    "CREATE POLICY platform_auditevent_insert ON platform_auditevent FOR INSERT WITH CHECK (app_is_system())",
    "CREATE POLICY platform_auditevent_select ON platform_auditevent FOR SELECT USING (app_is_system())",
    # Idempotency records: each actor sees only its own.
    "ALTER TABLE platform_idempotencyrecord ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE platform_idempotencyrecord FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY platform_idempotencyrecord_actor ON platform_idempotencyrecord
    USING (app_is_system() OR actor_id = app_actor_id())
    WITH CHECK (app_is_system() OR actor_id = app_actor_id())
    """,
    # Outbox, rate limits and restore tombstones: system only.
    "ALTER TABLE platform_outboxmessage ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE platform_outboxmessage FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY platform_outboxmessage_system ON platform_outboxmessage
    USING (app_is_system()) WITH CHECK (app_is_system())
    """,
    "ALTER TABLE platform_ratelimitbucket ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE platform_ratelimitbucket FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY platform_ratelimitbucket_system ON platform_ratelimitbucket
    USING (app_is_system()) WITH CHECK (app_is_system())
    """,
    "ALTER TABLE platform_restoretombstone ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE platform_restoretombstone FORCE ROW LEVEL SECURITY",
    """
    CREATE POLICY platform_restoretombstone_system ON platform_restoretombstone
    USING (app_is_system()) WITH CHECK (app_is_system())
    """,
]

REVERSE_SQL = [
    "DROP POLICY IF EXISTS platform_restoretombstone_system ON platform_restoretombstone",
    "ALTER TABLE platform_restoretombstone NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE platform_restoretombstone DISABLE ROW LEVEL SECURITY",
    "DROP POLICY IF EXISTS platform_ratelimitbucket_system ON platform_ratelimitbucket",
    "ALTER TABLE platform_ratelimitbucket NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE platform_ratelimitbucket DISABLE ROW LEVEL SECURITY",
    "DROP POLICY IF EXISTS platform_outboxmessage_system ON platform_outboxmessage",
    "ALTER TABLE platform_outboxmessage NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE platform_outboxmessage DISABLE ROW LEVEL SECURITY",
    "DROP POLICY IF EXISTS platform_idempotencyrecord_actor ON platform_idempotencyrecord",
    "ALTER TABLE platform_idempotencyrecord NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE platform_idempotencyrecord DISABLE ROW LEVEL SECURITY",
    "DROP POLICY IF EXISTS platform_auditevent_select ON platform_auditevent",
    "DROP POLICY IF EXISTS platform_auditevent_insert ON platform_auditevent",
    "ALTER TABLE platform_auditevent NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE platform_auditevent DISABLE ROW LEVEL SECURITY",
    "DROP TRIGGER IF EXISTS platform_auditevent_worm ON platform_auditevent",
    "DROP FUNCTION IF EXISTS platform_auditevent_worm_guard()",
    "DROP FUNCTION IF EXISTS app_is_system()",
    "DROP FUNCTION IF EXISTS app_actor_id()",
    "DROP TABLE IF EXISTS platform_cache",
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("platform", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forward, reverse),
    ]
