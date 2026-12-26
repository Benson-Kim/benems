"""Which of a person's grants a request or a service call acts under.

A compartment is one scope with one safeguarding clearance. Work happens inside a single compartment, under a
single grant of it: everything else the person holds stays closed until they choose it. The choice is taken for
them only when there is nothing to choose between.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from functools import wraps
from typing import Concatenate

from django.db.models import Q
from django.utils import timezone

from apps.identity.domain.roles import SAFEGUARDING_CLEARED_ROLES
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import AuthRequiredError, CompartmentInactiveError, CompartmentRequiredError
from apps.platform.services.rls import (
    BOOTSTRAP_SELF_ONLY,
    ActorContext,
    actor_context_for_user,
    current_active_grant_id,
    rls_transaction,
)


@dataclass(frozen=True, slots=True)
class Compartment:
    scope_type: str
    # The registered id, or the folded label of a scope that has none.
    scope: str
    safeguarding: bool


def compartment_of(grant: RoleGrant) -> Compartment:
    safeguarding = grant.has_safeguarding_grant or grant.role in SAFEGUARDING_CLEARED_ROLES
    return Compartment(grant.scope_type, str(grant.scope_id or grant.scope_key), safeguarding)


def bootstrap_context(user: AppUser) -> ActorContext:
    """Opens the person's own grants for reading and counts none of them as authority."""
    ctx = actor_context_for_user(user)
    if ctx is None:
        raise AuthRequiredError()
    return replace(ctx, active_grant_id=None, compartment_mode=BOOTSTRAP_SELF_ONLY)


def _live_grants(user: AppUser, now: datetime) -> list[RoleGrant]:
    """Longest held first, the order in which the account's primary grant is chosen."""
    with rls_transaction(bootstrap_context(user)):
        return list(
            RoleGrant.objects.filter(
                Q(valid_until__isnull=True) | Q(valid_until__gt=now),
                user_id=user.pk,
                revoked_at__isnull=True,
                valid_from__lte=now,
            ).order_by("valid_from", "created_at", "id")
        )


def chosen_grant(user: AppUser, grant_id: uuid.UUID) -> uuid.UUID:
    """``grant_id``, once it is shown to be a live grant of this person. Another person's reads like an ended one."""
    if all(grant.pk != grant_id for grant in _live_grants(user, timezone.now())):
        raise CompartmentInactiveError
    return grant_id


def only_grant(user: AppUser) -> uuid.UUID:
    """The grant to act under when the person has live grants in exactly one compartment."""
    grants = _live_grants(user, timezone.now())
    if len({compartment_of(grant) for grant in grants}) != 1:
        raise CompartmentRequiredError
    return grants[0].pk


@contextmanager
def bound_compartment(user: AppUser) -> Iterator[ActorContext]:
    """The context to act in, bound for the whole block. A grant bound already stays."""
    if not user.is_authenticated:
        raise AuthRequiredError()
    token = None if current_active_grant_id.get() is not None else current_active_grant_id.set(only_grant(user))
    try:
        ctx = actor_context_for_user(user)
        if ctx is None:
            raise AuthRequiredError()
        yield ctx
    finally:
        if token is not None:
            current_active_grant_id.reset(token)


def in_own_compartment[**P, R](
    service: Callable[Concatenate[AppUser, P], R],
) -> Callable[Concatenate[AppUser, P], R]:
    """For a service whose first argument is the person acting: it runs inside ``bound_compartment`` for them."""

    @wraps(service)
    def run(actor: AppUser, /, *args: P.args, **kwargs: P.kwargs) -> R:
        with bound_compartment(actor):
            return service(actor, *args, **kwargs)

    return run
