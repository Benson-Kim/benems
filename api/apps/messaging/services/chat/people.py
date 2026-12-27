"""Whom someone can start a conversation with: the people their chosen access already shares a place with."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q

from apps.beneficiaries.services.access import find_beneficiary
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import SAFEGUARDING_CLEARED_ROLES, Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.messaging.domain.chat_rules import Capacity
from apps.messaging.services.chat.access import reading

MAX_FOUND = 50


@dataclass(frozen=True, slots=True)
class Candidate:
    user_id: uuid.UUID
    name: str
    capacity: Capacity


def find_people(
    actor: AppUser, search: str, *, beneficiary_id: uuid.UUID | None, only_cleared: bool, now: datetime
) -> list[Candidate]:
    with reading(actor, now) as caller:
        caller.decision(Action.CHAT_ROOM_OPEN)
        place = caller.grant.scope
        where = Q(scope_type=place.kind.value, scope_id=place.scope_id)
        beneficiary = find_beneficiary(actor, beneficiary_id, now) if beneficiary_id else None
        if beneficiary is not None:
            where |= Q(scope_type=ScopeType.ORGANIZATION.value)
            where |= Q(scope_type=ScopeType.SCHOOL.value, scope_id=beneficiary.school_id)
            where |= Q(scope_type=ScopeType.GRADUATE.value, scope_id=beneficiary.pk, role=Role.GUARDIAN_PROXY.value)
            where |= Q(role=Role.GRADUATE.value, user=beneficiary.user_id)
        with caller.elevated():
            grants = RoleGrant.objects.filter(
                where,
                role__in=[role.value for role in RULES[Action.CHAT_USE].roles],
                revoked_at__isnull=True,
                is_resource_pinned=False,
                valid_from__lte=now,
            ).exclude(valid_until__lte=now)
            if only_cleared:
                cleared = [role.value for role in SAFEGUARDING_CLEARED_ROLES]
                watched = [Role.GRADUATE.value, Role.GUARDIAN_PROXY.value]
                grants = grants.filter(Q(has_safeguarding_grant=True) | Q(role__in=[*cleared, *watched]))
            people = (
                AppUser.objects.filter(pk__in=grants.values("user_id"), is_active=True, deactivated_at__isnull=True)
                .filter(display_name__icontains=search)
                .exclude(pk=actor.pk)
                .order_by("display_name", "pk")
            )
            found = list(people.values_list("pk", "display_name")[:MAX_FOUND])
            guardians = set(
                grants.filter(role=Role.GUARDIAN_PROXY.value, user__in=[pk for pk, _ in found]).values_list(
                    "user_id", flat=True
                )
            )
    owner = beneficiary.user_id if beneficiary else None

    def capacity(user_id: uuid.UUID) -> Capacity:
        if user_id == owner:
            return Capacity.BENEFICIARY
        return Capacity.GUARDIAN if user_id in guardians else Capacity.MEMBER

    return [Candidate(user_id, name, capacity(user_id)) for user_id, name in found]
