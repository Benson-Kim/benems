"""When two people count as independent. Two account ids are not enough: one administrator could
create the second account for themselves."""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db.models import Q, QuerySet

from apps.identity.domain.policy import RULES, Action, ScopeRef
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

# Long enough for others to notice a new role before it can be used against someone.
COOLING_PERIOD = timedelta(days=7)
REISSUE_GAP = timedelta(hours=1)


def _reaching(scope: ScopeRef | None) -> Q:
    """Grants that reach the work: organization-wide ones and, when it belongs to one scope, those on that scope."""
    everywhere = Q(scope_type=ScopeType.ORGANIZATION.value)
    if scope is None or scope.scope_id is None:
        return everywhere
    return everywhere | Q(scope_type=scope.kind.value, scope_id=scope.scope_id)


def _grants_used(person: AppUser, action: Action, now: datetime, scope: ScopeRef | None = None) -> QuerySet[RoleGrant]:
    return RoleGrant.objects.filter(
        _reaching(scope),
        user=person,
        role__in=[role.value for role in RULES[action].roles],
        revoked_at__isnull=True,
        valid_from__lte=now,
    ).exclude(valid_until__lte=now)


def _refuse_same_person(first: AppUser, second: AppUser, action: Action) -> None:
    if first.pk == second.pk:
        raise PermissionDeniedError(
            "A different person must approve this.", details={"policy_id": f"{RULES[action].policy_id}:two-people"}
        )


def _held_since(
    person: AppUser, action: Action, now: datetime, scope: ScopeRef | None = None
) -> tuple[datetime | None, bool]:
    """Since when this person has held the needed role without a break, and whether a bootstrap gave it.

    Extending a role means ending one grant and making another, which must not count as a new appointment."""
    roles = [role.value for role in RULES[action].roles]
    history = list(RoleGrant.objects.filter(_reaching(scope), user=person, role__in=roles).exclude(valid_from__gt=now))
    live = {grant.pk for grant in _grants_used(person, action, now, scope)}
    since: datetime | None = None
    bootstrapped = False
    # Newest first, so each grant is compared with the start of everything after it.
    for grant in sorted(history, key=lambda item: (item.pk in live, item.created_at), reverse=True):
        ended = min((end for end in (grant.revoked_at, grant.valid_until) if end is not None), default=now)
        if grant.pk not in live and (since is None or ended < since - REISSUE_GAP):
            continue
        started = max(grant.created_at, grant.valid_from)
        since = started if since is None else min(since, started)
        bootstrapped = bootstrapped or grant.approved_by_id is None
    return since, bootstrapped


def _is_settled(person: AppUser, action: Action, now: datetime, scope: ScopeRef | None = None) -> bool:
    since, bootstrapped = _held_since(person, action, now, scope)
    return bootstrapped or (since is not None and since <= now - COOLING_PERIOD)


def require_settled(person: AppUser, action: Action, *, now: datetime, scope: ScopeRef | None = None) -> None:
    """The role used here must be a week old, whoever gave it: one administrator can appoint two others. ``scope`` is
    where the work belongs, when a role held on that scope alone is enough."""
    with rls_transaction(SYSTEM_CONTEXT):
        if _is_settled(person, action, now, scope):
            return
    raise PermissionDeniedError(
        "Everyone involved must have held the needed role for seven days. Ask another administrator.",
        details={"policy_id": f"{RULES[action].policy_id}:independent-people"},
    )


def require_independent(
    approver: AppUser,
    approving: Action,
    requester: AppUser,
    requesting: Action,
    *,
    now: datetime,
    scope: ScopeRef | None = None,
) -> None:
    _refuse_same_person(approver, requester, approving)
    require_settled(approver, approving, now=now, scope=scope)
    require_settled(requester, requesting, now=now, scope=scope)


def refuse_own_appointee(
    first: AppUser,
    second: AppUser,
    action: Action,
    *,
    now: datetime,
    second_action: Action | None = None,
    scope: ScopeRef | None = None,
) -> None:
    """The lighter rule, for work that new staff must be able to do in their first week.

    ``second_action`` is what the second person did, when that takes another role than ``action``. ``scope`` is
    the event or school the work belongs to, where a role held on that scope alone is enough."""
    _refuse_same_person(first, second, action)
    with rls_transaction(SYSTEM_CONTEXT):
        for person, used, other in ((first, action, second), (second, second_action or action, first)):
            by_others = _grants_used(person, used, now, scope).exclude(approved_by=other)
            if not by_others.exists() and not _is_settled(person, used, now, scope):
                raise PermissionDeniedError(
                    "One of you gave the other this role less than seven days ago. Ask someone else.",
                    details={"policy_id": f"{RULES[action].policy_id}:independent-people"},
                )


def require_still_trusted(person: AppUser) -> None:
    """Disabling or holding an account leaves its roles in place, so a request it made needs its own check."""
    with rls_transaction(SYSTEM_CONTEXT):
        current = AppUser.objects.get(pk=person.pk)
    if current.access_refusal() is not None:
        raise ConflictError("The person who started this can no longer sign in. Someone else must start it again.")
