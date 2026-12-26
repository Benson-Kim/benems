"""A member whom records name never moves to another account, or those records would come to mean someone else.

The rule reads every foreign key to a member, so a table added later is covered without a change here.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

# The pending foreign key checks of the copied links would keep the table from being altered in the same transaction.
FILL_SQL = [
    "SELECT set_config('app.is_system', 'on', true)",
    "UPDATE teams_teammember SET last_user_id = user_id WHERE user_id IS NOT NULL",
    "SET CONSTRAINTS ALL IMMEDIATE",
    "SET CONSTRAINTS ALL DEFERRED",
    "SELECT set_config('app.is_system', '', true)",
]
# The member's row is locked by then, and whoever writes a record that names them holds that row until it is saved.
# An erasure takes the link away together with the name.
FORWARD_SQL = [
    """
    CREATE OR REPLACE FUNCTION teams_keep_member_account() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        link record;
        is_named boolean;
    BEGIN
        IF OLD.last_user_id IS NULL
            OR NEW.last_user_id IS NOT DISTINCT FROM OLD.last_user_id
            OR (NEW.last_user_id IS NULL AND NEW.name = '[erased]' AND NEW.archived_at IS NOT NULL)
        THEN
            RETURN NEW;
        END IF;
        PERFORM set_config('app.is_system', 'on', true);
        SELECT EXISTS (
            SELECT 1 FROM teams_taskchange c WHERE OLD.id::text IN (c.from_value, c.to_value)
        ) INTO is_named;
        FOR link IN
            SELECT c.conrelid::regclass AS source, a.attname AS field
            FROM pg_constraint c
            CROSS JOIN LATERAL unnest(c.conkey, c.confkey) AS pair (here, there)
            JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = pair.here
            JOIN pg_attribute k ON k.attrelid = c.confrelid AND k.attnum = pair.there AND k.attname = 'id'
            WHERE c.contype = 'f'
                AND c.confrelid = 'teams_teammember'::regclass
                AND c.conrelid <> 'teams_teammembervolunteerrole'::regclass
        LOOP
            EXIT WHEN is_named;
            EXECUTE format('SELECT EXISTS (SELECT 1 FROM %s WHERE %I = $1)', link.source, link.field)
                INTO is_named USING OLD.id;
        END LOOP;
        PERFORM set_config('app.is_system', caller_system, true);
        PERFORM teams_refuse_if(is_named, 'a member named in records keeps their account');
        RETURN NEW;
    END;
    $$
    """,
    "REVOKE ALL ON FUNCTION teams_keep_member_account() FROM PUBLIC",
    """
    CREATE OR REPLACE TRIGGER teams_keep_member_account BEFORE UPDATE ON teams_teammember
    FOR EACH ROW EXECUTE FUNCTION teams_keep_member_account()
    """,
]
REVERSE_SQL = [
    "DROP TRIGGER IF EXISTS teams_keep_member_account ON teams_teammember",
    "DROP FUNCTION IF EXISTS teams_keep_member_account()",
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def fill(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FILL_SQL)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("teams", "0002_teams_rls_and_worm"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="teammember",
            name="last_user",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="teammember",
            constraint=models.CheckConstraint(
                condition=models.Q(user__isnull=True) | models.Q(last_user__isnull=False, last_user=models.F("user")),
                name="teams_member_account_remembered",
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]
