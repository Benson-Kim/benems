"""The scope registry: events, schools and retreats that grants point at by id."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from apps.identity.domain.policy import RULES, Action, AuthorizationContext, ScopeRef, evaluate_policy
from apps.identity.domain.roles import RETREAT_SCOPES, ScopeType
from apps.identity.models import AppUser, Invitation, RoleGrant, ScopeNode
from apps.identity.services.authorization import acting_role, authorize, load_actor
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.domain.text import has_hidden_characters, normalize_label
from apps.platform.services.audit import record_audit_event
from apps.platform.services.paging import Page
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


MAX_SCOPE_NAME_LENGTH = 128


def _label(name: str) -> str:
    label = normalize_label(name)
    if not label:
        raise ValidationError("A name is required.")
    if len(label) > MAX_SCOPE_NAME_LENGTH:
        raise ValidationError(f"A name has at most {MAX_SCOPE_NAME_LENGTH} characters.")
    if has_hidden_characters(label):
        raise ValidationError("Text must not contain control or invisible formatting characters.")
    return label


def _parent(parent_id: uuid.UUID | None) -> ScopeNode | None:
    if parent_id is None:
        return None
    with rls_transaction(SYSTEM_CONTEXT):
        parent = ScopeNode.objects.filter(pk=parent_id).first()
    if parent is None:
        raise NotFoundError("Parent scope not found.")
    return parent


def _create(
    kind: ScopeType, label: str, parent: ScopeNode | None, created_by: AppUser | None, now: datetime
) -> tuple[ScopeNode, int]:
    """Register the scope and link labelled access to it. Call inside a system-scoped transaction."""
    try:
        with transaction.atomic():
            node = ScopeNode.register(kind, label, parent=parent, created_by=created_by, now=now)
    except IntegrityError:
        raise ConflictError("A scope of that kind and name is already registered here.") from None
    return node, _link_labelled_access(node, now) if parent is None else 0


def register_scope(
    actor: AppUser,
    kind: ScopeType,
    name: str,
    *,
    parent_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> ScopeNode:
    now = now or timezone.now()
    label = _label(name)
    parent = _parent(parent_id)
    # A top-level scope needs organization-wide authority. A retreat needs authority over its event that
    # extends to child activities, the same authority needed to grant on the retreat afterwards.
    required = ScopeRef(ScopeType.EVENT, parent.pk, parent.name) if parent is not None else None
    decision = authorize(
        actor,
        Action.ACCESS_SCOPE_MANAGE,
        AuthorizationContext(now=now, required_scope=required, delegates_descendants=parent is not None),
    )
    with rls_transaction(SYSTEM_CONTEXT):
        node, linked = _create(kind, label, parent, actor, now)
        record_audit_event(
            action="scope.register",
            resource_type="scope",
            resource_id=str(node.pk),
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={
                "kind": node.kind,
                "parent_id": str(node.parent_id) if node.parent_id else "",
                "linked": linked,
            },
        )
    return node


def register_record_scope(
    kind: ScopeType,
    name: str,
    *,
    parent_id: uuid.UUID | None = None,
    created_by: AppUser | None,
    now: datetime,
) -> ScopeNode:
    """Register the scope of a record another service is creating, such as an event.

    The calling service must already have authorized the change to its own record. Runs in the caller's
    transaction and links labelled access as register_scope does, but writes no audit event: the caller
    records its own, last.
    """
    label = _label(name)
    parent = _parent(parent_id)
    with rls_transaction(SYSTEM_CONTEXT):
        node, _ = _create(kind, label, parent, created_by, now)
    return node


def rename_record_scope(scope_id: uuid.UUID, name: str) -> ScopeNode:
    """Rename a registered scope when its record's title changes, and keep the label on its active grants
    and open invitations in step. Same caller rules as register_record_scope: authorized by the caller, in
    the caller's transaction, no audit event."""
    label = _label(name)
    with rls_transaction(SYSTEM_CONTEXT):
        node = ScopeNode.objects.select_for_update().filter(pk=scope_id).first()
        if node is None:
            raise NotFoundError("Scope not found.")
        if node.name == label:
            return node
        node.name = label
        try:
            with transaction.atomic():
                node.save(update_fields=["name"])
        except IntegrityError:
            raise ConflictError("A scope of that kind and name is already registered here.") from None
        RoleGrant.objects.filter(scope_id=node.pk, revoked_at__isnull=True).update(scope_ref=label)
        Invitation.objects.filter(scope_id=node.pk, consumed_at__isnull=True, revoked_at__isnull=True).update(
            scope_ref=label
        )
    return node


def _names(node: ScopeNode, label: str) -> bool:
    return normalize_label(label).casefold() == node.name.casefold()


def _link_labelled_access(node: ScopeNode, now: datetime) -> int:
    """Point active grants and open invitations that name ``node`` by label at it, so access given before
    the scope was registered keeps covering it. When one holder has several such grants for the same role,
    the oldest is kept and the later copies are closed. Runs inside the registration transaction."""
    linked = 0
    grants = (
        RoleGrant.objects.select_for_update()
        .filter(scope_type=node.kind, scope_id__isnull=True, revoked_at__isnull=True)
        .order_by("created_at", "id")
    )
    for grant in grants.iterator():
        if not _names(node, grant.scope_ref):
            continue
        duplicate = RoleGrant.objects.filter(
            user_id=grant.user_id, role=grant.role, scope_id=node.pk, revoked_at__isnull=True
        ).exists()
        if duplicate:
            grant.revoked_at = now
            grant.revocation_reason = "Merged into the registered scope."
            grant.save(update_fields=["revoked_at", "revocation_reason"])
        else:
            grant.scope_id = node.pk
            grant.scope_ref = node.name
            grant.save(update_fields=["scope_id", "scope_ref"])
        linked += 1
    invitations = (
        Invitation.objects.select_for_update()
        .filter(
            scope_type=node.kind,
            scope_id__isnull=True,
            consumed_at__isnull=True,
            revoked_at__isnull=True,
            expires_at__gt=now,
        )
        .order_by("created_at", "id")
    )
    for invitation in invitations.iterator():
        if _names(node, invitation.scope_ref):
            invitation.scope_id = node.pk
            invitation.scope_ref = node.name
            invitation.save(update_fields=["scope_id", "scope_ref"])
            linked += 1
    return linked


def _visible_scopes(actor: AppUser, now: datetime) -> Q | None:
    """Which registered scopes ``actor`` may list: all of them with organization-wide access, otherwise
    the scopes their access-management grants name and, where a grant extends to child activities, that
    event's retreats. None when they may list everything."""
    facts = load_actor(actor)
    if evaluate_policy(facts, Action.ACCESS_VIEW, AuthorizationContext(now=now)).allowed:
        return None
    roles = RULES[Action.ACCESS_VIEW].roles | RULES[Action.ACCESS_SCOPE_MANAGE].roles
    held = [g for g in facts.grants if g.is_live(now) and g.role in roles and g.scope.scope_id is not None]
    if not held:
        rule = RULES[Action.ACCESS_VIEW]
        raise PermissionDeniedError(rule.refusal, details={"policy_id": f"{rule.policy_id}:out-of-scope"})
    named = {g.scope.scope_id for g in held}
    extended = {g.scope.scope_id for g in held if g.include_descendants}
    return Q(pk__in=named) | Q(parent_id__in=extended)


def list_scopes(
    actor: AppUser,
    page: Page,
    *,
    kind: ScopeType | None = None,
    parent_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> list[ScopeNode]:
    visible = _visible_scopes(actor, now or timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        nodes = ScopeNode.objects.select_related("parent").order_by("kind", Lower("name"), "id")
        if visible is not None:
            nodes = nodes.filter(visible)
        if kind is not None:
            nodes = nodes.filter(kind=kind.value)
        if parent_id is not None:
            nodes = nodes.filter(parent_id=parent_id)
        return list(page.apply(nodes))
