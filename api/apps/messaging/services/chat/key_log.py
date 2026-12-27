"""Adding to the public log of device keys, and showing it."""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db import connection
from django.db.models import Max

from apps.messaging.domain.chat_rules import KeyEvent
from apps.messaging.domain.errors import InvalidWireError
from apps.messaging.domain.key_log import FIRST_PREVIOUS, LogHead, entry_hash
from apps.messaging.models import ChatDevice, ChatKeyTransparencyEntry
from apps.platform.domain.errors import ConflictError
from apps.platform.services.lock_order import LockRank, assert_lock_rank

_CHAT_KT_CHAIN_LOCK = 7_150_301_010
MAX_ENTRIES = 500


def _lock_log() -> None:
    assert_lock_rank(LockRank.KEY_TRANSPARENCY, "key log")
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_CHAT_KT_CHAIN_LOCK])


def append_entry(event: KeyEvent, device: ChatDevice, now: datetime) -> ChatKeyTransparencyEntry:
    """Call with system rights, after every other lock but the audit event's."""
    _lock_log()
    head = log_head()
    public_key = bytes(device.identity_public_key_p256)
    sequence = head.sequence + 1
    return ChatKeyTransparencyEntry.objects.create(
        sequence=sequence,
        event=event.value,
        user_id=device.user_id,
        device_id=device.pk,
        public_key_hex=public_key.hex(),
        prev_entry_hash=head.entry_hash,
        entry_hash=entry_hash(
            sequence=sequence,
            previous=head.entry_hash,
            event=event,
            user_id=device.user_id,
            device_id=device.pk,
            public_key=public_key,
            created_at=now,
        ),
        created_at=now,
    )


def log_head() -> LogHead:
    last = ChatKeyTransparencyEntry.objects.order_by("-sequence").first()
    return LogHead(last.sequence, bytes(last.entry_hash)) if last else LogHead(0, FIRST_PREVIOUS)


def known_head(given: bytes | None) -> LogHead:
    """The head a device says it saw, once it is sure that this server showed it."""
    try:
        head = LogHead.decode(given or b"")
    except ValueError:
        raise InvalidWireError("The change does not say which key log its sender saw.") from None
    if not ChatKeyTransparencyEntry.objects.filter(sequence=head.sequence, entry_hash=head.entry_hash).exists():
        raise ConflictError("The sender was shown another key log. Compare safety numbers before going on.")
    return head


def last_change_of(device_ids: list[uuid.UUID]) -> int:
    """The sequence of the newest entry about any of these devices."""
    found = ChatKeyTransparencyEntry.objects.filter(device_id__in=device_ids).aggregate(last=Max("sequence"))
    return int(found["last"] or 0)


def entries_after(sequence: int, limit: int) -> list[ChatKeyTransparencyEntry]:
    rows = ChatKeyTransparencyEntry.objects.filter(sequence__gt=sequence).order_by("sequence")
    return list(rows[: min(limit, MAX_ENTRIES)])
