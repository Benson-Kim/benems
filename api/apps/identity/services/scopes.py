"""The scope registry: events, schools and retreats that grants point at by id."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models.functions import Lower
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, ScopeRef
from apps.identity.domain.roles import RETREAT_SCOPES, ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.identity.services.authorization import acting_role, authorize
from apps.identity.services.paging import Page
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.domain.text import has_hidden_characters, normalize_label
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


@dataclass(frozen=True, slots=True)
class ResolvedScope:
    """A grant's target as the server knows it: the label comes from the registry when an id is given,
    and a retreat's event comes only from the registry."""

    target: ScopeRef
    ancestors: tuple[ScopeRef, ...]
    scope_ref: str


@dataclass(frozen=True, slots=True)
class ParentEvent:
    event_id: uuid.UUID
    name: str


def resolve_scope(scope_type: ScopeType, scope_id: uuid.UUID | None, scope_ref: str) -> ResolvedScope:
    label = scope_ref.strip()
    if scope_type == ScopeType.ORGANIZATION:
        if scope_id is not None:
            raise ValidationError("An organization-wide grant has no scope_id.")
        return ResolvedScope(ScopeRef(ScopeType.ORGANIZATION), (), label)
    if scope_id is None:
        if scope_type in RETREAT_SCOPES:
            raise ValidationError("A retreat day or session must be a registered scope; send its scope_id.")
        # A label that names a registered scope means that scope, so one event never has two identities.
        with rls_transaction(SYSTEM_CONTEXT):
            node = (
                ScopeNode.objects.select_related("parent")
                .filter(kind=scope_type.value, parent__isnull=True, name__iexact=normalize_label(label))
                .first()
            )
        if node is None:
            return ResolvedScope(ScopeRef(scope_type, None, label), (), label)
    else:
        with rls_transaction(SYSTEM_CONTEXT):
            node = ScopeNode.objects.select_related("parent").filter(pk=scope_id, kind=scope_type.value).first()
        if node is None:
            raise ValidationError("scope_id is not a registered scope of that kind.")
    ancestors = (ScopeRef(ScopeType.EVENT, node.parent_id, node.parent.name),) if node.parent else ()
    return ResolvedScope(ScopeRef(scope_type, node.pk, node.name), ancestors, node.name)


def parent_events(scope_ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, ParentEvent]:
    """The registered event of each retreat scope among ``scope_ids``, in one query."""
    wanted = {scope_id for scope_id in scope_ids if scope_id is not None}
    if not wanted:
        return {}
    with rls_transaction(SYSTEM_CONTEXT):
        rows = ScopeNode.objects.filter(pk__in=wanted, parent__isnull=False).values_list(
            "pk", "parent_id", "parent__name"
        )
        return {pk: ParentEvent(parent_id, parent_name) for pk, parent_id, parent_name in rows}


def register_scope(
    actor: AppUser,
    kind: ScopeType,
    name: str,
    *,
    parent_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> ScopeNode:
    now = now or timezone.now()
    label = normalize_label(name)
    if not label:
        raise ValidationError("A name is required.")
    if has_hidden_characters(label):
        raise ValidationError("Text must not contain control or invisible formatting characters.")
    parent: ScopeNode | None = None
    if parent_id is not None:
        with rls_transaction(SYSTEM_CONTEXT):
            parent = ScopeNode.objects.filter(pk=parent_id).first()
        if parent is None:
            raise NotFoundError("Parent scope not found.")
    # A top-level scope needs organization-wide authority. A retreat needs authority over its event that
    # extends to child activities, the same authority needed to grant on the retreat afterwards.
    required = ScopeRef(ScopeType.EVENT, parent.pk, parent.name) if parent is not None else None
    decision = authorize(
        actor,
        Action.ACCESS_SCOPE_MANAGE,
        AuthorizationContext(now=now, required_scope=required, delegates_descendants=parent is not None),
    )
    with rls_transaction(SYSTEM_CONTEXT):
        try:
            with transaction.atomic():
                node = ScopeNode.register(kind, label, parent=parent, created_by=actor, now=now)
        except IntegrityError:
            raise ConflictError("A scope of that kind and name is already registered here.") from None
        record_audit_event(
            action="scope.register",
            resource_type="scope",
            resource_id=str(node.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"kind": node.kind, "parent_id": str(node.parent_id) if node.parent_id else ""},
        )
    return node


def list_scopes(
    actor: AppUser,
    page: Page,
    *,
    kind: ScopeType | None = None,
    parent_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> list[ScopeNode]:
    authorize(actor, Action.ACCESS_VIEW, AuthorizationContext(now=now or timezone.now()))
    with rls_transaction(SYSTEM_CONTEXT):
        nodes = ScopeNode.objects.select_related("parent").order_by("kind", Lower("name"), "id")
        if kind is not None:
            nodes = nodes.filter(kind=kind.value)
        if parent_id is not None:
            nodes = nodes.filter(parent_id=parent_id)
        return list(page.apply(nodes))
