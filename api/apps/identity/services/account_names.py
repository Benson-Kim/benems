"""Names of account holders, for the people who give access. Nobody is given the whole list of accounts."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext, evaluate_policy
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize, load_actor
from apps.identity.services.compartments import in_own_compartment
from apps.platform.domain.errors import ValidationError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

MIN_LETTERS = 3
MAX_FOUND = 20


@dataclass(frozen=True, slots=True)
class FoundAccount:
    user_id: uuid.UUID
    name: str
    email: str
    is_open: bool


@in_own_compartment
def reads_emails(actor: AppUser, *, now: datetime | None = None) -> bool:
    """Whether the lists of who holds what also give this person the holder's address."""
    context = AuthorizationContext(now=now or timezone.now())
    return evaluate_policy(load_actor(actor), Action.ACCESS_VIEW_EMAILS, context).allowed


@in_own_compartment
def find_accounts(actor: AppUser, search: str, *, now: datetime | None = None) -> list[FoundAccount]:
    """By part of a name, or by how the address begins: the part after it is shared by a whole organization."""
    decision = authorize(actor, Action.ACCESS_GRANT, AuthorizationContext(now=now or timezone.now()))
    wanted = " ".join(search.split())
    if sum(char.isalnum() for char in wanted) < MIN_LETTERS:
        raise ValidationError(f"Type at least {MIN_LETTERS} letters.")
    with rls_transaction(SYSTEM_CONTEXT):
        people = (
            AppUser.objects.filter(Q(display_name__icontains=wanted) | Q(email__istartswith=wanted))
            .exclude(email__endswith="@erased.invalid")
            .order_by("display_name", "pk")
        )
        found = [
            FoundAccount(user.pk, user.display_name, user.email, user.access_refusal() is None)
            for user in people[:MAX_FOUND]
        ]
        record_audit_event(
            action="account.search",
            resource_type="user",
            resource_id="",
            outcome="success",
            actor_id=actor.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={"found": len(found), "user_ids": [str(one.user_id) for one in found]},
        )
    return found
