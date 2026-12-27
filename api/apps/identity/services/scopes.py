"""The scope registry: events, schools and retreats that grants point at by id."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.identity.domain.policy import RULES, Action, AuthorizationContext, ScopeRef, evaluate_policy
from apps.identity.domain.roles import REGISTERED_ONLY_SCOPES, SCOPE_LABELS, ScopeType
from apps.identity.models import AppUser, Invitation, LinkedAccess, RoleGrant, ScopeNode
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.locking import lock_accounts, lock_scope_name
from apps.identity.services.place_rules import names_no_hidden_place
from apps.identity.services.restore import record_tombstone
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.domain.text import fold_label, has_hidden_characters, normalize_label
from apps.platform.models import RestoreTombstone
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.paging import OffsetPage, Page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


@dataclass(frozen=True, slots=True)
class ResolvedScope:
    """A grant's target as the server knows it: the label comes from the registry when an id is given,
    and a retreat's event comes only from the registry."""

    target: ScopeRef
    ancestors: tuple[ScopeRef, ...]
    scope_ref: str


# Finds the record a code names. Access to a scope of one person's own takes that record's id and code, never
# their name, which the registry, grants and invitations would keep after the person is erased.
RecordFinder = Callable[[str], tuple[uuid.UUID, str] | None]
_record_finders: dict[ScopeType, RecordFinder] = {}


def register_record_finder(kind: ScopeType, find: RecordFinder) -> None:
    _record_finders[kind] = find


@dataclass(frozen=True, slots=True)
class ParentEvent:
    event_id: uuid.UUID
    name: str


def hold_scope(scope_id: uuid.UUID | None) -> None:
    """Keep a scope's name as it is until the transaction ends, so a grant or invitation written meanwhile
    cannot be left with a name the scope no longer has."""
    if scope_id is not None:
        with rls_transaction(SYSTEM_CONTEXT):
            assert_lock_rank(LockRank.SCOPE_NODE, "scope")
            ScopeNode.objects.select_for_update(no_key=True).filter(pk=scope_id).first()


def resolve_scope(
    scope_type: ScopeType, scope_id: uuid.UUID | None, scope_ref: str, *, hold: bool = False, stored: bool = False
) -> ResolvedScope:
    """``hold`` is for a caller about to store the name, see hold_scope. ``stored`` is for a row already in the
    database: an old label that today's rules refuse must not stop its access from being withdrawn."""
    checked = normalize_label if stored else _checked_label
    if hold and scope_id is not None:
        hold_scope(scope_id)
    if scope_type == ScopeType.ORGANIZATION:
        if scope_id is not None:
            raise ValidationError("An organization-wide grant has no scope_id.")
        return ResolvedScope(ScopeRef(ScopeType.ORGANIZATION), (), checked(scope_ref))
    if scope_id is None:
        if scope_type in REGISTERED_ONLY_SCOPES:
            raise ValidationError(f"{SCOPE_LABELS[scope_type]} access needs a registered scope; send its scope_id.")
        label = checked(scope_ref)
        if not label:
            raise ValidationError("Name the event or school in scope_ref, or send its scope_id.")
        # A label that names a registered scope means that scope, so one event never has two identities.
        with rls_transaction(SYSTEM_CONTEXT):
            node = (
                ScopeNode.objects.select_related("parent")
                .filter(kind=scope_type.value, parent__isnull=True, name_key=fold_label(label))
                .first()
            )
        if node is None:
            return ResolvedScope(ScopeRef(scope_type, None, label), (), label)
        if hold:
            hold_scope(node.pk)
            node.refresh_from_db(fields=["name"])
    else:
        with rls_transaction(SYSTEM_CONTEXT):
            node = ScopeNode.objects.select_related("parent").filter(pk=scope_id, kind=scope_type.value).first()
        if node is None:
            raise ValidationError("scope_id is not a registered scope of that kind.")
    ancestors = (ScopeRef(ScopeType(node.parent.kind), node.parent_id, node.parent.name),) if node.parent else ()
    return ResolvedScope(ScopeRef(scope_type, node.pk, node.name), ancestors, node.name)


def parent_events(scope_ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, ParentEvent]:
    """The registered event of each retreat scope among ``scope_ids``, in one query."""
    wanted = {scope_id for scope_id in scope_ids if scope_id is not None}
    if not wanted:
        return {}
    with rls_transaction(SYSTEM_CONTEXT):
        rows = ScopeNode.objects.filter(pk__in=wanted, parent_kind=ScopeType.EVENT.value).values_list(
            "pk", "parent_id", "parent__name"
        )
        return {pk: ParentEvent(parent_id, parent_name) for pk, parent_id, parent_name in rows}


MAX_SCOPE_NAME_LENGTH = 128


def _checked_label(name: str) -> str:
    label = normalize_label(name)
    if len(label) > MAX_SCOPE_NAME_LENGTH:
        raise ValidationError(f"A name has at most {MAX_SCOPE_NAME_LENGTH} characters.")
    if has_hidden_characters(label):
        raise ValidationError("Text must not contain control or invisible formatting characters.")
    return label


def _label(name: str) -> str:
    label = _checked_label(name)
    if not label:
        raise ValidationError("A name is required.")
    return label


def _record_of(kind: ScopeType, label: str) -> tuple[uuid.UUID | None, str]:
    """The id and label the scope takes from the record it stands for, or no id when it stands on its own."""
    if kind != ScopeType.GRADUATE:
        return None, label
    found = _record_finders[kind](label)
    if found is None:
        raise ValidationError("Enter the code of a registered beneficiary.")
    return found


def _parent(parent_id: uuid.UUID | None) -> ScopeNode | None:
    if parent_id is None:
        return None
    with rls_transaction(SYSTEM_CONTEXT):
        parent = ScopeNode.objects.filter(pk=parent_id).first()
    if parent is None:
        raise NotFoundError("Parent scope not found.")
    return parent


def _create(
    kind: ScopeType,
    label: str,
    parent: ScopeNode | None,
    created_by: AppUser | None,
    now: datetime,
    holders: Mapping[uuid.UUID, AppUser],
    record_id: uuid.UUID | None,
) -> tuple[ScopeNode, LinkedAccess]:
    """Register the scope and link labelled access to it. Call inside a system-scoped transaction."""
    try:
        with transaction.atomic():
            node = ScopeNode.register(kind, label, parent=parent, created_by=created_by, now=now, record_id=record_id)
    except IntegrityError:
        raise ConflictError("A scope of that kind and name is already registered here.") from None
    return node, _link_labelled_access(node, holders, now) if parent is None else LinkedAccess()


@in_own_compartment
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
    # A top-level scope needs organization-wide authority. A retreat or working group needs authority over what it
    # belongs to that extends to its parts, the same authority needed to grant on the new scope afterwards.
    required = ScopeRef(ScopeType(parent.kind), parent.pk, parent.name) if parent is not None else None
    context = AuthorizationContext(now=now, required_scope=required, delegates_descendants=parent is not None)
    # Asked before the record is looked up too, so that nobody else learns which codes exist.
    authorize(actor, Action.ACCESS_SCOPE_MANAGE, context)
    record_id, label = _record_of(kind, label)
    with rls_transaction(SYSTEM_CONTEXT):
        lock_scope_name(kind.value, label)
        holders = lock_accounts(actor.pk, *_labelled_holders(kind.value, label))
        decision = authorize(actor, Action.ACCESS_SCOPE_MANAGE, context)
        node, linked = _create(kind, label, parent, actor, now, holders, record_id)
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
                **linked.as_metadata(),
            },
        )
    return node


def register_record_scope(
    kind: ScopeType,
    name: str,
    *,
    parent_id: uuid.UUID | None = None,
    created_by: AppUser | None,
    actor: AppUser | None = None,
    now: datetime,
) -> ScopeNode:
    """Register the scope of a record another service is creating, such as an event.

    The calling service must already have authorized the change to its own record. Runs in the caller's
    transaction and links labelled access as register_scope does. It writes no audit event: the caller
    records its own, last, with ``node.linked_access.as_metadata()`` in the metadata.

    It locks the accounts holding that access together with ``actor``, whose access must still be what it was
    when they were loaded. Call it before locking any account, and name the actor here instead of locking them.
    A scope below another one links no access, so without an ``actor`` it locks no account.
    """
    record_id, label = _record_of(kind, _label(name))
    parent = _parent(parent_id)
    with rls_transaction(SYSTEM_CONTEXT):
        lock_scope_name(kind.value, label)
        holders = _lock_holders(kind.value, label, actor) if parent is None else _lock_actor(actor)
        node, linked = _create(kind, label, parent, created_by, now, holders, record_id)
    node.linked_access = linked
    return node


def rename_record_scope(
    scope_id: uuid.UUID, name: str, *, actor: AppUser | None = None, now: datetime | None = None
) -> ScopeNode:
    """Rename a registered scope when its record's title changes, keep the label on its active grants and open
    invitations in step, and link access given by the new name. Same caller rules as register_record_scope:
    authorized by the caller, before any account is locked, no audit event."""
    label = _label(name)
    with rls_transaction(SYSTEM_CONTEXT):
        kind = ScopeNode.objects.filter(pk=scope_id).values_list("kind", flat=True).first()
        if kind is None:
            raise NotFoundError("Scope not found.")
        lock_scope_name(kind, label)
        holders = _lock_holders(kind, label, actor)
        assert_lock_rank(LockRank.SCOPE_NODE, "scope")
        node = ScopeNode.objects.select_for_update(no_key=True).filter(pk=scope_id).first()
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
        if node.parent_id is None:
            node.linked_access = _link_labelled_access(node, holders, now or timezone.now())
    return node


def _named(kind: str, label: str) -> Q:
    """Rows of that kind naming ``label`` without an id. The label itself is compared too, so a row whose
    stored key is out of step is still found."""
    return Q(scope_type=kind, scope_id__isnull=True) & (Q(scope_key=fold_label(label)) | Q(scope_ref__iexact=label))


def _labelled_holders(kind: str, label: str) -> list[uuid.UUID]:
    held = RoleGrant.objects.filter(_named(kind, label), revoked_at__isnull=True)
    return list(held.values_list("user_id", flat=True).distinct())


def _lock_holders(kind: str, label: str, actor: AppUser | None) -> dict[uuid.UUID, AppUser]:
    """One call locks them all, because taking the actor's account apart from the others could leave two
    registrations waiting on each other."""
    accounts = lock_accounts(actor.pk if actor else None, *_labelled_holders(kind, label))
    if actor is not None:
        require_current(actor, accounts.get(actor.pk))
    return accounts


def _lock_actor(actor: AppUser | None) -> dict[uuid.UUID, AppUser]:
    if actor is None:
        return {}
    accounts = lock_accounts(actor.pk)
    require_current(actor, accounts.get(actor.pk))
    return accounts


def _merge_all(node: ScopeNode, held: list[RoleGrant], now: datetime) -> Iterator[tuple[RoleGrant, list[RoleGrant]]]:
    """Merge one holder's grants for a role, ordered by start. A grant that starts after the earlier one takes
    effect stays a grant of its own: merging it would give its access early, closing it would lose it."""
    while held:
        effective = max(now, held[0].valid_from)
        together = [grant for grant in held if grant.valid_from <= effective]
        held = [grant for grant in held if grant.valid_from > effective]
        yield _merge(node, together, now)


def _merge(node: ScopeNode, held: list[RoleGrant], now: datetime) -> tuple[RoleGrant, list[RoleGrant]]:
    """Point one of ``held`` at ``node`` and close the others into it: the first, or the first with safeguarding
    clearance, which cannot be added to a grant that lacks it."""
    kept = next((grant for grant in held if grant.has_safeguarding_grant), held[0])
    duplicates = [grant for grant in held if grant is not kept]
    kept.absorb(duplicates)
    for duplicate in duplicates:
        duplicate.close(f"Merged into grant {kept.pk}.", now)
        record_tombstone(RestoreTombstone.ControlType.GRANT_REVOKED, duplicate.pk, "Merged duplicate grant", now=now)
    kept.point_at(node)
    kept.save()
    return kept, duplicates


def _link_labelled_access(node: ScopeNode, holders: Mapping[uuid.UUID, AppUser], now: datetime) -> LinkedAccess:
    """Point active grants and open invitations that name ``node`` by label at it, so access given before
    the scope was registered keeps covering it. ``holders`` are the accounts the caller has locked."""
    matching = list(
        RoleGrant.objects.select_for_update()
        .filter(_named(node.kind, node.name) | Q(scope_id=node.pk), user_id__in=list(holders), revoked_at__isnull=True)
        .order_by("valid_from", "created_at", "id")
    )
    expired = [g for g in matching if g.valid_until is not None and g.valid_until <= now]
    for grant in expired:
        grant.close("Expired.", now)
    linked = sum(grant.scope_id is None and grant.revoked_at is None for grant in matching)
    by_holder: dict[tuple[uuid.UUID, str], list[RoleGrant]] = {}
    for grant in matching:
        if grant.revoked_at is None:
            by_holder.setdefault((grant.user_id, grant.role), []).append(grant)
    merged: list[dict[str, str]] = []
    changed: set[uuid.UUID] = set()
    for held in by_holder.values():
        for kept, duplicates in _merge_all(node, held, now):
            for duplicate in duplicates:
                merged.append(
                    {"grant_id": str(duplicate.pk), "merged_into": str(kept.pk), "user_id": str(duplicate.user_id)}
                )
                changed.add(duplicate.user_id)
    for user_id in sorted(changed):
        holders[user_id].bump_authorization_revision()
    invitations = list(
        Invitation.objects.select_for_update()
        .filter(_named(node.kind, node.name), consumed_at__isnull=True, revoked_at__isnull=True, expires_at__gt=now)
        .order_by("created_at", "id")
    )
    for invitation in invitations:
        invitation.point_at(node)
        invitation.save(update_fields=["scope_id", "scope_ref"])
    return LinkedAccess(
        linked=linked + len(invitations),
        expired=tuple(str(g.pk) for g in expired),
        merged=tuple(merged),
    )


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


def _may_see_graduates(actor: AppUser, now: datetime) -> bool:
    """A graduate's code stands for one person, so it is listed only for people who give graduates access or work
    with them."""
    facts = load_actor(actor)
    return any(
        evaluate_policy(facts, action, AuthorizationContext(now=now)).allowed
        for action in (Action.ACCESS_GRANT, Action.SCHOLARSHIP_VIEW)
    )


@in_own_compartment
def list_scopes(
    actor: AppUser,
    page: Page,
    *,
    kind: ScopeType | None = None,
    parent_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> OffsetPage[ScopeNode]:
    at = now or timezone.now()
    visible = _visible_scopes(actor, at)
    shows_graduates = _may_see_graduates(actor, at)
    known = names_no_hidden_place(actor, at, "pk")
    with rls_transaction(SYSTEM_CONTEXT):
        nodes = ScopeNode.objects.filter(known).select_related("parent").order_by("kind", "name_key", "id")
        if visible is not None:
            nodes = nodes.filter(visible)
        if not shows_graduates:
            nodes = nodes.exclude(kind=ScopeType.GRADUATE.value)
        if kind is not None:
            nodes = nodes.filter(kind=kind.value)
        if parent_id is not None:
            nodes = nodes.filter(parent_id=parent_id)
        return page.of(nodes)
