import uuid
from typing import Any

import django.db.models.functions.comparison
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.utils import timezone

from apps.identity.migrations._scope_data import (
    become_system,
    check_references_now,
    fold_label,
    merge_grants,
    normalize_label,
    unused_name,
)

NIL_UUID = uuid.UUID(int=0)


def _name_registered_scopes(scope_model: Any) -> None:
    taken: dict[uuid.UUID | None, set[tuple[str, str]]] = {}
    for node in scope_model.objects.order_by("created_at", "id"):
        node.name = unused_name(normalize_label(node.name), node.id, node.kind, taken.setdefault(node.parent_id, set()))
        node.name_key = fold_label(node.name)
        node.save(update_fields=["name", "name_key"])


def _label_rows(model: Any) -> list[uuid.UUID]:
    """Fill every row's key and return the ids of event or school rows that name nothing. Those match no
    scope, so they give no access; a placeholder label lets them satisfy the new check."""
    nameless: list[uuid.UUID] = []
    for row in model.objects.order_by("id").iterator(chunk_size=500):
        row.scope_ref = normalize_label(row.scope_ref)[:128].rstrip()
        labelled = row.scope_type != "ORGANIZATION" and row.scope_id is None
        if labelled and not row.scope_ref:
            row.scope_ref = f"Unnamed {row.id.hex[:8]}"
            nameless.append(row.id)
        row.scope_key = fold_label(row.scope_ref) if labelled else ""
        row.save(update_fields=["scope_ref", "scope_key"])
    return nameless


def _link_labels(scope_model: Any, grants: Any, invitations: Any) -> None:
    """Give rows that name a registered event or school by label its id, as registering it does. A label shared
    by two ids belongs to the one registered under that exact name, which is how the server reads it."""
    nodes = {(n.kind, n.name_key): n for n in scope_model.objects.filter(parent__isnull=True)}
    for rows in (grants, invitations):
        for row in rows.filter(scope_id__isnull=True).exclude(scope_type="ORGANIZATION").order_by("id"):
            node = nodes.get((row.scope_type, row.scope_key))
            if node is not None:
                row.scope_id, row.scope_ref, row.scope_key = node.id, node.name, ""
                row.save(update_fields=["scope_id", "scope_ref", "scope_key"])


def fold_existing_labels(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    become_system(schema_editor)
    grant_model = apps.get_model("identity", "RoleGrant")
    invitation_model = apps.get_model("identity", "Invitation")
    now = timezone.now()
    _name_registered_scopes(apps.get_model("identity", "ScopeNode"))
    grant_model.objects.filter(pk__in=_label_rows(grant_model), revoked_at__isnull=True).update(
        revoked_at=now, revocation_reason="Named no event or school."
    )
    invitation_model.objects.filter(
        pk__in=_label_rows(invitation_model), revoked_at__isnull=True, consumed_at__isnull=True
    ).update(revoked_at=now)
    _link_labels(
        apps.get_model("identity", "ScopeNode"),
        grant_model.objects.filter(revoked_at__isnull=True),
        invitation_model.objects.filter(revoked_at__isnull=True, consumed_at__isnull=True),
    )
    groups: dict[tuple[Any, ...], list[Any]] = {}
    for grant in grant_model.objects.filter(revoked_at__isnull=True).order_by("valid_from", "created_at", "id"):
        key = (grant.user_id, grant.role, grant.scope_type, grant.scope_id, grant.scope_key)
        groups.setdefault(key, []).append(grant)
    for grants in groups.values():
        if len(grants) > 1:
            merge_grants(grants, now)
    check_references_now(schema_editor)


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0005_actor_grant_check"),
    ]

    operations = [
        migrations.RemoveConstraint(model_name="rolegrant", name="identity_grant_unique_active"),
        migrations.RemoveConstraint(model_name="scopenode", name="identity_scope_unique_name"),
        migrations.AddField(
            model_name="invitation",
            name="scope_key",
            field=models.CharField(blank=True, default="", editable=False, max_length=512),
        ),
        migrations.AddField(
            model_name="rolegrant",
            name="scope_key",
            field=models.CharField(blank=True, default="", editable=False, max_length=512),
        ),
        migrations.AddField(
            model_name="scopenode",
            name="name_key",
            field=models.CharField(default="", editable=False, max_length=512),
            preserve_default=False,
        ),
        migrations.RunPython(fold_existing_labels, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="invitation",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("scope_type", "ORGANIZATION"),
                    ("scope_id__isnull", False),
                    models.Q(("scope_key", ""), _negated=True),
                    _connector="OR",
                ),
                name="identity_invitation_names_its_scope",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("scope_type", "ORGANIZATION"),
                    ("scope_id__isnull", False),
                    models.Q(("scope_key", ""), _negated=True),
                    _connector="OR",
                ),
                name="identity_grant_names_its_scope",
            ),
        ),
        migrations.AddConstraint(
            model_name="rolegrant",
            constraint=models.UniqueConstraint(
                models.F("user"),
                models.F("role"),
                models.F("scope_type"),
                django.db.models.functions.comparison.Coalesce(
                    "scope_id", models.Value(NIL_UUID, output_field=models.UUIDField())
                ),
                models.F("scope_key"),
                condition=models.Q(("revoked_at__isnull", True)),
                name="identity_grant_unique_active",
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.CheckConstraint(
                condition=models.Q(("name_key", ""), _negated=True), name="identity_scope_name_key_present"
            ),
        ),
        migrations.AddConstraint(
            model_name="scopenode",
            constraint=models.UniqueConstraint(
                models.F("kind"),
                django.db.models.functions.comparison.Coalesce(
                    "parent", models.Value(NIL_UUID, output_field=models.UUIDField())
                ),
                models.F("name_key"),
                name="identity_scope_unique_name",
            ),
        ),
    ]
