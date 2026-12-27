"""Access as a graduate opens their scholarship applications only to the account linked to their record."""

from importlib import import_module

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

_previous = import_module("apps.scholarships.migrations.0002_scholarships_rls_and_worm")

APPLICATION: str = _previous.APPLICATION
BY_ACCESS = {name: condition for table, name, _, condition in _previous.POLICIES if table == APPLICATION}
IS_THEIRS = "beneficiary_id = ANY ((SELECT app_own_beneficiary_ids())::uuid[])"
OWNS = """
    CREATE OR REPLACE FUNCTION app_owns_scholarship_application(target_app_id uuid) RETURNS boolean
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
    DECLARE
        own_graduates uuid[] := app_granted_scope_ids('GRADUATE', ARRAY['Graduate']);
        caller_system text := COALESCE(current_setting('app.is_system', true), '');
        owned boolean;
    BEGIN
        PERFORM set_config('app.is_system', 'on', true);
        SELECT EXISTS (
            SELECT 1 FROM scholarships_scholarshipapplication a
            WHERE a.id = target_app_id AND a.archived_at IS NULL AND a.beneficiary_id = ANY (own_graduates) @LINKED@
        ) INTO owned;
        PERFORM set_config('app.is_system', caller_system, true);
        RETURN owned;
    END;
    $$
    """


def _policies(extra: str) -> list[str]:
    return [
        f"ALTER POLICY {APPLICATION}_graduate_read ON {APPLICATION} USING ({BY_ACCESS['graduate_read']}{extra})",
        f"ALTER POLICY {APPLICATION}_graduate_insert ON {APPLICATION} "
        f"WITH CHECK ({BY_ACCESS['graduate_insert']}{extra})",
    ]


FORWARD_SQL = [
    *_policies(f" AND {IS_THEIRS}"),
    OWNS.replace("@LINKED@", "AND a.beneficiary_id = ANY (app_own_beneficiary_ids())"),
]
REVERSE_SQL = [*_policies(""), OWNS.replace("@LINKED@", "")]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor == "postgresql":
        for statement in statements:
            schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [
        ("scholarships", "0002_scholarships_rls_and_worm"),
        ("beneficiaries", "0006_adult_transition_rules"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
