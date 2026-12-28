"""Who may still be in a call. Asked whenever someone's access, device, sign-in or place in the conversation ends, when
the media server reports a change, and every few seconds by the watch over calls."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import CallRole, EndedReason, ParticipantState
from apps.calls.models import SUBJECT, CallParticipant, CallSession
from apps.calls.services.access import lock_call
from apps.calls.services.enforcement import follow_after_commit
from apps.calls.services.safeguarding import check_supervision, is_switched_off, is_watched_over
from apps.identity.models import UserSession
from apps.messaging.domain.chat_rules import Capacity
from apps.messaging.models import ChatRoomDeviceLeaf
from apps.messaging.services.chat.removals import Standing, minors_among, standing_of
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)
_GONE = [state.value for state in (*rules.SHUT_OUT, ParticipantState.LEFT)]


def here(call: CallSession) -> QuerySet[CallParticipant]:
    """Everyone inside or waiting."""
    return call.participants.exclude(state__in=_GONE).select_related("device").order_by("joined_at", "pk")


def end_call(call: CallSession, reason: EndedReason, now: datetime, *, closes_room: bool = True) -> None:
    """Call holding it. The media server's room is closed once this commits, or else by the caller, who can then end
    several calls without waiting for the media server in between."""
    from apps.calls.services.recording import close_recording

    close_recording(call)
    call.end(reason, now)
    for person in here(call):
        person.leave(ParticipantState.LEFT, now)
    record_audit_event(
        action="calls.end",
        resource_type=SUBJECT,
        resource_id=str(call.pk),
        outcome="success",
        actor_role="system",
        metadata={"reason": reason.value},
    )
    if closes_room:
        follow_after_commit(call)
    else:
        announce_rooms([call.chat_room_id])


def still_keyed(call: CallSession, person: CallParticipant) -> bool:
    return ChatRoomDeviceLeaf.objects.filter(
        room=call.chat_room_id, device=person.device_id, removed_epoch__isnull=True
    ).exists()


def shut_out(call: CallSession, person: CallParticipant, state: ParticipantState, now: datetime) -> None:
    """Someone who must not be heard may still hold the keys of the call, so the others have to change them."""
    person.leave(state, now)
    if still_keyed(call, person):
        call.require_epoch(call.chat_room.current_epoch + 1)


def _may_still_come(call: CallSession, host: CallParticipant, now: datetime) -> bool:
    if host.admitted_at is not None:
        return False
    return call.started_at is None or now < call.started_at + rules.STARTER_COMES


def keep_a_host(call: CallSession, now: datetime) -> None:
    people = [person for person in here(call) if person.is_inside]
    host = call.participants.filter(call_role=CallRole.HOST.value).first()
    if host is not None and (host.is_inside or not people or _may_still_come(call, host, now)):
        return
    heirs = [person for person in people if person.role in {CallRole.CO_HOST, CallRole.SUPERVISOR}]
    heirs += [person for person in people if person.role == CallRole.PARTICIPANT]
    if not heirs:
        return
    if host is not None:
        supervises = call.chat_room.participants.filter(
            user=host.user_id, left_at__isnull=True, capacity=Capacity.SUPERVISOR.value
        ).exists()
        host.call_role = (CallRole.SUPERVISOR if supervises else CallRole.PARTICIPANT).value
        host.save(update_fields=["call_role"])
    heirs[0].call_role = CallRole.HOST.value
    heirs[0].save(update_fields=["call_role"])


def _standing_in(call: CallSession, now: datetime) -> Standing:
    members = list(call.chat_room.participants.filter(left_at__isnull=True))
    standing = standing_of(call.chat_room, members, now)
    if is_watched_over(call):
        return standing
    minors = minors_among(standing.entitled | standing.held, now)
    return Standing(standing.entitled - minors, standing.held - minors)


def settle_call(call: CallSession, now: datetime) -> list[str]:
    """Takes out whoever may no longer be here, and ends the call if it cannot go on. Returns the devices to cut off.
    Call holding it, with system rights."""
    if not call.is_active:
        return []
    if is_switched_off(call.kind):
        end_call(call, EndedReason.CANCELLED, now)
        return []
    people = list(here(call))
    standing = _standing_in(call, now)
    sessions = UserSession.objects.filter(pk__in=[person.session_id for person in people if person.session_id])
    ended_sessions = {
        session.pk
        for session in sessions.select_related("user")
        if session.revoked_at is not None or session.expiry_reason(session.user, now) is not None
    }
    cut_off = []
    for person in people:
        has_access = person.user_id in standing.entitled and person.device.is_active
        if has_access and person.session_id not in ended_sessions:
            continue
        cut_off.append(person.identity)
        if has_access:
            # Signing out ends this connection, not the right to come back with another.
            person.leave(ParticipantState.LEFT, now)
            continue
        # Someone whose account is held can come back once it is released.
        is_held = person.user_id in standing.held and person.device.is_active
        shut_out(call, person, ParticipantState.LEFT if is_held else ParticipantState.EVICTED, now)
    keep_a_host(call, now)
    is_watched = check_supervision(call, now)
    if cut_off:
        record_audit_event(
            action="calls.evict",
            resource_type=SUBJECT,
            resource_id=str(call.pk),
            outcome="success",
            actor_role="system",
            metadata={"people": len(cut_off)},
        )
    if not is_watched:
        end_call(call, EndedReason.CHAPERONE_MINIMUM_LOST, now)
    return cut_off


def settle(call_id: uuid.UUID, now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(call_id)
        if call is None or not call.is_active:
            return
        before = call.version
        cut_off = settle_call(call, now)
        # Ending it has asked for the same already
        if call.is_active and (cut_off or call.version != before):
            follow_after_commit(call, cut_off)


@contextmanager
def apart() -> Iterator[None]:
    """What goes wrong with one call must not hold up the others."""
    try:
        yield
    except Exception:
        logger.exception("A call could not be checked", extra={"event": "call_check_failed"})


def _settle_each(which: Q) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        open_calls = CallSession.objects.filter(state__in=[state.value for state in rules.ACTIVE_STATES])
        call_ids = list(open_calls.filter(which).distinct().values_list("pk", flat=True))
    for call_id in call_ids:
        with apart():
            settle(call_id, timezone.now())


def on_access_changed(ids: Mapping[str, str | list[str]]) -> None:
    """A person's access changed, or one of their sign-ins or devices ended."""
    fields = {"user_id": "user", "session_id": "session_id", "device_id": "device"}
    chosen = {f"participants__{fields[name]}": value for name, value in ids.items() if name in fields}
    if chosen:
        _settle_each(Q(**chosen))


def on_room_left(room_id: uuid.UUID) -> None:
    _settle_each(Q(chat_room=room_id))
