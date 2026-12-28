"""Starting a call, showing it, changing how it runs and ending it."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from django.conf import settings
from django.db import IntegrityError, transaction

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import (
    KINDS_FOR_ROOM,
    CallRole,
    CallState,
    ConsentAction,
    EncryptionMode,
    EndedReason,
    MeetingKind,
    ParticipantState,
)
from apps.calls.domain.errors import CallsUnavailableError
from apps.calls.models import SUBJECT, CallParticipant, CallSession, RecordingConsent
from apps.calls.services import media_server
from apps.calls.services.access import InCall, acting_in, count_read, find_call, require_moderator
from apps.calls.services.enforcement import follow_after_commit
from apps.calls.services.safeguarding import refuse_switched_off, takes_calls
from apps.calls.services.settling import end_call
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import SensitivityTier
from apps.identity.models import AppUser
from apps.messaging.models import ChatRoom, ChatRoomDeviceLeaf
from apps.messaging.services.chat.access import ChatCaller, lock_room, reading, writing
from apps.messaging.services.chat.devices import writing_device
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.records import VersionGuard
from apps.platform.services.personal_data import ERASED_TEXT
from apps.retention.services.subject_keys import SubjectTextSealer
from apps.workspaces.domain.offices import GovernanceKind
from apps.workspaces.models import CommitteeWorkspace

MAX_LISTED = 100
ALREADY_OPEN = "A call is already open in this conversation. Join it instead."
_sealer = SubjectTextSealer()


@dataclass(frozen=True, slots=True)
class NewCall:
    call_id: uuid.UUID
    room_id: uuid.UUID
    device_id: uuid.UUID
    kind: MeetingKind | None = None
    topic: str = ""
    scheduled_for: datetime | None = None
    waiting_room: bool = False
    is_recorded: bool = False


@dataclass(frozen=True, slots=True)
class CallView:
    call: CallSession
    topic: str
    me: CallParticipant | None
    people: tuple[CallParticipant, ...] = ()
    names: dict[uuid.UUID, str] = field(default_factory=dict)
    # Each device's place in the encryption, which everyone compares with what their own device knows.
    leaves: dict[uuid.UUID, int] = field(default_factory=dict)
    consents: dict[uuid.UUID, ConsentAction] = field(default_factory=dict)
    officers_agreed: int = 0


def latest_consents(call: CallSession) -> dict[uuid.UUID, ConsentAction]:
    answers = RecordingConsent.objects.filter(call=call).order_by("created_at", "pk")
    return {user_id: ConsentAction(action) for user_id, action in answers.values_list("user", "consent_action")}


def _topics(calls: Sequence[CallSession]) -> dict[uuid.UUID, str]:
    shown: dict[uuid.UUID, str] = {}
    for kind in ("beneficiary", SUBJECT):
        named = [call for call in calls if call.sealed_topic and call.topic_key[0] == kind]
        texts = _sealer.unseal_each(kind, [(call.topic_key[1], call.sealed_topic) for call in named])
        shown |= {call.pk: ERASED_TEXT if text is None else text for call, text in zip(named, texts, strict=True)}
    return shown


def view_of(caller: ChatCaller, call_id: uuid.UUID) -> CallView:
    """Reads under the person's own access, so nobody sees more of a call than the database lets them."""
    call, _ = find_call(caller, call_id)
    count_read(caller, call.pk)
    people = tuple(CallParticipant.objects.filter(call=call).order_by("joined_at", "pk"))
    me = next((person for person in people if person.user_id == caller.user.pk), None)
    if me is None or not me.is_inside:
        people = tuple(person for person in people if person is me)
    consents = latest_consents(call)
    agreed = call.activations.count()
    with caller.elevated():
        names = dict(AppUser.objects.filter(pk__in=[one.user_id for one in people]).values_list("pk", "display_name"))
        leaves = dict(
            ChatRoomDeviceLeaf.objects.filter(
                room=call.chat_room_id, device__in=[one.device_id for one in people], removed_epoch__isnull=True
            ).values_list("device_id", "leaf_index")
        )
    return CallView(call, _topics([call]).get(call.pk, ""), me, people, names, leaves, consents, agreed)


def get_call(actor: AppUser, call_id: uuid.UUID, *, now: datetime) -> CallView:
    with reading(actor, now) as caller:
        return view_of(caller, call_id)


def list_calls(actor: AppUser, *, now: datetime, room_id: uuid.UUID | None = None) -> list[CallView]:
    """The calls that are open or still to come, in the conversations the chosen access opens."""
    with reading(actor, now) as caller:
        caller.decision()
        rooms = caller.memberships()
        if room_id is not None:
            caller.membership(room_id)
            rooms = rooms.filter(room=room_id)
        calls = list(
            CallSession.objects.filter(chat_room__in=rooms.values("room"))
            .exclude(state=CallState.ENDED.value)
            .select_related("chat_room")
            .order_by("created_at", "pk")[:MAX_LISTED]
        )
        if calls:
            ids = [call.pk for call in calls]
            count_read(caller, *ids)
        topics = _topics(calls)
        mine = {one.call_id: one for one in CallParticipant.objects.filter(call__in=calls, user=caller.user)}
    return [CallView(call, topics.get(call.pk, ""), mine.get(call.pk)) for call in calls]


def can_open_in(actor: AppUser, room_id: uuid.UUID, *, now: datetime) -> bool:
    """Whether the conversation takes calls at all. Who may start one is for the caller's role to say."""
    with reading(actor, now) as caller:
        return takes_calls(caller.membership(room_id).room)


def _kind(new: NewCall, room: ChatRoom) -> MeetingKind:
    allowed = KINDS_FOR_ROOM[room.kind]
    kind = new.kind or allowed[0]
    if kind not in allowed:
        raise ValidationError("This conversation does not hold that kind of call.")
    refuse_switched_off(kind)
    if kind == MeetingKind.BOARD:
        boards = CommitteeWorkspace.objects.filter(governance_kind=GovernanceKind.BOARD.value)
        if room.scope_id is None or not boards.filter(pk=room.scope_id).exists():
            raise ValidationError("Only a board holds a board meeting.")
    if new.is_recorded and (kind != MeetingKind.BOARD or not settings.ENABLE_GOVERNANCE_RECORDING):
        raise ValidationError("Calls are not recorded.")
    return kind


def _check_time(new: NewCall, now: datetime) -> None:
    if new.scheduled_for is not None and not now < new.scheduled_for <= now + rules.MAX_AHEAD:
        raise ValidationError("Choose a time within the next 90 days.")


def _refuse_second(room: ChatRoom) -> None:
    if room.calls.filter(state__in=[state.value for state in rules.ACTIVE_STATES]).exists():
        raise ConflictError(ALREADY_OPEN)


def open_call(actor: AppUser, new: NewCall, *, now: datetime) -> CallView:
    """Whoever starts the call is its host. They still join it like everyone else."""
    if not media_server.is_set_up():
        raise CallsUnavailableError("Calls are not set up on this server.")
    _check_time(new, now)
    with writing(actor, now) as caller:
        decision = caller.decision(Action.CALL_START)
        device = writing_device(caller, new.device_id)
        room, _ = lock_room(caller, new.room_id)
        with caller.elevated():
            repeated = CallSession.objects.filter(pk=new.call_id).first()
            if repeated is None:
                kind = _kind(new, room)
                if new.scheduled_for is None:
                    _refuse_second(room)
                call = CallSession(
                    id=new.call_id,
                    chat_room=room,
                    scope_type=room.scope_type,
                    scope_id=room.scope_id,
                    meeting_kind=kind.value,
                    media_room_name=f"{rules.ROOM_NAME_PREFIX}{uuid.uuid4()}",
                    encryption_mode=(EncryptionMode.RECORDED if new.is_recorded else EncryptionMode.END_TO_END).value,
                    state=(CallState.SCHEDULED if new.scheduled_for else CallState.RINGING).value,
                    waiting_room_enabled=new.waiting_room,
                    stage_mode=room.participants.filter(left_at__isnull=True).count() > rules.STAGE_ABOVE,
                    created_by=caller.user,
                    created_at=now,
                    scheduled_for=new.scheduled_for,
                    empty_since=None if new.scheduled_for else now,
                )
                topic = new.topic.strip()
                call.sealed_topic = _sealer.seal(*call.topic_key, topic) if topic else ""
                try:
                    with transaction.atomic():
                        call.save(force_insert=True)
                except IntegrityError:
                    raise ConflictError(ALREADY_OPEN) from None
                CallParticipant.objects.create(
                    call=call,
                    user=caller.user,
                    device=device,
                    call_role=CallRole.HOST.value,
                    state=ParticipantState.LEFT.value,
                    joined_at=now,
                )
        if repeated is not None:
            if repeated.created_by_id != actor.pk or repeated.chat_room_id != room.pk:
                raise ConflictError("Start the call again.")
            return view_of(caller, repeated.pk)
        count_read(caller, call.pk)
        caller.record(
            "calls.start",
            SUBJECT,
            call.pk,
            decision,
            is_safeguarding=_marks(room),
            kind=kind.value,
            recorded=new.is_recorded,
        )
        announce_rooms([room.pk])
        return view_of(caller, call.pk)


def _marks(room: ChatRoom) -> bool:
    return room.sensitivity_tier == SensitivityTier.SAFEGUARDING


def start_scheduled(actor: AppUser, call_id: uuid.UUID, *, now: datetime) -> CallView:
    with acting_in(actor, call_id, now) as acting:
        call = acting.call
        refuse_switched_off(call.kind)
        with acting.caller.elevated():
            me = acting.me()
            if me is None or me.role != CallRole.HOST:
                raise ConflictError("Whoever planned this call starts it.")
            if call.state == CallState.SCHEDULED:
                _refuse_second(call.chat_room)
                call.state = CallState.RINGING.value
                call.empty_since = now
                try:
                    with transaction.atomic():
                        call.save_change("state", "empty_since")
                except IntegrityError:
                    raise ConflictError(ALREADY_OPEN) from None
                acting.record("start_planned")
                announce_rooms([call.chat_room_id])
        return view_of(acting.caller, call_id)


SWITCHES = ("is_locked", "waiting_room_enabled", "camera_allowed", "screen_share_allowed", "stage_mode")


def change_call(
    actor: AppUser, call_id: uuid.UUID, changes: dict[str, bool], guard: VersionGuard, *, now: datetime
) -> CallView:
    if not changes or set(changes) - set(SWITCHES):
        raise ValidationError
    with acting_in(actor, call_id, now) as acting:
        require_moderator(acting)
        call = acting.call
        with acting.caller.elevated():
            for name, value in changes.items():
                setattr(call, name, value)
            call.save_change(*changes, guard=guard)
        acting.record("change", **changes)
        follow_after_commit(call)
        return view_of(acting.caller, call_id)


def end_for_all(actor: AppUser, call_id: uuid.UUID, *, now: datetime) -> None:
    with acting_in(actor, call_id, now, even_if_ended=True, is_shown=False) as acting:
        if acting.call.ended_at is not None:
            return
        if acting.call.state == CallState.SCHEDULED:
            _cancel(acting)
            return
        require_moderator(acting)
        acting.record("end_for_all")
        with acting.caller.elevated():
            end_call(acting.call, EndedReason.BY_HOST, now)


def _cancel(acting: InCall) -> None:
    with acting.caller.elevated():
        me = acting.me()
        if me is None or me.role != CallRole.HOST:
            raise ConflictError("Whoever planned this call cancels it.")
        acting.call.end(EndedReason.CANCELLED, acting.now)
    acting.record("cancel")
    announce_rooms([acting.call.chat_room_id])
