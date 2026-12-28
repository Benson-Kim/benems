"""Calls. Each write either names its own id or sets something to a stated value, so repeating it does no harm."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.http import HttpRequest, HttpResponse, HttpResponseBase, JsonResponse
from django.utils import timezone

from apps.calls.api import schemas as s
from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import (
    CallRole,
    CallState,
    ConsentAction,
    EncryptionMode,
    EndedReason,
    ParticipantState,
    RecordingStatus,
)
from apps.calls.models import CallParticipant, CallSession
from apps.calls.services import calls, joining, moderation, recording
from apps.calls.services.calls import CallView
from apps.calls.services.joining import Caller
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import RateLimit, reads
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.identity.services.sessions import find_session
from apps.messaging.api.chat_views import HOUR, acts, shows
from apps.platform.http.etag import if_match, require_if_match, with_etag
from apps.platform.services.ratelimit import extract_client_ip, hash_ip

TAG = "Calls"
CHANGE = RateLimit("call-change", 600, HOUR)
DENIED = (400, 403, 404, 409, 429)


def _origin(request: HttpRequest, device_id: uuid.UUID) -> Caller:
    key = request.session.session_key
    session = find_session(key) if key else None
    return Caller(device_id, session.pk if session else None, hash_ip(extract_client_ip(request)))


def _person(view: CallView, person: CallParticipant) -> s.CallPersonResponse:
    return s.CallPersonResponse(
        id=person.pk,
        user_id=person.user_id,
        name=view.names.get(person.user_id, ""),
        device_id=person.device_id,
        leaf_index=view.leaves.get(person.device_id),
        role=CallRole(person.call_role),
        state=ParticipantState(person.state),
        hand_raised=person.hand_raised,
        is_muted_by_host=person.is_muted_by_host,
        is_on_stage=person.is_on_stage,
        joined_at=person.joined_at,
    )


def _summary(call: CallSession, topic: str) -> s.CallSummary:
    return s.CallSummary(
        id=call.pk,
        room_id=call.chat_room_id,
        kind=call.kind,
        state=CallState(call.state),
        topic=topic,
        created_by=call.created_by_id,
        scheduled_for=call.scheduled_for,
        started_at=call.started_at,
        is_recorded=call.encryption_mode == EncryptionMode.RECORDED,
    )


def _recording(view: CallView) -> s.CallRecording | None:
    if view.call.encryption_mode != EncryptionMode.RECORDED:
        return None
    connected = [person.user_id for person in view.people if person.state == ParticipantState.CONNECTED]
    return s.CallRecording(
        status=RecordingStatus(view.call.recording_status),
        officers_agreed=view.officers_agreed,
        officers_needed=rules.RECORDING_OFFICERS,
        own_answer=view.consents.get(view.me.user_id) if view.me else None,
        waiting_for=sum(view.consents.get(user_id) != ConsentAction.GRANTED for user_id in connected),
    )


def _call(view: CallView, status: int = 200) -> JsonResponse:
    call = view.call
    body = s.CallResponse(
        **dict(_summary(call, view.topic)),
        version=call.version,
        encryption_mode=EncryptionMode(call.encryption_mode),
        is_locked=call.is_locked,
        waiting_room_enabled=call.waiting_room_enabled,
        camera_allowed=call.camera_allowed,
        screen_share_allowed=call.screen_share_allowed,
        stage_mode=call.stage_mode,
        required_min_mls_epoch=call.required_min_mls_epoch,
        paused_until=call.safeguarding_grace_deadline_at,
        ended_at=call.ended_at,
        ended_reason=EndedReason(call.ended_reason) if call.ended_reason else None,
        me=_person(view, view.me) if view.me else None,
        people=[_person(view, person) for person in view.people],
        recording=_recording(view),
    )
    return with_etag(respond(body, status), call.version)


def _nothing() -> HttpResponseBase:
    return HttpResponse(status=204)


def _now() -> datetime:
    return timezone.now()


@shows(EndpointSpec("listCalls", "Calls that are open or planned", TAG, s.CallList, query=s.CallQuery, errors=(404,)))
def list_calls(request: HttpRequest) -> JsonResponse:
    query, user, now = parse_query(request, s.CallQuery), current_user(request), _now()
    found = calls.list_calls(user, now=now, room_id=query.room_id)
    takes_calls = query.room_id is None or calls.can_open_in(user, query.room_id, now=now)
    return respond(s.CallList(items=[_summary(view.call, view.topic) for view in found], takes_calls=takes_calls))


@acts(
    EndpointSpec(
        "startCall",
        "Start or plan a call in a conversation",
        TAG,
        s.CallResponse,
        status=201,
        request=s.CallCreate,
        errors=(*DENIED, 503),
    ),
    RateLimit("call-start", 60, HOUR),
    action=Action.CALL_START,
)
def create_call(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.CallCreate)
    new = calls.NewCall(
        call_id=body.id,
        room_id=body.room_id,
        device_id=body.device_id,
        kind=body.kind,
        topic=body.topic,
        scheduled_for=body.scheduled_for,
        waiting_room=body.waiting_room,
        is_recorded=body.recorded,
    )
    return _call(calls.open_call(current_user(request), new, now=_now()), 201)


@reads(
    Action.CHAT_USE,
    EndpointSpec("getCall", "One call and who is in it", TAG, s.CallResponse, errors=(403, 404)),
    etag=True,
    sensitive=False,
)
def read_call(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    return _call(calls.get_call(current_user(request), call_id, now=_now()))


@acts(
    EndpointSpec(
        "changeCall",
        "Change how a call runs",
        TAG,
        s.CallResponse,
        request=s.CallChanges,
        errors=(*DENIED, 412, 428),
    ),
    CHANGE,
)
@require_if_match
def change_call(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.CallChanges)
    changes: dict[str, bool] = body.model_dump(exclude_unset=True)
    return _call(calls.change_call(current_user(request), call_id, changes, if_match(request), now=_now()))


@acts(
    EndpointSpec("startPlannedCall", "Start a planned call", TAG, s.CallResponse, request=EmptyRequest, errors=DENIED),
    CHANGE,
)
def start_call(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _call(calls.start_scheduled(current_user(request), call_id, now=_now()))


@acts(
    EndpointSpec("joinCall", "Ask to come into a call", TAG, s.CallResponse, request=s.CallDevice, errors=DENIED),
    CHANGE,
)
def join_call(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.CallDevice)
    return _call(joining.join_call(current_user(request), call_id, _origin(request, body.device_id), now=_now()))


@acts(
    EndpointSpec(
        "createCallToken",
        "A token that opens the media server for less than a minute",
        TAG,
        s.JoinTokenResponse,
        status=201,
        request=s.CallDevice,
        errors=(*DENIED, 503),
    ),
    RateLimit("call-token", 600, HOUR),
)
def create_token(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.CallDevice)
    token = joining.issue_token(current_user(request), call_id, _origin(request, body.device_id), now=_now())
    return respond(
        s.JoinTokenResponse(
            url=token.url,
            token=token.token,
            expires_at=token.expires_at,
            epoch=token.epoch,
            rejoin_seq=token.rejoin_seq,
            leaf_index=token.leaf_index,
            is_audio_only=token.is_audio_only,
        ),
        201,
    )


@acts(
    EndpointSpec("leaveCall", "Leave a call", TAG, None, status=204, request=s.CallDevice, errors=(403, 404, 429)),
    CHANGE,
)
def leave_call(request: HttpRequest, call_id: uuid.UUID) -> HttpResponseBase:
    body = parse_body(request, s.CallDevice)
    joining.leave_call(current_user(request), call_id, body.device_id, now=_now())
    return _nothing()


@acts(
    EndpointSpec("endCall", "End a call for everyone", TAG, None, status=204, request=EmptyRequest, errors=DENIED),
    CHANGE,
)
def end_call(request: HttpRequest, call_id: uuid.UUID) -> HttpResponseBase:
    parse_body(request, EmptyRequest)
    calls.end_for_all(current_user(request), call_id, now=_now())
    return _nothing()


@acts(
    EndpointSpec("raiseCallHand", "Raise or lower your hand", TAG, s.CallResponse, request=s.CallHand, errors=DENIED),
    CHANGE,
)
def raise_hand(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.CallHand)
    return _call(joining.raise_hand(current_user(request), call_id, body.raised, now=_now()))


@acts(
    EndpointSpec(
        "muteEveryoneInCall",
        "Mute everyone but the hosts",
        TAG,
        s.CallResponse,
        request=EmptyRequest,
        errors=DENIED,
    ),
    CHANGE,
)
def mute_all(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _call(moderation.mute_all(current_user(request), call_id, now=_now()))


@acts(
    EndpointSpec(
        "admitCallParticipant",
        "Let someone in who waits",
        TAG,
        s.CallResponse,
        request=EmptyRequest,
        errors=DENIED,
    ),
    CHANGE,
)
def admit(request: HttpRequest, call_id: uuid.UUID, participant_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _call(moderation.admit(current_user(request), call_id, participant_id, now=_now()))


@acts(
    EndpointSpec(
        "changeCallParticipant",
        "Mute someone, let them speak or make them a co-host",
        TAG,
        s.CallResponse,
        request=s.CallPersonChanges,
        errors=DENIED,
    ),
    CHANGE,
)
def change_participant(request: HttpRequest, call_id: uuid.UUID, participant_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.CallPersonChanges)
    [(name, value)] = body.model_dump(exclude_unset=True).items()
    change = {
        "is_muted_by_host": moderation.set_muted,
        "is_on_stage": moderation.set_on_stage,
        "is_co_host": moderation.set_co_host,
    }[name]
    return _call(change(current_user(request), call_id, participant_id, value, now=_now()))


@acts(
    EndpointSpec(
        "kickCallParticipant",
        "Take someone out for the rest of the call",
        TAG,
        s.CallResponse,
        request=EmptyRequest,
        errors=DENIED,
    ),
    CHANGE,
)
def kick(request: HttpRequest, call_id: uuid.UUID, participant_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _call(moderation.kick(current_user(request), call_id, participant_id, now=_now()))


@acts(
    EndpointSpec(
        "agreeToCallRecording",
        "Agree, as an officer of the board, that a meeting may be recorded",
        TAG,
        s.CallResponse,
        request=EmptyRequest,
        errors=DENIED,
    ),
    CHANGE,
    action=Action.CALL_RECORD,
    step_up=True,
)
def agree_to_recording(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return _call(recording.agree_as_officer(current_user(request), call_id, now=_now()))


@acts(
    EndpointSpec(
        "answerCallRecording",
        "Agree to be recorded, or take that back",
        TAG,
        s.CallResponse,
        request=s.CallConsentRequest,
        errors=DENIED,
    ),
    CHANGE,
)
def answer_recording(request: HttpRequest, call_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.CallConsentRequest)
    view = recording.answer(
        current_user(request),
        call_id,
        body.action,
        body.policy_version_code,
        body.client_attestation_sha256,
        now=_now(),
    )
    return _call(view)
