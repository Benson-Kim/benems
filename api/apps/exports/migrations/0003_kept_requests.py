"""What was asked for and what was decided stay as they were, and no export can be removed: the total a person
has taken out without approval is counted from these rows. Files are kept in their own area."""

from collections.abc import Sequence

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

REQUESTED = (
    "requested_by_id",
    "created_at",
    "dataset",
    "columns",
    "format",
    "purpose",
    "personal_records",
    "row_count",
    "sensitivity",
    "approval_required",
)
# Column: the test for whether it has been decided yet.
DECIDED = {
    "approved_by_id": "OLD.approved_by_id IS NOT NULL",
    "declined_by_id": "OLD.declined_by_id IS NOT NULL",
    "decided_at": "OLD.decided_at IS NOT NULL",
    "decision_note": "OLD.decision_note <> ''",
}
_CHANGED = " OR ".join(
    [
        *(f"NEW.{column} IS DISTINCT FROM OLD.{column}" for column in REQUESTED),
        *(f"({is_set} AND NEW.{column} IS DISTINCT FROM OLD.{column})" for column, is_set in DECIDED.items()),
    ]
)

FORWARD_SQL = [
    f"CREATE OR REPLACE TRIGGER exports_export_unchanged BEFORE UPDATE ON exports_export "
    f"FOR EACH ROW WHEN ({_CHANGED}) EXECUTE FUNCTION app_refuse_change()",
    "CREATE OR REPLACE TRIGGER exports_export_no_delete BEFORE DELETE ON exports_export "
    "FOR EACH ROW EXECUTE FUNCTION app_refuse_change()",
    "CREATE OR REPLACE TRIGGER exports_export_no_truncate BEFORE TRUNCATE ON exports_export "
    "FOR EACH STATEMENT EXECUTE FUNCTION app_refuse_change()",
]
REVERSE_SQL = [
    "DROP TRIGGER IF EXISTS exports_export_no_truncate ON exports_export",
    "DROP TRIGGER IF EXISTS exports_export_no_delete ON exports_export",
    "DROP TRIGGER IF EXISTS exports_export_unchanged ON exports_export",
]


def _run(schema_editor: BaseDatabaseSchemaEditor, statements: Sequence[str]) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    for statement in statements:
        schema_editor.execute(statement, params=None)


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, FORWARD_SQL)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _run(schema_editor, REVERSE_SQL)


class Migration(migrations.Migration):
    dependencies = [("exports", "0002_row_security"), ("platform", "0005_generic_append_only_guard")]

    operations = [
        migrations.AddConstraint(
            model_name="export",
            constraint=models.CheckConstraint(
                condition=models.Q(("output_key", ""), ("output_key__startswith", "exports/"), _connector="OR"),
                name="exports_export_output_area",
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]
