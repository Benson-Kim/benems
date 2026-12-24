"""When two people count as independent. Two account ids are not enough: one administrator could
create the second account for themselves."""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db.models import QuerySet

from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

# Long enough for others to notice a new role before it can be used against someone.
COOLING_PERIOD = timedelta(days=7)
REISSUE_GAP = timedelta(hours=1)


def _grants_used(person: AppUser, action: Action, now: datetime) -> QuerySet[RoleGrant]:
    return RoleGrant.objects.filter(
        user=person,
        role__in=[role.value for role in RULES[action].roles],
        scope_type=ScopeType.ORGANIZATION.value,
        revoked_at__isnull=True,
        valid_from__lte=now,
    ).exclude(valid_until__lte=now)


def _refuse_same_person(first: AppUser, second: AppUser, action: Action) -> None:
    if first.pk == second.pk:
        raise PermissionDeniedError(
            "A different person must approve this.", details={"policy_id": f"{RULES[action].policy_id}:two-people"}
        )


def _held_since(person: AppUser, action: Action, now: datetime) -> tuple[datetime | None, bool]:
    """Since when this person has held the needed role without a break, and whether a bootstrap gave it.

    Extending a role means ending one grant and making another, which must not count as a new appointment."""
    roles = [role.value for role in RULES[action].roles]
    history = list(
        RoleGrant.objects.filter(user=person, role__in=roles, scope_type=ScopeType.ORGANIZATION.value).exclude(
            valid_from__gt=now
        )
    )
    live = {grant.pk for grant in _grants_used(person, action, now)}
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


def _is_settled(person: AppUser, action: Action, now: datetime) -> bool:
    since, bootstrapped = _held_since(person, action, now)
    return bootstrapped or (since is not None and since <= now - COOLING_PERIOD)


def require_settled(person: AppUser, action: Action, *, now: datetime) -> None:
    """The role used here must be a week old, whoever gave it: one administrator can appoint two others."""
    with rls_transaction(SYSTEM_CONTEXT):
        if _is_settled(person, action, now):
            return
    raise PermissionDeniedError(
        "Everyone involved must have held the needed role for seven days. Ask another administrator.",
        details={"policy_id": f"{RULES[action].policy_id}:independent-people"},
    )


def require_independent(
    approver: AppUser, approving: Action, requester: AppUser, requesting: Action, *, now: datetime
) -> None:
    _refuse_same_person(approver, requester, approving)
    require_settled(approver, approving, now=now)
    require_settled(requester, requesting, now=now)


def refuse_own_appointee(first: AppUser, second: AppUser, action: Action, *, now: datetime) -> None:
    """The lighter rule, for work that new staff must be able to do in their first week."""
    _refuse_same_person(first, second, action)
    with rls_transaction(SYSTEM_CONTEXT):
        for person, other in ((first, second), (second, first)):
            by_others = _grants_used(person, action, now).exclude(approved_by=other)
            if not by_others.exists() and not _is_settled(person, action, now):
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
