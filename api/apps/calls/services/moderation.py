"""What the host of a call and their co-hosts can do with the others in it."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime

from apps.calls.domain.call_rules import CallRole, CallState, MeetingKind, ParticipantState
from apps.calls.models import CallParticipant
from apps.calls.services.access import InCall, acting_in, require_moderator
from apps.calls.services.calls import CallView, view_of
from apps.calls.services.enforcement import follow_after_commit
from apps.calls.services.eviction import cut_off_person
from apps.identity.models import AppUser
from apps.messaging.domain.chat_rules import Capacity
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError


def _person(acting: InCall, participant_id: uuid.UUID) -> CallParticipant:
    person = acting.call.participants.filter(pk=participant_id).first()
    if person is None:
        raise NotFoundError("This person is not in the call.")
    return person


def _moderate(
    actor: AppUser,
    call_id: uuid.UUID,
    participant_id: uuid.UUID,
    action: str,
    change: Callable[[InCall, CallParticipant], None],
    *,
    now: datetime,
    host_only: bool = False,
) -> CallView:
    with acting_in(actor, call_id, now) as acting:
        require_moderator(acting, host_only=host_only)
        with acting.caller.elevated():
            person = _person(acting, participant_id)
            change(acting, person)
        acting.record(action, user_id=str(person.user_id))
        follow_after_commit(acting.call)
        return view_of(acting.caller, call_id)


def admit(actor: AppUser, call_id: uuid.UUID, participant_id: uuid.UUID, *, now: datetime) -> CallView:
    def let_in(acting: InCall, person: CallParticipant) -> None:
        if person.state != ParticipantState.WAITING_ROOM:
            return
        call = acting.call
        waits = call.kind == MeetingKind.SAFEGUARDED_MINOR and call.state != CallState.LIVE
        watches = call.chat_room.participants.filter(
            user=person.user_id, left_at__isnull=True, capacity=Capacity.SUPERVISOR.value
        ).exists()
        if waits and not watches:
            # The host has answered already, so they come in as soon as the call may go on.
            person.state = ParticipantState.WAITING_FOR_SUPERVISORS.value
            person.admitted_at = now
            person.save(update_fields=["state", "admitted_at"])
        else:
            person.let_in(now)

    return _moderate(actor, call_id, participant_id, "admit", let_in, now=now)


def set_muted(actor: AppUser, call_id: uuid.UUID, participant_id: uuid.UUID, muted: bool, *, now: datetime) -> CallView:
    def mute(acting: InCall, person: CallParticipant) -> None:
        person.is_muted_by_host = muted
        person.save(update_fields=["is_muted_by_host"])

    return _moderate(actor, call_id, participant_id, "mute" if muted else "unmute", mute, now=now)


def mute_all(actor: AppUser, call_id: uuid.UUID, *, now: datetime) -> CallView:
    """Everyone but the hosts."""
    with acting_in(actor, call_id, now) as acting:
        require_moderator(acting)
        with acting.caller.elevated():
            others = acting.call.participants.exclude(call_role__in=[CallRole.HOST.value, CallRole.CO_HOST.value])
            others.update(is_muted_by_host=True)
        acting.record("mute_all")
        follow_after_commit(acting.call)
        return view_of(acting.caller, call_id)


def set_on_stage(
    actor: AppUser, call_id: uuid.UUID, participant_id: uuid.UUID, on_stage: bool, *, now: datetime
) -> CallView:
    def move(acting: InCall, person: CallParticipant) -> None:
        person.is_on_stage = on_stage
        person.hand_raised = False
        person.save(update_fields=["is_on_stage", "hand_raised"])

    return _moderate(actor, call_id, participant_id, "invite_to_speak" if on_stage else "end_speaking", move, now=now)


def set_co_host(
    actor: AppUser, call_id: uuid.UUID, participant_id: uuid.UUID, co_host: bool, *, now: datetime
) -> CallView:
    def change(acting: InCall, person: CallParticipant) -> None:
        if person.role not in {CallRole.PARTICIPANT, CallRole.CO_HOST}:
            raise ConflictError("Only a member of staff in the call can become a co-host.")
        person.call_role = (CallRole.CO_HOST if co_host else CallRole.PARTICIPANT).value
        person.save(update_fields=["call_role"])

    action = "make_co_host" if co_host else "end_co_host"
    return _moderate(actor, call_id, participant_id, action, change, now=now, host_only=True)


def kick(actor: AppUser, call_id: uuid.UUID, participant_id: uuid.UUID, *, now: datetime) -> CallView:
    """For the rest of the call. The others change their keys before anyone sends again."""
    with acting_in(actor, call_id, now) as acting:
        me = require_moderator(acting)
        with acting.caller.elevated():
            person = _person(acting, participant_id)
            if person.pk == me.pk:
                raise ConflictError("Leave the call instead.")
            if person.role == CallRole.HOST:
                raise PermissionDeniedError(
                    "A co-host cannot remove the host.", details={"policy_id": "pol.call.moderate"}
                )
            changed = person.state != ParticipantState.KICKED
            if changed:
                cut_off_person(acting.call, person, ParticipantState.KICKED, now)
        if changed:
            acting.record("kick", user_id=str(person.user_id))
        return view_of(acting.caller, call_id)
