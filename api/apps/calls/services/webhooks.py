"""What the media server tells this server. Each message is signed, covers its own body, is fresh and counts once."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import CallState, ParticipantState
from apps.calls.models import SUBJECT, CallParticipant, CallSession, WebhookReceipt
from apps.calls.services.access import lock_call
from apps.calls.services.enforcement import follow_after_commit
from apps.calls.services.recording import start_if_agreed, stop_unless_agreed
from apps.calls.services.settling import settle_call
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

# The media server signs for five minutes whatever we ask, so freshness is counted from when it signed.
MAX_LIFE = 300
MAX_AGE = 30
MAX_BODY = 256 * 1024
_EVENT = re.compile(r"[a-z][a-z_]{2,40}")
_ID = re.compile(r"[A-Za-z0-9_-]{4,64}")


class UntrustedError(Exception):
    """The message is not one from the media server that counts now."""


@dataclass(frozen=True, slots=True)
class Told:
    webhook_id: str
    event: str
    room: str
    room_sid: str
    identity: str
    media_session: str


def _unpad(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def _claims(token: str) -> dict[str, Any]:
    try:
        head, body, mark = token.split(".")
        expected = hmac.new(
            settings.MEDIA_API_SECRET.encode("utf-8"), f"{head}.{body}".encode("ascii"), hashlib.sha256
        ).digest()
        if not settings.MEDIA_API_SECRET or not hmac.compare_digest(expected, _unpad(mark)):
            raise UntrustedError("signature")
        header, claims = json.loads(_unpad(head)), json.loads(_unpad(body))
    except (ValueError, binascii.Error, UnicodeEncodeError):
        raise UntrustedError("token") from None
    if not isinstance(header, dict) or header.get("alg") != "HS256" or not isinstance(claims, dict):
        raise UntrustedError("token")
    return claims


def verify(token: str, body: bytes, now: datetime) -> None:
    claims = _claims(token.removeprefix("Bearer ").strip())
    if claims.get("iss") != settings.MEDIA_API_KEY:
        raise UntrustedError("issuer")
    issued, expires, at = claims.get("iat", claims.get("nbf")), claims.get("exp"), now.timestamp()
    if type(issued) is not int or type(expires) is not int:
        raise UntrustedError("times")
    if not 0 < expires - issued <= MAX_LIFE or abs(at - issued) > MAX_AGE or at >= expires:
        raise UntrustedError("stale")
    digest = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")
    if not hmac.compare_digest(digest.encode("ascii"), str(claims.get("sha256", "")).encode("utf-8")):
        raise UntrustedError("body")


def read(body: bytes) -> Told:
    """Takes the few fields this server uses, and refuses anything that is not shaped like them."""
    try:
        said = json.loads(body)
        room, person = said.get("room") or {}, said.get("participant") or {}
        told = Told(
            webhook_id=str(said["id"]),
            event=str(said["event"]),
            room=str(room.get("name", "")),
            room_sid=str(room.get("sid", "")),
            identity=str(person.get("identity", "")),
            media_session=str(person.get("sid", ""))[:64],
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        raise UntrustedError("shape") from None
    if not _ID.fullmatch(told.webhook_id) or not _EVENT.fullmatch(told.event):
        raise UntrustedError("shape")
    return told


def _hex(value: str | bytes) -> str:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(raw).hexdigest()


def receive(token: str, body: bytes, *, now: datetime) -> bool:
    """False for a message that was already acted on. A failure leaves no receipt, so the media server's own next try
    counts."""
    verify(token, body, now)
    told = read(body)
    with rls_transaction(SYSTEM_CONTEXT):
        try:
            with transaction.atomic():
                WebhookReceipt.objects.create(
                    webhook_id=told.webhook_id,
                    event_type_code=told.event,
                    room_sid_sha256=_hex(told.room_sid) if told.room_sid else "",
                    payload_sha256=_hex(body),
                    received_at=now,
                )
        except IntegrityError:
            return False
        _act_on(told, now)
    return True


def _find(call: CallSession, identity: str) -> CallParticipant | None:
    user_id, _, device_id = identity.partition(":")
    try:
        ids = uuid.UUID(user_id), uuid.UUID(device_id)
    except ValueError:
        return None
    return call.participants.filter(user=ids[0], device=ids[1]).first()


def _act_on(told: Told, now: datetime) -> None:
    call_id = CallSession.objects.filter(livekit_room_name=told.room).values_list("pk", flat=True).first()
    if call_id is None:
        return
    call = lock_call(call_id)
    if call is None:
        return
    acts: Mapping[str, Any] = {
        "participant_joined": _joined,
        "participant_left": _left,
        "participant_connection_aborted": _left,
        "track_published": _published,
    }
    act = acts.get(told.event)
    if act is not None:
        act(call, told, now)


def _joined(call: CallSession, told: Told, now: datetime) -> None:
    person = _find(call, told.identity)
    if person is None or not person.is_inside or not call.is_active:
        if person is not None and person.state in rules.SHUT_OUT:
            record_audit_event(
                action="calls.kicked_reconnect_blocked",
                resource_type=SUBJECT,
                resource_id=str(call.pk),
                outcome="denied",
                actor_id=person.user_id,
                actor_role="",
                metadata={"state": person.state},
            )
        follow_after_commit(call, [told.identity])
        return
    if told.media_session == person.ended_media_session:
        return
    person.connect(told.media_session, now)
    note_presence(call, now)
    cut_off = settle_call(call, now)
    if call.is_active:
        stop_unless_agreed(call, now)
        start_if_agreed(call)
    follow_after_commit(call, cut_off)


def _left(call: CallSession, told: Told, now: datetime) -> None:
    person = _find(call, told.identity)
    if person is None or person.state != ParticipantState.CONNECTED or person.media_session != told.media_session:
        return
    person.lose_connection(now)
    note_presence(call, now)
    follow_after_commit(call, settle_call(call, now))


def _published(call: CallSession, told: Told, now: datetime) -> None:
    """The media server is brought into line, which silences what must not be heard now."""
    if call.state != CallState.LIVE:
        follow_after_commit(call)


def note_presence(call: CallSession, now: datetime) -> None:
    """Remembers since when nobody is connected. Call holding the call."""
    is_empty = not call.participants.filter(state=ParticipantState.CONNECTED.value).exists()
    if is_empty and call.empty_since is None:
        call.empty_since = now
        call.save_change("empty_since")
    elif not is_empty and call.empty_since is not None:
        call.empty_since = None
        call.save_change("empty_since")
