"""Row-level security for everything that decides who may sign in.

An account row is readable only by the system and by that account, and only the system may change the columns
that decide what the account may do. The library tables for authenticators, browser sessions, email addresses,
permissions and the site are written by the system alone.

A later migration that reads or writes these tables must first set app.is_system, as _scope_data.become_system
does: the owner of the tables is held to the policies too. Skipped on engines without row-level security.
"""

from django.conf import settings
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.identity.migrations._scope_data import become_system

# Table: who may read a row besides the system.
OWN_ROWS = "user_id = app_actor_id()"
OWN_ACCOUNT = "appuser_id = app_actor_id()"
SYSTEM_WRITTEN_TABLES = {
    "mfa_authenticator": OWN_ROWS,
    "account_emailaddress": OWN_ROWS,
    "account_emailconfirmation": None,
    "django_session": None,
    "identity_appuser_groups": OWN_ACCOUNT,
    "identity_appuser_user_permissions": OWN_ACCOUNT,
    "django_site": "true",
}
SYSTEM_ONLY_COLUMNS = (
    "email",
    "member_id",
    "is_active",
    "is_staff",
    "is_superuser",
    "deactivated_at",
    "authorization_revision",
    "must_enroll_mfa",
    "mfa_enrolled_at",
    "requires_passkey",
    "recovery_pending",
)
_OLD = ", ".join(f"OLD.{column}" for column in SYSTEM_ONLY_COLUMNS)
_NEW = ", ".join(f"NEW.{column}" for column in SYSTEM_ONLY_COLUMNS)

ACCOUNT_FORWARD = [
    "DROP POLICY IF EXISTS identity_appuser_read ON identity_appuser",
    """
    CREATE POLICY identity_appuser_read ON identity_appuser FOR SELECT
    USING (app_is_system() OR id = app_actor_id())
    """,
    """
    CREATE OR REPLACE FUNCTION identity_appuser_guard() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF NOT app_is_system() THEN
            RAISE EXCEPTION 'only the system may change what an account may do' USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    f"""
    CREATE TRIGGER identity_appuser_guard BEFORE UPDATE ON identity_appuser
    FOR EACH ROW WHEN (ROW({_OLD}) IS DISTINCT FROM ROW({_NEW}))
    EXECUTE FUNCTION identity_appuser_guard()
    """,
]
ACCOUNT_REVERSE = [
    "DROP TRIGGER IF EXISTS identity_appuser_guard ON identity_appuser",
    "DROP FUNCTION IF EXISTS identity_appuser_guard()",
    "DROP POLICY IF EXISTS identity_appuser_read ON identity_appuser",
    "CREATE POLICY identity_appuser_read ON identity_appuser FOR SELECT USING (true)",
]


def _create_site(apps: StateApps) -> None:
    """The framework adds the default site after the first migrate, as the table owner, which the policy
    below would refuse; it skips that step when a site exists."""
    site = apps.get_model("sites", "Site")
    if not site.objects.exists():
        site.objects.create(pk=settings.SITE_ID, domain="example.com", name="example.com")


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    become_system(schema_editor)
    _create_site(apps)
    for table, readers in SYSTEM_WRITTEN_TABLES.items():
        schema_editor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(
            f"CREATE POLICY {table}_system ON {table} USING (app_is_system()) WITH CHECK (app_is_system())",
            params=None,
        )
        if readers is not None:
            schema_editor.execute(f"CREATE POLICY {table}_read ON {table} FOR SELECT USING ({readers})", params=None)
    for statement in ACCOUNT_FORWARD:
        schema_editor.execute(statement, params=None)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in ACCOUNT_REVERSE:
        schema_editor.execute(statement, params=None)
    for table in SYSTEM_WRITTEN_TABLES:
        schema_editor.execute(f"DROP POLICY IF EXISTS {table}_read ON {table}", params=None)
        schema_editor.execute(f"DROP POLICY IF EXISTS {table}_system ON {table}", params=None)
        schema_editor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY", params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0006_folded_scope_labels"),
        ("platform", "0006_restore_controls_and_system_tables"),
        ("mfa", "0003_authenticator_type_uniq"),
        ("account", "0009_emailaddress_unique_primary_email"),
        ("sessions", "0001_initial"),
        ("sites", "0002_alter_domain_unique"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
