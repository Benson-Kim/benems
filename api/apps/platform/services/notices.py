"""Mails the queued notices that have a text. Everything else stays in the queue."""

from __future__ import annotations

import logging
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.core.mail import EmailMessage, get_connection
from django.db import transaction

from apps.platform.models import OutboxMessage
from apps.platform.services.mail import MailNotSentError, Refusal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger("apps.platform.notices")

# Together below the five minutes between two runs, with room for the message in hand when the time is up.
MAX_MAILS = 100
MAX_SECONDS = 180.0
# Add Refusal.UNCLEAR to repeat a mail that got no answer: it is then never lost, but may arrive twice.
TRY_AGAIN_ON = frozenset({Refusal.FOR_NOW})
RETRY_AFTER = tuple(timedelta(minutes=minutes) for minutes in (5, 15, 60, 240))

Status = OutboxMessage.Status
# The mail to send, or None when the notice no longer applies.
Compose = Callable[[Mapping[str, Any], datetime], EmailMessage | None]


@dataclass(frozen=True, slots=True)
class _Kind:
    compose: Compose
    lifetime: timedelta | None


_kinds: dict[str, _Kind] = {}


def register_notice(event_type: str, compose: Compose, *, lifetime: timedelta | None = None) -> None:
    """``compose`` runs as the system, just before sending. It checks again whether the notice still applies.
    A notice older than ``lifetime`` is closed without sending."""
    _kinds[event_type] = _Kind(compose, lifetime)


@dataclass(frozen=True, slots=True)
class _InHand:
    message_id: uuid.UUID
    # Kept only here while the mail is on its way, for a refusal that allows another try.
    payload: dict[str, Any]
    mail: EmailMessage


def _report(message: OutboxMessage, reason: str) -> None:
    """Names the row and its kind, never the person or the link."""
    logger.error(
        "A notice was not delivered",
        extra={
            "event": "notice_not_delivered",
            "message_id": str(message.pk),
            "kind": message.event_type,
            "state": message.status,
            "reason": reason,
        },
    )


def _refused_for_now(message: OutboxMessage, payload: dict[str, Any], reason: str, now: datetime) -> str:
    if message.attempts <= len(RETRY_AFTER):
        message.try_again(now + RETRY_AFTER[message.attempts - 1], payload)
    else:
        message.mark_failed()
        _report(message, reason)
    return str(message.status)


def _compose(message: OutboxMessage, now: datetime) -> EmailMessage | None:
    kind = _kinds[message.event_type]
    if kind.lifetime is not None and now - message.created_at > kind.lifetime:
        return None
    return kind.compose(message.payload, now)


def _take_next(now: datetime) -> _InHand | str | None:
    """The next mail, the state of a notice that needs none, or None when nothing is due."""
    with rls_transaction(SYSTEM_CONTEXT):
        message = (
            OutboxMessage.objects.select_for_update(skip_locked=True)
            .filter(event_type__in=list(_kinds), status=Status.PENDING, available_at__lte=now)
            .order_by("available_at", "id")
            .first()
        )
        if message is None:
            return None
        payload = dict(message.payload)
        try:
            with transaction.atomic():
                mail = _compose(message, now)
        except Exception as exc:
            message.attempts += 1
            return _refused_for_now(message, payload, type(exc).__name__, now)
        if mail is None:
            message.close()
            return str(message.status)
        message.hand_over()
        return _InHand(message.pk, payload, mail)


def _send(mail: EmailMessage) -> tuple[Refusal | None, str]:
    try:
        mail.connection = get_connection(fail_silently=False, single_attempt=True)
        mail.send()
    except MailNotSentError as exc:
        return exc.refusal, str(exc)
    except Exception as exc:
        return Refusal.UNCLEAR, type(exc).__name__
    return None, ""


def _settle(in_hand: _InHand, refusal: Refusal | None, reason: str, now: datetime) -> str:
    with rls_transaction(SYSTEM_CONTEXT):
        message = OutboxMessage.objects.select_for_update().get(pk=in_hand.message_id)
        if refusal is None:
            message.mark_sent(now)
        elif message.payload.get("erased"):
            # The person was erased while the mail was on its way, so nothing about them is written back.
            message.mark_failed()
        elif refusal in TRY_AGAIN_ON:
            return _refused_for_now(message, in_hand.payload, reason, now)
        else:
            if refusal is Refusal.FOR_GOOD:
                message.mark_failed()
            _report(message, reason)
        return str(message.status)


def send_due_notices(*, now: datetime, clock: Callable[[], float] = time.monotonic) -> dict[str, int]:
    """Oldest first, each in its own transaction. Two runs at once never take the same notice."""
    done: Counter[str] = Counter({str(status): 0 for status in Status})
    mailed, started = 0, clock()
    while mailed < MAX_MAILS and clock() - started < MAX_SECONDS:
        taken = _take_next(now)
        if taken is None:
            break
        if isinstance(taken, str):
            done[taken] += 1
            continue
        refusal, reason = _send(taken.mail)
        done[_settle(taken, refusal, reason, now)] += 1
        mailed += 1
        if refusal in (Refusal.FOR_NOW, Refusal.UNCLEAR):
            # The provider wants a pause or does not answer. What it is not given now is not lost with it.
            break
    return dict(done)
