"""Row-level security for conversations, and append-only messages."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.beneficiaries.db.row_access import owner_of, staff_over
from apps.platform.db.append_only import append_only_sql
from apps.platform.db.row_policies import IS_ACTOR, Policy, fixed_columns, secure_table, through

STAFF = (
    "System Admin",
    "Leadership coordinator",
    "Records steward",
    "Scholarship coordinator",
    "Mentor or survey coordinator",
)
PORTAL = (
    "Graduate",
    "Selected graduate facilitator",
    "System Admin",
    "Leadership coordinator",
    "Scholarship coordinator",
)

_staff = staff_over("beneficiary_id", STAFF)
_owns = owner_of("beneficiary_id", PORTAL)


_staff_thread = through("messaging_messagethread", "thread_id", staff_over("parent.beneficiary_id", STAFF))
_own_thread = through("messaging_messagethread", "thread_id", owner_of("parent.beneficiary_id", PORTAL))
_own_state = f"user_id = {IS_ACTOR} AND {_own_thread}"

STEPS = [
    secure_table(
        "messaging_messagethread",
        [
            Policy("staff_read", "SELECT", _staff),
            Policy("staff_insert", "INSERT", check=f"created_by_id = {IS_ACTOR} AND {_staff}"),
            Policy("staff_update", "UPDATE", _staff, _staff),
            Policy("owner_read", "SELECT", _owns),
            Policy("owner_insert", "INSERT", check=f"created_by_id = {IS_ACTOR} AND {_owns}"),
            Policy("owner_update", "UPDATE", _owns, _owns),
        ],
    ),
    secure_table(
        "messaging_threadmessage",
        [
            Policy("staff_read", "SELECT", _staff_thread),
            Policy("staff_insert", "INSERT", check=f"from_staff AND author_id = {IS_ACTOR} AND {_staff_thread}"),
            Policy("owner_read", "SELECT", _own_thread),
            Policy("owner_insert", "INSERT", check=f"NOT from_staff AND author_id = {IS_ACTOR} AND {_own_thread}"),
        ],
    ),
    secure_table("messaging_threadinboxstate", [Policy("owner", "ALL", _own_state, _own_state)]),
    append_only_sql("messaging_threadmessage"),
    fixed_columns("messaging_messagethread", ["beneficiary_id", "subject", "created_by_id", "created_at"]),
    fixed_columns("messaging_threadinboxstate", ["thread_id", "user_id"]),
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: list[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for statements, _ in STEPS:
        _run(schema_editor, statements)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for _, statements in reversed(STEPS):
        _run(schema_editor, statements)


class Migration(migrations.Migration):
    dependencies = [
        ("messaging", "0001_initial"),
        ("beneficiaries", "0003_row_access_and_guards"),
        ("identity", "0005_actor_grant_check"),
        ("platform", "0005_generic_append_only_guard"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
