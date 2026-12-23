"""PostgreSQL-only row-level security for identity tables, using app_actor_id() and app_is_system().

identity_appuser stays readable without an actor: Django's session authentication and allauth's
sign-in and password-reset lookups resolve the account before any actor exists. Every write to it
needs a system transaction or a transaction naming that same account (see BenemsAccountAdapter).
Skipped on other backends.
"""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

RLS_TABLES = (
    "identity_appuser",
    "identity_usersession",
    "identity_invitation",
    "identity_rolegrant",
    "identity_mfarecoveryrequest",
)

POLICIES = [
    # Accounts.
    "CREATE POLICY identity_appuser_read ON identity_appuser FOR SELECT USING (true)",
    "CREATE POLICY identity_appuser_insert ON identity_appuser FOR INSERT WITH CHECK (app_is_system())",
    """
    CREATE POLICY identity_appuser_update ON identity_appuser FOR UPDATE
    USING (app_is_system() OR id = app_actor_id())
    WITH CHECK (app_is_system() OR id = app_actor_id())
    """,
    "CREATE POLICY identity_appuser_delete ON identity_appuser FOR DELETE USING (app_is_system())",
    # Sessions: the account's own sessions only.
    """
    CREATE POLICY identity_usersession_owner ON identity_usersession
    USING (app_is_system() OR user_id = app_actor_id())
    WITH CHECK (app_is_system() OR user_id = app_actor_id())
    """,
    # Invitations: system only (issued and consumed by identity services).
    """
    CREATE POLICY identity_invitation_system ON identity_invitation
    USING (app_is_system()) WITH CHECK (app_is_system())
    """,
    # Role grants: holders can read their own; only system transactions write.
    """
    CREATE POLICY identity_rolegrant_system ON identity_rolegrant
    USING (app_is_system()) WITH CHECK (app_is_system())
    """,
    "CREATE POLICY identity_rolegrant_holder_read ON identity_rolegrant FOR SELECT USING (user_id = app_actor_id())",
    # MFA recovery: system writes; the account and the requester can read.
    """
    CREATE POLICY identity_mfarecoveryrequest_system ON identity_mfarecoveryrequest
    USING (app_is_system()) WITH CHECK (app_is_system())
    """,
    """
    CREATE POLICY identity_mfarecoveryrequest_party_read ON identity_mfarecoveryrequest FOR SELECT
    USING (user_id = app_actor_id() OR requested_by_id = app_actor_id())
    """,
]

POLICY_NAMES = {
    "identity_appuser": (
        "identity_appuser_read",
        "identity_appuser_insert",
        "identity_appuser_update",
        "identity_appuser_delete",
    ),
    "identity_usersession": ("identity_usersession_owner",),
    "identity_invitation": ("identity_invitation_system",),
    "identity_rolegrant": ("identity_rolegrant_system", "identity_rolegrant_holder_read"),
    "identity_mfarecoveryrequest": (
        "identity_mfarecoveryrequest_system",
        "identity_mfarecoveryrequest_party_read",
    ),
}


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in RLS_TABLES:
        schema_editor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY", params=None)
    for statement in POLICIES:
        schema_editor.execute(statement, params=None)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for table, names in POLICY_NAMES.items():
        for name in names:
            schema_editor.execute(f"DROP POLICY IF EXISTS {name} ON {table}", params=None)
        schema_editor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY", params=None)
        schema_editor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY", params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0001_initial"),
        ("platform", "0002_rls_worm_and_cache"),
    ]

    operations = [
        migrations.RunPython(forward, reverse),
    ]
