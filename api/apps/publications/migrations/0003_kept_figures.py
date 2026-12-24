"""Published and discarded figures, and the record of who was counted in any of them, can be neither changed
nor removed. Later figures are compared with them, so a lost or altered row would let a small group show."""

from collections.abc import Sequence

import django.db.models.deletion
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.append_only import append_only_sql

_COHORT_FORWARD, _COHORT_REVERSE = append_only_sql("publications_snapshotcohort")

FORWARD_SQL = [
    *_COHORT_FORWARD,
    """
    CREATE OR REPLACE TRIGGER publications_publicationsnapshot_finished
    BEFORE UPDATE ON publications_publicationsnapshot
    FOR EACH ROW WHEN (OLD.status IN ('published', 'discarded')) EXECUTE FUNCTION app_refuse_change()
    """,
    # Compared as whole rows, so a column added later is protected without another migration.
    """
    CREATE OR REPLACE TRIGGER publications_membershipkey_unchanged BEFORE UPDATE ON publications_membershipkey
    FOR EACH ROW WHEN (to_jsonb(OLD) - 'sealed_key' IS DISTINCT FROM to_jsonb(NEW) - 'sealed_key')
    EXECUTE FUNCTION app_refuse_change()
    """,
]
REVERSE_SQL = [
    "DROP TRIGGER IF EXISTS publications_membershipkey_unchanged ON publications_membershipkey",
    "DROP TRIGGER IF EXISTS publications_publicationsnapshot_finished ON publications_publicationsnapshot",
    *_COHORT_REVERSE,
    "DROP TRIGGER IF EXISTS publications_publicationsnapshot_no_truncate ON publications_publicationsnapshot",
    "DROP TRIGGER IF EXISTS publications_publicationsnapshot_no_delete ON publications_publicationsnapshot",
    "DROP TRIGGER IF EXISTS publications_membershipkey_no_truncate ON publications_membershipkey",
    "DROP TRIGGER IF EXISTS publications_membershipkey_no_delete ON publications_membershipkey",
]
for _table in ("publications_publicationsnapshot", "publications_membershipkey"):
    FORWARD_SQL += [
        f"CREATE OR REPLACE TRIGGER {_table}_no_delete BEFORE DELETE ON {_table} "
        "FOR EACH ROW EXECUTE FUNCTION app_refuse_change()",
        f"CREATE OR REPLACE TRIGGER {_table}_no_truncate BEFORE TRUNCATE ON {_table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION app_refuse_change()",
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
    dependencies = [("publications", "0002_row_security"), ("platform", "0005_generic_append_only_guard")]

    operations = [
        migrations.AlterField(
            model_name="snapshotcohort",
            name="snapshot",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.PROTECT,
                primary_key=True,
                related_name="cohort",
                serialize=False,
                to="publications.publicationsnapshot",
            ),
        ),
        migrations.RunPython(forward, reverse),
    ]
