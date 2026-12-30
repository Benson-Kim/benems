"""Changing the check constraints of tables that are in use."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.operations.base import Operation

# Each by the name of its model.
Checks = Mapping[str, models.CheckConstraint]


def _swap(app_label: str, before: Checks, after: Checks) -> Callable[[Any, BaseDatabaseSchemaEditor], None]:
    def swap(apps: Any, schema_editor: BaseDatabaseSchemaEditor) -> None:
        for model_name, check in before.items():
            schema_editor.remove_constraint(apps.get_model(app_label, model_name), check)
        for model_name, check in after.items():
            schema_editor.add_constraint(apps.get_model(app_label, model_name), check)

    return swap


def replace_checks(app_label: str, before: Checks, after: Checks) -> list[Operation]:
    """Put these after changes that send nothing to the database, and before any that does.

    After every change a migration works out all related tables again, which takes seconds on a small machine. Here that
    comes before the first statement, so the tables are locked for the statements only, and the limit on idle
    transactions is never near."""
    return [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                *(migrations.RemoveConstraint(model_name, check.name) for model_name, check in before.items()),
                *(migrations.AddConstraint(model_name, check) for model_name, check in after.items()),
            ]
        ),
        migrations.RunPython(_swap(app_label, before, after), _swap(app_label, after, before)),
    ]
