"""Extend the document read policy to include the graduate scope type."""

from __future__ import annotations

from collections.abc import Sequence
from importlib import import_module

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.platform.db.row_policies import role_array

_base = import_module("apps.documents.migrations.0002_row_security")

PURPOSE_READERS: dict[str, tuple[str, ...]] = _base.PURPOSE_READERS
SCOPED_KINDS = ("EVENT", "SCHOOL", "RETREAT_DAY", "RETREAT_SESSION", "GRADUATE")


def _readable(purpose: str, readers: Sequence[str]) -> str:
    roles = role_array(readers)
    scopes = " OR ".join(
        f"(scope_type = '{kind}' AND scope_id = ANY ((SELECT app_granted_scope_ids('{kind}', {roles}))::uuid[]))"
        for kind in SCOPED_KINDS
    )
    return f"(purpose = '{purpose}' AND ((SELECT app_has_org_grant({roles})) OR {scopes}))"


READERS = " OR ".join(_readable(purpose, readers) for purpose, readers in PURPOSE_READERS.items())


def _apply(schema_editor: BaseDatabaseSchemaEditor, condition: str) -> None:
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("DROP POLICY IF EXISTS documents_document_reader ON documents_document", params=None)
    schema_editor.execute(
        f"CREATE POLICY documents_document_reader ON documents_document FOR SELECT USING ({condition})",
        params=None,
    )


def forward(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _apply(schema_editor, READERS)


def reverse(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    _apply(schema_editor, _base.READERS)


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0004_alter_document_scope_type"),
        ("identity", "0009_graduate_scope_type"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
