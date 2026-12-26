"""Whether a connection may open, and whether it may stay open. Answers come from the database each time."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from importlib import import_module

from django.conf import settings
from django.contrib.auth import SESSION_KEY

from apps.identity.models import AppUser, UserSession
from apps.identity.services.compartments import chosen_grant
from apps.identity.services.sessions import SESSION_RECORD_KEY, session_key_hash
from apps.messaging.services.chat.access import ChatCaller, reading
from apps.messaging.services.chat.devices import own_device
from apps.messaging.services.chat.messages import EnvelopePage, list_envelopes
from apps.platform.domain.errors import AuthRequiredError, NotFoundError
from apps.platform.services.rls import SYSTEM_CONTEXT, current_active_grant_id, rls_transaction

PAGE = 100


@dataclass(frozen=True, slots=True)
class Credentials:
    session_key: str
    grant_id: uuid.UUID
    device_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class Admission:
    user_id: uuid.UUID
    session_id: uuid.UUID
    device_id: uuid.UUID


def _account(credentials: Credentials, now: datetime) -> tuple[AppUser, UserSession]:
    """Reads the session without touching it: an open connection is no sign of use, so it must not put off the moment
    an idle session ends."""
    stored = import_module(settings.SESSION_ENGINE).SessionStore(credentials.session_key).load()
    with rls_transaction(SYSTEM_CONTEXT):
        user = AppUser.objects.filter(pk=stored.get(SESSION_KEY)).first()
        record = UserSession.objects.filter(session_key_hash=session_key_hash(credentials.session_key)).first()
        if record is None or user is None or stored.get(SESSION_RECORD_KEY) != str(record.pk):
            raise AuthRequiredError
        if (
            record.user_id != user.pk
            or record.revoked_at is not None
            or record.expiry_reason(user, now) is not None
            or user.access_refusal() is not None
            or user.must_enroll_mfa
        ):
            raise AuthRequiredError
    return user, record


@contextmanager
def _admitted(credentials: Credentials, now: datetime) -> Iterator[tuple[ChatCaller, UserSession]]:
    """Asked again with every read. Raises a DomainError when the session, the chosen access or the device is no longer
    good, and never NotFoundError, which stands for a room."""
    user, record = _account(credentials, now)
    token = current_active_grant_id.set(chosen_grant(user, credentials.grant_id))
    try:
        with reading(user, now) as caller:
            caller.decision()
            try:
                own_device(caller, credentials.device_id)
            except NotFoundError:
                raise AuthRequiredError from None
            yield caller, record
    finally:
        current_active_grant_id.reset(token)


def admit(credentials: Credentials, now: datetime) -> Admission:
    with _admitted(credentials, now) as (caller, record):
        return Admission(caller.user.pk, record.pk, credentials.device_id)


def envelopes_after(credentials: Credentials, room_id: uuid.UUID, after_seq: int, now: datetime) -> EnvelopePage:
    """What the connection's owner may read in the room now."""
    with _admitted(credentials, now) as (caller, _):
        return list_envelopes(caller.user, room_id, after_seq=after_seq, limit=PAGE, now=now)


def require_room(credentials: Credentials, room_id: uuid.UUID, now: datetime) -> None:
    """Raises NotFoundError when the chosen access does not open the room, though another of the person's may."""
    with _admitted(credentials, now) as (caller, _):
        caller.membership(room_id)
