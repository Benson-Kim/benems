"""Giving someone a duty, changing it and handing it over."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, PreconditionFailedError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.teams.domain import rules
from apps.teams.domain.enums import DutyScopeType, DutyType
from apps.teams.domain.errors import DutyHandedOverError
from apps.teams.models import DutyAssignment
from apps.teams.services.context import (
    DUTY,
    MEMBER,
    Caller,
    Held,
    Target,
    duty_target,
    finish,
    hold,
    visible_duties,
    writing,
)
from apps.teams.services.queries import DutyView, duty_view


@dataclass(frozen=True, slots=True)
class NewDuty:
    member_id: uuid.UUID
    duty: DutyType
    scope_type: DutyScopeType = DutyScopeType.ORGANIZATION
    scope_id: uuid.UUID | None = None
    from_date: date | None = None
    until_date: date | None = None


def _check_registered(held: Held, target: Target) -> None:
    if target.scope_id is None:
        return
    node = held.scopes.get(target.scope_id)
    if node is None or node.kind != target.kind.value:
        raise ValidationError("scope_id is not a registered scope of that kind.")


def _find(caller: Caller, duty_id: uuid.UUID) -> DutyAssignment:
    found = visible_duties(caller).filter(pk=duty_id).first()
    if found is None:
        raise NotFoundError("Duty not found.")
    return found


def _lock(caller: Caller, seen: DutyAssignment, expected: IfMatch) -> DutyAssignment:
    with caller.elevated():
        duty = DutyAssignment.objects.select_for_update().get(pk=seen.pk)
    if not visible_duties(caller).filter(pk=duty.pk).exists():
        raise NotFoundError("Duty not found.")
    # Authority was decided, and other rows locked, for the duty as it was seen before this lock.
    if duty.version != seen.version:
        raise PreconditionFailedError()
    expected.check(duty.version)
    return duty


def _finish(
    caller: Caller, authority: rules.Authority, action: str, duty: DutyAssignment, metadata: Mapping[str, Any]
) -> DutyView:
    view = duty_view(caller, duty)
    finish(caller, authority, f"team.duty.{action}", DUTY, duty.pk, metadata, reads=view.people)
    return view


def create_duty(user: AppUser, new: NewDuty, *, now: datetime) -> DutyView:
    rules.check_duty_scope(new.scope_type, new.scope_id)
    rules.check_duty_dates(new.from_date, new.until_date)
    target = duty_target(new.scope_type.value, new.scope_id)
    with writing(user, now) as caller:
        caller.authorize(Action.TEAM_MANAGE, target)
        held = hold(caller, joining={MEMBER: [new.member_id]}, scopes=target.scope_ids, members=[new.member_id])
        authority = caller.authorize(Action.TEAM_MANAGE, target)
        _check_registered(held, target)
        member = held.member(new.member_id)
        rules.check_takes_work([member.facts], caller.today)
        duty = DutyAssignment(
            member=member,
            duty=new.duty.value,
            scope_type=new.scope_type.value,
            scope_id=new.scope_id,
            from_date=new.from_date,
            until_date=new.until_date,
            created_by=user,
            updated_by=user,
            created_at=now,
            updated_at=now,
        )
        with caller.elevated():
            duty.save(force_insert=True)
        return _finish(caller, authority, "create", duty, {"member_id": str(member.pk), "duty": duty.duty})


def update_duty(
    user: AppUser, duty_id: uuid.UUID, changes: Mapping[str, Any], *, expected: IfMatch, now: datetime
) -> DutyView:
    """``changes`` may name the scope and the dates. A duty that moves needs authority where it was and where it
    goes, so nobody can take a duty out of someone else's event."""
    with writing(user, now) as caller:
        seen = _find(caller, duty_id)
        before = duty_target(seen.scope_type, seen.scope_id)
        scope_type = DutyScopeType(changes.get("scope_type", seen.scope_type))
        scope_id = changes.get("scope_id", seen.scope_id)
        rules.check_duty_scope(scope_type, scope_id)
        after = duty_target(scope_type.value, scope_id)
        for target in (before, after):
            caller.authorize(Action.TEAM_MANAGE, target)
        held = hold(caller, scopes=before.scope_ids | after.scope_ids)
        duty = _lock(caller, seen, expected)
        caller.authorize(Action.TEAM_MANAGE, before)
        authority = caller.authorize(Action.TEAM_MANAGE, after)
        if duty.handover_to_member_id is not None:
            raise DutyHandedOverError()
        if not changes:
            raise ValidationError("Send at least one field to change.")
        _check_registered(held, after)
        duty.scope_type, duty.scope_id = scope_type.value, scope_id
        duty.from_date = changes.get("from_date", duty.from_date)
        duty.until_date = changes.get("until_date", duty.until_date)
        rules.check_duty_dates(duty.from_date, duty.until_date)
        duty.touch(user, now)
        with caller.elevated():
            duty.save()
        return _finish(caller, authority, "update", duty, {"fields": sorted(changes)})


def hand_over_duty(
    user: AppUser,
    duty_id: uuid.UUID,
    *,
    to_member_id: uuid.UUID,
    until_date: date,
    expected: IfMatch,
    now: datetime,
) -> tuple[DutyView, DutyView]:
    """End the duty on ``until_date`` and give it to someone else from the day after. Returns both duties."""
    with writing(user, now) as caller:
        seen = _find(caller, duty_id)
        target = duty_target(seen.scope_type, seen.scope_id)
        caller.authorize(Action.TEAM_MANAGE, target)
        held = hold(caller, joining={MEMBER: [to_member_id]}, scopes=target.scope_ids, members=[to_member_id])
        duty = _lock(caller, seen, expected)
        authority = caller.authorize(Action.TEAM_MANAGE, target)
        if duty.handover_to_member_id is not None:
            raise DutyHandedOverError()
        if to_member_id == duty.member_id:
            raise ValidationError("Choose someone other than the person who holds the duty.")
        next_holder = held.member(to_member_id)
        starts = rules.handover_start(until_date)
        rules.check_takes_work([next_holder.facts], max(caller.today, starts))
        rules.check_duty_dates(duty.from_date, until_date)
        duty.hand_over(next_holder, until_date, user, now)
        successor = DutyAssignment(
            member=next_holder,
            duty=duty.duty,
            scope_type=duty.scope_type,
            scope_id=duty.scope_id,
            from_date=starts,
            created_by=user,
            updated_by=user,
            created_at=now,
            updated_at=now,
        )
        with caller.elevated():
            duty.save()
            successor.save(force_insert=True)
        next_view = duty_view(caller, successor)
        handed = _finish(
            caller,
            authority,
            "handover",
            duty,
            {"to_member_id": str(to_member_id), "next_duty_id": str(successor.pk)},
        )
        return handed, next_view
