"""Coming into a call: asking to join, the token that opens the media server for less than a minute, and leaving."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db import DatabaseError, transaction

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import CallRole, CallState, ConsentAction, ParticipantState, RecordingStatus
from apps.calls.domain.errors import (
    CallEndedError,
    CallLockedError,
    CallsUnavailableError,
    KeysBehindError,
    NotAdmittedError,
)
from apps.calls.models import CallParticipant, CallSession, JoinTokenIssue
from apps.calls.services.access import InCall, acting_in
from apps.calls.services.calls import CallView, latest_consents, view_of
from apps.calls.services.enforcement import follow, follow_after_commit, metadata_of, permission_for
from apps.calls.services.media_server import MediaServerError, Permission, media_server, seconds, sign
from apps.calls.services.recording import is_supported
from apps.calls.services.safeguarding import is_watched_over, refuse_switched_off
from apps.calls.services.settling import settle_call
from apps.identity.domain.roles import EXTERNAL_ROLES
from apps.identity.models import AppUser, UserSession
from apps.messaging.domain.chat_rules import Capacity
from apps.messaging.domain.errors import MemberRemovalRequiredError, NotInEncryptionError
from apps.messaging.models import ChatDevice, ChatRoomDeviceLeaf
from apps.messaging.services.chat.access import WATCHED_OVER
from apps.messaging.services.chat.devices import writing_device
from apps.messaging.services.chat.removals import minors_among
from apps.platform.db.guards import refused_by_guard
from apps.platform.domain.errors import AuthRequiredError, ConflictError, PermissionDeniedError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


@dataclass(frozen=True, slots=True)
class Caller:
    """Where a request to join comes from."""

    device_id: uuid.UUID
    session_id: uuid.UUID | None
    ip_hash: str = ""


@dataclass(frozen=True, slots=True)
class JoinToken:
    url: str
    token: str
    expires_at: datetime
    epoch: int
    rejoin_seq: int
    leaf_index: int
    is_audio_only: bool


def _role(acting: InCall) -> CallRole:
    if acting.membership.capacity == Capacity.SUPERVISOR:
        return CallRole.SUPERVISOR
    is_guest = acting.membership.capacity in WATCHED_OVER or acting.caller.grant.role in EXTERNAL_ROLES
    return CallRole.GUEST if is_guest else CallRole.PARTICIPANT


def _entry(acting: InCall, person: CallParticipant) -> ParticipantState:
    call = acting.call
    supervises = acting.membership.capacity == Capacity.SUPERVISOR
    if call.waiting_room_enabled and person.admitted_at is None and person.role not in rules.ALWAYS_ON_STAGE:
        return ParticipantState.WAITING_ROOM
    if is_watched_over(call) and not supervises and call.state != CallState.LIVE:
        return ParticipantState.WAITING_FOR_SUPERVISORS
    return ParticipantState.ADMITTED


def _leaf(call: CallSession, device: ChatDevice) -> int:
    leaf = ChatRoomDeviceLeaf.objects.filter(room=call.chat_room, device=device, removed_epoch__isnull=True).first()
    if leaf is None:
        raise NotInEncryptionError()
    return leaf.leaf_index


def _refuse_full(call: CallSession, person: CallParticipant | None) -> None:
    if person is not None and person.admitted_at is not None:
        return
    if call.is_locked:
        raise CallLockedError()
    if call.participants.count() >= rules.MAX_PEOPLE:
        raise ConflictError(f"A call has at most {rules.MAX_PEOPLE} people.")


def join_call(actor: AppUser, call_id: uuid.UUID, origin: Caller, *, now: datetime) -> CallView:
    """Asking again changes nothing. Asking from another device moves the person's place there."""
    with acting_in(actor, call_id, now) as acting:
        call = acting.call
        refuse_switched_off(call.kind)
        device = writing_device(acting.caller, origin.device_id)
        if call.state == CallState.SCHEDULED:
            raise ConflictError("This call has not started.")
        cut_off: list[str] = []
        with acting.caller.elevated():
            _leaf(call, device)
            person = acting.me()
            if person is not None and person.state in rules.SHUT_OUT:
                raise PermissionDeniedError(
                    "You were taken out of this call.", details={"policy_id": "pol.call.shut_out"}
                )
            if not is_watched_over(call) and minors_among([acting.caller.user.pk], now):
                raise PermissionDeniedError(
                    "Two adults have to watch over a call with you. Ask for a conversation where they do.",
                    details={"policy_id": "pol.call.watched_over"},
                )
            is_host = person is not None and person.role == CallRole.HOST
            if not is_host:
                _refuse_full(call, person)
            is_new_place = person is None or person.device_id != device.pk
            if person is None:
                person = CallParticipant(
                    call=call, user=acting.caller.user, joined_at=now, call_role=_role(acting).value
                )
            elif person.is_inside and is_new_place:
                cut_off = [person.identity]
            if is_new_place or not person.is_inside:
                person.device = device
                person.state = _entry(acting, person).value
                person.media_session = ""
                if person.state == ParticipantState.ADMITTED:
                    person.admitted_at = person.admitted_at or now
            person.left_at = None
            person.session_id = origin.session_id
            person.ip_hash = origin.ip_hash
            person.save()
            if cut_off:
                cut_off += settle_call(call, now)
            _open_the_stage(call)
        if is_new_place:
            acting.record("join", role=person.call_role)
        follow_after_commit(call, cut_off)
        return view_of(acting.caller, call_id)


def _open_the_stage(call: CallSession) -> None:
    inside = call.participants.filter(state__in=[state.value for state in rules.INSIDE]).count()
    if inside > rules.STAGE_ABOVE and not call.stage_mode:
        call.stage_mode = True
        call.save_change("stage_mode")


def _check_session(acting: InCall, person: CallParticipant, session_id: uuid.UUID | None) -> None:
    if session_id is None:
        raise AuthRequiredError
    live = UserSession.objects.filter(pk=session_id, user=acting.caller.user, revoked_at__isnull=True).first()
    if live is None or live.expiry_reason(acting.caller.user, acting.now) is not None:
        raise AuthRequiredError
    if person.session_id != live.pk:
        person.session_id = live.pk
        person.save(update_fields=["session_id"])


def _check_keys(call: CallSession) -> None:
    if call.chat_room.heal_required:
        raise MemberRemovalRequiredError()
    if call.chat_room.current_epoch < call.required_min_mls_epoch:
        raise KeysBehindError()


def _check_consent(call: CallSession, person: CallParticipant) -> None:
    if call.recording_status not in {RecordingStatus.STARTING, RecordingStatus.RUNNING}:
        return
    if latest_consents(call).get(person.user_id) != ConsentAction.GRANTED:
        raise ConflictError("This meeting is being recorded. Agree to that first, or stay out.")
    if is_supported(person.user_id):
        raise ConflictError("This meeting is being recorded, so you cannot join it.")


def _next_connection(person: CallParticipant) -> None:
    """Every token stands for a connection of its own, so what a device sends is never keyed the same way twice."""
    if person.tokens.exists():
        person.rejoin_seq += 1
        person.save(update_fields=["rejoin_seq"])


def _note_token(**fields: Any) -> None:
    """The conversation is not held, so its keys can change up to this moment. The database compares them once more."""
    try:
        with transaction.atomic():
            JoinTokenIssue.objects.create(**fields)
    except DatabaseError as error:
        if not refused_by_guard(error):
            raise
        raise KeysBehindError() from None


def _grants_code(permission: Permission) -> str:
    return ".".join(["listen", *permission.sources])


def _refuse_ended(call_id: uuid.UUID) -> None:
    """The call may have ended, and its room closed, just before the room was made for this token."""
    with rls_transaction(SYSTEM_CONTEXT):
        has_ended = CallSession.objects.filter(pk=call_id, ended_at__isnull=False).exists()
    if has_ended:
        follow(call_id)
        raise CallEndedError()


def issue_token(actor: AppUser, call_id: uuid.UUID, origin: Caller, *, now: datetime) -> JoinToken:
    with acting_in(actor, call_id, now, is_shown=False) as acting:
        call = acting.call
        refuse_switched_off(call.kind)
        device = writing_device(acting.caller, origin.device_id)
        with acting.caller.elevated():
            person = acting.me()
            if person is None or not person.is_inside or person.device_id != device.pk:
                raise NotAdmittedError()
            supervises = acting.membership.capacity == Capacity.SUPERVISOR
            if call.state != CallState.LIVE and is_watched_over(call) and not supervises:
                raise NotAdmittedError("The call waits until two vetted adults are watching over it.")
            _check_session(acting, person, origin.session_id)
            _check_keys(call)
            _check_consent(call, person)
            leaf_index = _leaf(call, device)
            _next_connection(person)
            permission = permission_for(call, person)
            jti = uuid.uuid4().hex
            expires = now + rules.TOKEN_LIFE
            _note_token(
                call=call,
                participant=person,
                mls_epoch=call.chat_room.current_epoch,
                rejoin_seq=person.rejoin_seq,
                token_jti_sha256=hashlib.sha256(jti.encode("ascii")).hexdigest(),
                grants_code=_grants_code(permission),
                nbf=now,
                exp=expires,
            )
        claims = {
            "sub": person.identity,
            "jti": jti,
            "nbf": seconds(now),
            "exp": seconds(expires),
            "metadata": f'{{"rejoin_seq":{person.rejoin_seq},"leaf_index":{leaf_index}}}',
            "video": {
                "room": call.media_room_name,
                "roomJoin": True,
                "canPublish": permission.can_publish,
                "canSubscribe": permission.can_subscribe,
                "canPublishSources": list(permission.sources),
                "canPublishData": False,
                "canUpdateOwnMetadata": False,
            },
        }
        room_name, metadata, epoch = call.media_room_name, metadata_of(call), call.chat_room.current_epoch
    # The room exists only while a call uses it, and the media server forgets it when it restarts.
    try:
        server = media_server()
        server.create_room(room_name, metadata, rules.MAX_PEOPLE)
        server.set_metadata(room_name, metadata)
    except MediaServerError:
        raise CallsUnavailableError() from None
    _refuse_ended(call_id)
    return JoinToken(
        url=f"wss://{settings.RTC_HOST}",
        token=sign(claims),
        expires_at=expires,
        epoch=epoch,
        rejoin_seq=person.rejoin_seq,
        leaf_index=leaf_index,
        is_audio_only=settings.CALLS_TURN_AUDIO_ONLY,
    )


def leave_call(actor: AppUser, call_id: uuid.UUID, device_id: uuid.UUID, *, now: datetime) -> None:
    """The device closes its own connection. One that stays open is closed by the watch over calls. A device whose
    person has gone on with another one has nothing left to leave."""
    with acting_in(actor, call_id, now, even_if_ended=True, is_shown=False) as acting:
        with acting.caller.elevated():
            person = acting.me()
            is_here = person is not None and person.state not in {*rules.SHUT_OUT, ParticipantState.LEFT}
            if person is None or not is_here or person.device_id != device_id:
                return
            person.leave(ParticipantState.LEFT, now)
            settle_call(acting.call, now)
        acting.record("leave")
        follow_after_commit(acting.call)


def raise_hand(actor: AppUser, call_id: uuid.UUID, raised: bool, *, now: datetime) -> CallView:
    with acting_in(actor, call_id, now) as acting:
        with acting.caller.elevated():
            person = acting.me()
            if person is None or not person.is_inside:
                raise NotAdmittedError()
            person.hand_raised = raised
            person.save(update_fields=["hand_raised"])
        follow_after_commit(acting.call)
        return view_of(acting.caller, call_id)
