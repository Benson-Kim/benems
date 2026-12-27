"""Regular work on chat: noticing access that ended, clearing what is used up, and removing messages past their time."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from django.db import connection
from django.db.models import Exists, OuterRef, Q

from apps.beneficiaries.models import Beneficiary
from apps.messaging.db.envelope_table import MONTHS_AHEAD, TABLE, part_name
from apps.messaging.domain import chat_rules as rules
from apps.messaging.models import (
    ChatAttachment,
    ChatEnvelope,
    ChatReportEvidence,
    ChatRoom,
    ChatRoomParticipant,
    ChatSafeguardingReport,
    ChatWelcome,
)
from apps.messaging.services.chat.access import lock_rooms
from apps.messaging.services.chat.attachments import clear_attachments, discard
from apps.messaging.services.chat.devices import clear_old_packages
from apps.messaging.services.chat.messages import clear_old_welcomes
from apps.messaging.services.chat.removals import is_settled, record_changes, settle
from apps.messaging.services.chat.reports import count_unread
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.db.append_only import RETENTION_PURGE_SETTING
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sweeps import run_each
from apps.retention.models import LegalHold
from apps.retention.services.locks import lock_holds

PURGE_BATCH = 500
logger = logging.getLogger(__name__)


def tend_chat(now: datetime) -> tuple[dict[str, int], int]:
    """What was done, and how much of it failed. Every step gets its turn whatever happens to the others."""
    done: dict[str, int] = {}
    failed = 0

    def settle_all(now: datetime) -> int:
        nonlocal failed
        settled, missed = settle_rooms(now)
        failed += missed
        return settled

    steps: dict[str, Callable[[datetime], int]] = {
        "rooms_settled": settle_all,
        "months_ahead": provide_months,
        "messages_removed": purge_old_messages,
        "used_up_cleared": clear_used_up,
        "reports_nobody_can_handle": count_unread,
    }
    for name, step in steps.items():
        try:
            done[name] = step(now)
        except Exception:
            logger.exception("Chat upkeep failed", extra={"event": "chat_upkeep_failed", "step": name})
            failed += 1
    return done, failed


def settle_rooms(now: datetime) -> tuple[int, int]:
    """Finds rooms with someone in them whose access ended. Returns how many it settled and how many failed. Each room
    is a transaction of its own."""
    with rls_transaction(SYSTEM_CONTEXT):
        room_ids = list(
            ChatRoomParticipant.objects.filter(left_at__isnull=True)
            .order_by("room_id")
            .values_list("room_id", flat=True)
            .distinct()
        )
    settled, failed = run_each(room_ids, lambda room_id: _settle_room(room_id, now))
    return sum(settled), failed


def _settle_room(room_id: uuid.UUID, now: datetime) -> bool:
    with rls_transaction(SYSTEM_CONTEXT):
        if is_settled(ChatRoom.objects.select_related("beneficiary").get(pk=room_id), now):
            return False
        room = lock_rooms(room_id)[room_id]
        record_changes(room, settle(room, now))
        announce_rooms([room_id])
    return True


def provide_months(now: datetime) -> int:
    """Returns how many months after this one can take messages. Without one for the month, nobody can write."""
    if connection.vendor != "postgresql":
        return MONTHS_AHEAD
    try:
        with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
            cursor.execute("SELECT messaging_add_envelope_months(%s)", [MONTHS_AHEAD])
    finally:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_inherits WHERE inhparent = %s::regclass AND inhrelid::regclass::text > %s",
                [TABLE, part_name(now)],
            )
            ahead = int(cursor.fetchone()[0])
        logger.info("Months prepared for messages", extra={"event": "chat_months_ahead", "months": ahead})
    return ahead


def _held(kind: str) -> set[uuid.UUID]:
    return set(
        LegalHold.objects.filter(subject_kind=kind, released_at__isnull=True).values_list("subject_id", flat=True)
    )


def _held_beneficiaries() -> set[uuid.UUID]:
    """A hold covers every record of the same person, whichever of them it names."""
    held = _held("beneficiary")
    kept = {
        merged_into or pk
        for pk, merged_into in Beneficiary.objects.filter(pk__in=held).values_list("pk", "merged_into")
    }
    return held | kept | set(Beneficiary.objects.filter(merged_into__in=kept).values_list("pk", flat=True))


def purge_old_messages(now: datetime) -> int:
    """Removes messages past their time that nobody has to keep. The database checks each one again."""
    removed = 0
    while batch := _purge_batch(now):
        removed += batch
    return removed


def _purge_batch(now: datetime) -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        lock_holds()
        # A day more than the database asks for, so clocks that differ a little never disagree.
        ordinary, long = (now - timedelta(days=days + 1) for days in (rules.ORDINARY_DAYS, rules.LONG_DAYS))
        this_one = {"commit_envelope_id": OuterRef("id"), "commit_envelope_created_at": OuterRef("server_created_at")}
        reported = {
            "reported_envelope_id": OuterRef("id"),
            "reported_envelope_created_at": OuterRef("server_created_at"),
        }
        due = list(
            ChatEnvelope.objects.filter(
                Q(room__beneficiary__isnull=True, server_created_at__lt=ordinary) | Q(server_created_at__lt=long),
                ~Exists(ChatWelcome.objects.filter(**this_one)),
                ~Exists(ChatSafeguardingReport.objects.filter(**reported)),
            )
            .exclude(room__in=_held("chat_room"))
            .exclude(sender_user__in=_held("user"))
            .exclude(room__beneficiary__in=_held_beneficiaries())
            .order_by("server_created_at", "id")
            .values_list("id", "server_created_at", "linked_attachment_ids", "room_id")[:PURGE_BATCH]
        )
        if not due:
            return 0
        files = {file_id for _, _, linked, _ in due for file_id in linked}
        _allow_purge(True)
        try:
            for envelope_id, created_at, _, _ in due:
                ChatEnvelope.objects.filter(id=envelope_id, server_created_at=created_at).delete()
        finally:
            _allow_purge(False)
        _drop_files(files, now)
        # A title says what the messages were about, so it is kept no longer than they are.
        emptied = ChatRoom.objects.filter(pk__in={room_id for *_, room_id in due}).exclude(sealed_title="")
        emptied.filter(~Exists(ChatEnvelope.objects.filter(room=OuterRef("pk")))).update(sealed_title="")
        return len(due)


def _allow_purge(allowed: bool) -> None:
    if connection.vendor == "postgresql" and not connection.needs_rollback:
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config(%s, %s, true)", [RETENTION_PURGE_SETTING, "on" if allowed else "off"])


def _drop_files(file_ids: set[uuid.UUID], now: datetime) -> None:
    kept = set(ChatReportEvidence.objects.filter(attachment__in=file_ids).values_list("attachment_id", flat=True))
    files = ChatAttachment.objects.filter(pk__in=file_ids - kept).order_by("pk").select_for_update()
    for attachment in files:
        # The same file may have been sent again later.
        again = ChatEnvelope.objects.filter(room=attachment.room_id, server_created_at__gte=attachment.created_at)
        if not any(attachment.pk in linked for linked in again.values_list("linked_attachment_ids", flat=True)):
            discard(attachment, now)


def clear_used_up(now: datetime) -> int:
    cleared = 0
    for clear in (clear_old_packages, clear_old_welcomes, clear_attachments):
        with rls_transaction(SYSTEM_CONTEXT):
            cleared += clear(now)
    return cleared
