"""Row-level security for schools."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import (
    IS_ACTOR,
    REFUSE_COLUMN_CHANGE,
    Policy,
    covers_scope,
    fixed_columns,
    secure_table,
)

MANAGE = ("System Admin", "Leadership coordinator", "Records steward")
VIEW = (
    *MANAGE,
    "Scholarship coordinator",
    "Scholarship reviewer",
    "Scholarship approver",
    "Mentor or survey coordinator",
    "Safeguarding focal point",
    "School liaison",
    "School representative",
)

_can_manage = f"{IS_ACTOR} IS NOT NULL AND {covers_scope('SCHOOL', 'id', MANAGE)}"
STEPS = [
    REFUSE_COLUMN_CHANGE,
    secure_table(
        "schools_school",
        [
            Policy("staff_read", "SELECT", f"{IS_ACTOR} IS NOT NULL AND {covers_scope('SCHOOL', 'id', VIEW)}"),
            Policy("staff_insert", "INSERT", check=_can_manage),
            Policy("staff_update", "UPDATE", _can_manage, _can_manage),
        ],
    ),
    fixed_columns("schools_school", ["id", "scope_id", "code"]),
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
    dependencies = [("schools", "0001_initial"), ("identity", "0005_actor_grant_check")]

    operations = [migrations.RunPython(forward, reverse)]
