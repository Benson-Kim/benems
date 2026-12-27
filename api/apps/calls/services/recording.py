"""Recording a board meeting: off unless the server allows it, two officers agree and everyone in the meeting does.

The media server can hear a recorded meeting, so it is never one with a minor or anyone else we support in it.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timedelta
from functools import partial

from django.conf import settings
from django.db import transaction

from apps.beneficiaries.models import Beneficiary
from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import ConsentAction, EncryptionMode, MeetingKind, ParticipantState, RecordingStatus
from apps.calls.models import CallSession, RecordingActivation, RecordingConsent
from apps.calls.services.access import InCall, acting_in, lock_call
from apps.calls.services.calls import CallView, latest_consents, view_of
from apps.calls.services.media_server import MediaServerError, media_server
from apps.filestore.models import DiscardedObject
from apps.filestore.storage import Area, ObjectMissingError, StorageError, new_key, object_storage, read_chunks
from apps.identity.domain.policy import Action, ScopeRef
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.custody import require_independent, require_settled
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import Office
from apps.workspaces.models import CommitteeMembership

logger = logging.getLogger(__name__)
OFFICERS = (Office.CHAIR, Office.SECRETARY, Office.TREASURER)
# A recording that was stopped may still be on its way to storage.
_LATE_WRITE = timedelta(hours=1)
_GIVE_UP_LOOKING = timedelta(hours=24)
_BATCH = 20
RUNNING = {RecordingStatus.STARTING, RecordingStatus.RUNNING}


def _require_recordable(call: CallSession) -> None:
    if (
        not settings.ENABLE_GOVERNANCE_RECORDING
        or call.kind != MeetingKind.BOARD
        or call.encryption_mode != EncryptionMode.RECORDED
    ):
        raise ConflictError("This call is not recorded.")


def _check_officer(acting: InCall) -> None:
    acting.caller.decision(Action.CALL_RECORD)
    holds_office = CommitteeMembership.objects.filter(
        workspace=acting.call.scope_id,
        user=acting.caller.user,
        ended_at__isnull=True,
        office__in=[office.value for office in OFFICERS],
    )
    if not holds_office.exists():
        raise PermissionDeniedError(
            "Only an officer of the board can agree to its recording.", details={"policy_id": "pol.call.record.v1"}
        )


def agree_as_officer(actor: AppUser, call_id: uuid.UUID, *, now: datetime) -> CallView:
    """Recording needs two officers who have both held their role for a week."""
    with acting_in(actor, call_id, now) as acting:
        call = acting.call
        with acting.caller.elevated():
            _require_recordable(call)
            _check_officer(acting)
            first = call.activations.select_related("officer").order_by("created_at").first()
            if first is not None and first.officer_id == actor.pk:
                return view_of(acting.caller, call_id)
            board = ScopeRef(ScopeType.COMMITTEE, call.scope_id)
            if first is None:
                require_settled(acting.caller.user, Action.CALL_RECORD, now=now, scope=board)
            else:
                require_independent(
                    acting.caller.user, Action.CALL_RECORD, first.officer, Action.CALL_RECORD, now=now, scope=board
                )
            RecordingActivation.objects.get_or_create(
                call=call, officer=acting.caller.user, defaults={"created_at": now}
            )
            start_if_agreed(call)
        acting.record("agree_to_recording")
        announce_rooms([call.chat_room_id])
        return view_of(acting.caller, call_id)


def answer(
    actor: AppUser, call_id: uuid.UUID, action: ConsentAction, policy: str, attestation: str, *, now: datetime
) -> CallView:
    """Whoever takes their consent back ends the recording for everyone, and what was recorded goes."""
    with acting_in(actor, call_id, now, even_if_ended=True) as acting:
        call = acting.call
        with acting.caller.elevated():
            _require_recordable(call)
            if acting.me() is None:
                raise ConflictError("Join the meeting first.")
            RecordingConsent.objects.create(
                call=call,
                user=acting.caller.user,
                consent_action=action.value,
                policy_version_code=policy,
                client_attestation_sha256=attestation,
                created_at=now,
            )
            if action == ConsentAction.WITHDRAWN:
                discard_recording(call, now)
            else:
                start_if_agreed(call)
        acting.record("answer_recording", granted=action == ConsentAction.GRANTED)
        announce_rooms([call.chat_room_id])
        return view_of(acting.caller, call_id)


def is_supported(user_id: uuid.UUID) -> bool:
    """Whether someone is a person we support, whom no recording may hold."""
    return Beneficiary.objects.filter(user=user_id).exists()


def everyone_agreed(call: CallSession) -> bool:
    connected = set(call.participants.filter(state=ParticipantState.CONNECTED.value).values_list("user_id", flat=True))
    answers = latest_consents(call)
    return bool(connected) and all(answers.get(user_id) == ConsentAction.GRANTED for user_id in connected)


def _has_supported_people(call: CallSession) -> bool:
    return Beneficiary.objects.filter(user__in=call.participants.values("user")).exists()


def start_if_agreed(call: CallSession) -> None:
    """Call holding the call. Asked after each agreement and whenever someone connects."""
    if (
        not settings.ENABLE_GOVERNANCE_RECORDING
        or call.encryption_mode != EncryptionMode.RECORDED
        or call.recording_status != RecordingStatus.OFF
        or not call.is_active
        or call.activations.count() < rules.RECORDING_OFFICERS
        or not everyone_agreed(call)
        or _has_supported_people(call)
    ):
        return
    call.recording_status = RecordingStatus.STARTING.value
    call.recording_storage_key = new_key(Area.CALL_RECORDINGS)
    call.save_change("recording_status", "recording_storage_key")
    transaction.on_commit(partial(_start, call.pk), robust=True)


def _start(call_id: uuid.UUID) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        call = CallSession.objects.get(pk=call_id)
    if call.recording_status != RecordingStatus.STARTING:
        return
    try:
        job = media_server().start_recording(call.livekit_room_name, call.recording_storage_key)
    except MediaServerError:
        logger.warning("A recording did not start", extra={"event": "recording_not_started"})
        job = ""
    with rls_transaction(SYSTEM_CONTEXT):
        current = lock_call(call_id)
        if current is None:
            return
        is_wanted = current.recording_status == RecordingStatus.STARTING
        if job:
            current.recording_status = (RecordingStatus.RUNNING if is_wanted else RecordingStatus.STOPPED).value
            current.recording_job_id = job
            current.save_change("recording_status", "recording_job_id")
            announce_rooms([current.chat_room_id])
        elif is_wanted:
            current.recording_status = RecordingStatus.OFF.value
            current.recording_storage_key = ""
            current.save_change("recording_status", "recording_storage_key")
    # Someone took their consent back, or the call ended, before the media server answered.
    if job and not is_wanted:
        _stop(call_id, job)


def _stop(call_id: uuid.UUID, job: str) -> None:
    """The name of the recording is kept until it has stopped, so that the watch over calls asks again."""
    try:
        media_server().stop_recording(job)
    except MediaServerError:
        logger.error("A recording could not be stopped", extra={"event": "recording_not_stopped"})
        return
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(call_id)
        if call is not None and call.recording_job_id == job:
            call.recording_job_id = ""
            call.save_change("recording_job_id")


def close_recording(call: CallSession) -> None:
    """Call holding the call. What was recorded so far stays."""
    if call.recording_status not in RUNNING:
        return
    call.recording_status = RecordingStatus.STOPPED.value
    call.save_change("recording_status")
    if call.recording_job_id:
        transaction.on_commit(partial(_stop, call.pk, call.recording_job_id), robust=True)


def discard_recording(call: CallSession, now: datetime) -> None:
    """The sweep of stored files keeps one that is under a legal hold."""
    close_recording(call)
    if not call.recording_storage_key:
        return
    DiscardedObject.add(call.recording_storage_key, now + _LATE_WRITE, record_id=call.pk, scope_id=call.scope_id)
    call.recording_storage_key = ""
    call.recording_sha256 = ""
    call.save_change("recording_storage_key", "recording_sha256")


def stop_unless_agreed(call: CallSession, now: datetime) -> None:
    """Someone is connected who did not agree or must not be recorded. Call holding the call."""
    if call.recording_status in RUNNING and (not everyone_agreed(call) or _has_supported_people(call)):
        discard_recording(call, now)
    elif call.recording_status not in RUNNING and call.recording_job_id:
        transaction.on_commit(partial(_stop, call.pk, call.recording_job_id), robust=True)


def _digest(key: str) -> str:
    digest = hashlib.sha256()
    with object_storage().open(key) as stream:
        for chunk in read_chunks(stream):
            digest.update(chunk)
    return digest.hexdigest()


def finish_recordings(now: datetime) -> int:
    """Notes what each finished recording holds, and removes those whose time to be kept is over."""
    with rls_transaction(SYSTEM_CONTEXT):
        kept = CallSession.objects.exclude(recording_storage_key="").filter(ended_at__isnull=False)
        new = list(
            kept.filter(recording_sha256="").order_by("ended_at").values_list("pk", "recording_storage_key")[:_BATCH]
        )
        old = list(kept.filter(ended_at__lte=now - rules.RECORDING_KEPT).values_list("pk", flat=True)[:_BATCH])
    for call_id, key in new:
        _note_digest(call_id, key, now)
    for call_id in old:
        with rls_transaction(SYSTEM_CONTEXT):
            call = lock_call(call_id)
            if call is not None:
                discard_recording(call, now)
    return len(old)


def _note_digest(call_id: uuid.UUID, key: str, now: datetime) -> None:
    try:
        found = _digest(key)
    except ObjectMissingError:
        found = ""
    except StorageError:
        return
    with rls_transaction(SYSTEM_CONTEXT):
        call = lock_call(call_id)
        if call is None or call.recording_storage_key != key:
            return
        if found:
            call.recording_sha256 = found
            call.save_change("recording_sha256")
        elif call.ended_at is not None and call.ended_at <= now - _GIVE_UP_LOOKING:
            logger.error("A recording never arrived", extra={"event": "recording_missing"})
            discard_recording(call, now)
