"""Shared by the services that keep records about a beneficiary."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from django.db.models import Q
from django.utils import timezone

from apps.beneficiaries.domain.values import STEWARD_ROLES
from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.policy import PolicyDecision
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role
from apps.platform.domain.errors import PermissionDeniedError, ValidationError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.schools.services.access import reach_of


class HasIdentity(Protocol):
    @property
    def pk(self) -> uuid.UUID: ...


def record_child_change(
    action: str,
    kind: str,
    row: HasIdentity,
    beneficiary: Beneficiary,
    actor: AppUser,
    decision: PolicyDecision,
    **metadata: object,
) -> None:
    """Audit a change. Its response returns the record, so the sensitive-read guard is asked first."""
    guard_sensitive_read(actor_id=actor.pk, resource_type=kind, record_ids=[row.pk])
    record_audit_event(
        action=action,
        resource_type=kind,
        resource_id=str(row.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"beneficiary_id": str(beneficiary.pk), **metadata},
    )


class Authored(Protocol):
    @property
    def author_id(self) -> uuid.UUID: ...


def require_author_or_steward(actor: AppUser, row: Authored, beneficiary: Beneficiary, now: datetime) -> None:
    """What a colleague wrote is theirs to withdraw, or a steward's."""
    if row.author_id != actor.pk and not reach_of(actor, STEWARD_ROLES, now).covers(beneficiary.school_id):
        raise PermissionDeniedError("Only the person who wrote this or a records steward can archive it.")


def not_future(day: date | None, now: datetime, what: str) -> date:
    today = timezone.localdate(now)
    if day is not None and day > today:
        raise ValidationError(f"The date of this {what} cannot be in the future.")
    return day or today


def trimmed(values: Mapping[str, object]) -> dict[str, object]:
    return {key: value.strip() if isinstance(value, str) else value for key, value in values.items()}


def readable_by[A: StrEnum](
    actor: AppUser,
    beneficiary: Beneficiary,
    readers: Mapping[A, frozenset[Role]],
    now: datetime,
) -> Q:
    """Rows whose audience includes one of the actor's live roles at this school, and the actor's own."""
    audiences = [
        audience.value
        for audience, roles in readers.items()
        if reach_of(actor, roles, now).covers(beneficiary.school_id)
    ]
    return Q(audience__in=audiences) | Q(author=actor)
