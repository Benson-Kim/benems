"""The adults who take part in an event."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from django.db import IntegrityError, transaction

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.missions.domain.enums import Attendance, EventPhase, EventType, PrimaryGroup, Rsvp
from apps.missions.domain.errors import (
    AlreadyThereError,
    AttendanceRolledUpError,
    GraduateLinkMissingError,
    ProgrammeClosedError,
)
from apps.missions.models import EventParticipation
from apps.missions.selectors.visibility import find_event
from apps.missions.services.context import (
    PARTICIPATION,
    Caller,
    acting,
    before_locking_records,
    event_target,
    finish,
    hold_caller,
    hold_members,
)
from apps.missions.services.plan import HeldProgramme, hold_programme
from apps.platform.domain.errors import NotFoundError
from apps.platform.records import VersionGuard, breaks
from apps.teams.models import TeamMember


def _require_graduate(caller: Caller, member: TeamMember) -> None:
    """Whoever leads as a graduate must be one, by the record they are linked to."""
    with caller.elevated():
        is_graduate = (
            member.graduate_id is not None
            and Beneficiary.objects.filter(pk=member.graduate_id, stage=BeneficiaryStage.GRADUATE.value).exists()
        )
    if not is_graduate:
        raise GraduateLinkMissingError()


def add_participant(
    user: AppUser,
    event_id: uuid.UUID,
    member_id: uuid.UUID,
    group: PrimaryGroup,
    rsvp: Rsvp = Rsvp.NOT_CONTACTED,
    *,
    now: datetime,
) -> EventParticipation:
    with acting(user, now) as caller:
        seen = find_event(caller, event_id)
        decision = caller.authorize(Action.EVENT_EDIT, event_target(seen))
        hold_caller(caller, joining=[member_id])
        held = hold_programme(caller, seen)
        held.require_open()
        member = hold_members(caller, [member_id])[member_id]
        if group == PrimaryGroup.GRAD_LEADER:
            _require_graduate(caller, member)
        try:
            with caller.elevated(), transaction.atomic():
                person = EventParticipation.objects.create(
                    event=held.event,
                    member=member,
                    group=group.value,
                    rsvp=rsvp.value,
                    created_at=now,
                    updated_at=now,
                )
        except IntegrityError as error:
            if breaks(error, "missions_participation_once") or breaks(error, "eventparticipation.member_id"):
                raise AlreadyThereError("That person already takes part in this event.") from None
            raise
        finish(caller, decision, "event.participant.add", PARTICIPATION, person.pk, _about(person))
        return person


def update_participant(
    user: AppUser,
    event_id: uuid.UUID,
    participation_id: uuid.UUID,
    changes: Mapping[str, Any],
    expected: VersionGuard,
    *,
    now: datetime,
) -> EventParticipation:
    actions = [Action.MISSION_RECORD_ATTENDANCE if name == "attendance" else Action.EVENT_EDIT for name in changes]
    with acting(user, now) as caller:
        seen = find_event(caller, event_id)
        if "attendance" in changes and seen.type == EventType.RETREAT:
            raise AttendanceRolledUpError()
        decision = caller.authorize_each(actions, event_target(seen))
        hold_caller(caller)
        held = hold_programme(caller, seen)
        _require_writable(held, changes)
        with caller.elevated():
            before_locking_records("participants")
            person = (
                EventParticipation.objects.select_for_update(of=("self",))
                .select_related("member")
                .filter(event=held.event, pk=participation_id)
                .first()
            )
        if person is None:
            raise NotFoundError("Participant not found.")
        expected.check(person.version)
        if changes.get("group") == PrimaryGroup.GRAD_LEADER and person.group != PrimaryGroup.GRAD_LEADER:
            _require_graduate(caller, person.member)
        with caller.elevated():
            changed = person.apply(changes)
            if changed:
                person.save_revision(changed, now)
        finish(
            caller,
            decision,
            "event.participant.update",
            PARTICIPATION,
            person.pk,
            {**_about(person), "fields": sorted(changed)},
        )
        return person


def _require_writable(held: HeldProgramme, changes: Mapping[str, Any]) -> None:
    """Attendance can be written down until the event is archived, also after it is over."""
    if set(changes) != {"attendance"}:
        held.require_open()
        return
    held.root.require_active()
    held.event.require_active()
    if held.event.phase == EventPhase.CANCELLED and changes["attendance"] != Attendance.NOT_RECORDED:
        raise ProgrammeClosedError("Nobody attends a cancelled event.")


def _about(person: EventParticipation) -> dict[str, Any]:
    return {"event_id": str(person.event_id), "member_id": str(person.member_id)}
