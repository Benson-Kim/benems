"""Regular work on chat: noticing access that ended, clearing what is used up, and removing messages past their time."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from django.db import connection
from django.db.models import Exists, OuterRef, Q

from apps.beneficiaries.models import Beneficiary
from apps.messaging.db.envelope_table import MONTHS_AHEAD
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
from apps.messaging.services.chat.removals import entitled_people, settle
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.db.append_only import RETENTION_PURGE_SETTING
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import LegalHold
from apps.retention.services.locks import lock_holds

PURGE_BATCH = 500


def settle_rooms(now: datetime) -> int:
    """Finds rooms with someone in them whose access ended. Each room is a transaction of its own."""
    settled = 0
    with rls_transaction(SYSTEM_CONTEXT):
        room_ids = list(
            ChatRoomParticipant.objects.filter(left_at__isnull=True)
            .order_by("room_id")
            .values_list("room_id", flat=True)
            .distinct()
        )
    for room_id in room_ids:
        with rls_transaction(SYSTEM_CONTEXT):
            room = ChatRoom.objects.select_related("beneficiary").get(pk=room_id)
            members = list(room.participants.filter(left_at__isnull=True))
            if len(entitled_people(room, members, now)) == len(members) and not room.is_frozen_pending_supervisor:
                continue
            settle(lock_rooms(room_id)[room_id], now)
            announce_rooms([room_id])
            settled += 1
    return settled


def provide_months(now: datetime) -> None:
    if connection.vendor == "postgresql":
        with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
            cursor.execute("SELECT messaging_add_envelope_months(%s)", [MONTHS_AHEAD])


def _held(kind: str) -> set[uuid.UUID]:
    return set(
        LegalHold.objects.filter(subject_kind=kind, released_at__isnull=True).values_list("subject_id", flat=True)
    )


def _held_beneficiaries() -> set[uuid.UUID]:
    """A hold covers every record of the same person, whichever of them it names."""
    held = _held("beneficiary")
    joined = Beneficiary.objects.filter(Q(pk__in=held) | Q(merged_into__in=held), merged_into__isnull=False)
    return held.union(*joined.values_list("pk", "merged_into_id"))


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
            .values_list("id", "server_created_at", "linked_attachment_ids")[:PURGE_BATCH]
        )
        if not due:
            return 0
        files = {file_id for _, _, linked in due for file_id in linked}
        _allow_purge(True)
        try:
            for envelope_id, created_at, _ in due:
                ChatEnvelope.objects.filter(id=envelope_id, server_created_at=created_at).delete()
        finally:
            _allow_purge(False)
        _drop_files(files, now)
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


def clear_used_up(now: datetime) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        clear_old_packages(now)
    with rls_transaction(SYSTEM_CONTEXT):
        clear_old_welcomes(now)
    with rls_transaction(SYSTEM_CONTEXT):
        clear_attachments(now)
