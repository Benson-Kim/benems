"""The accounts a new ledger starts with. Reversing leaves them, because entries may already use them."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.finance.db.chart import seed


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    seed(apps.get_model("finance", "ChartOfAccount").objects.using(schema_editor.connection.alias))


class Migration(migrations.Migration):
    dependencies = [("finance", "0003_ledger")]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
