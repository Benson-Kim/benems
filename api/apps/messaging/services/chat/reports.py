"""Raising a concern about a conversation, and what custodians do with it.

A report shows one message. The reporter's device reveals its text and one-time key, and the server works out both
proofs again: the sender's, and its own over who sent it, from where and when. A concern without that proof is taken in
as well, and says so.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from django.db import connection
from django.db.models import Exists, OuterRef, Q, QuerySet

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND as BENEFICIARY
from apps.identity.domain.policy import RULES, Action, Actor, evaluate_policy
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import grant_facts, require_current
from apps.identity.services.compartments import bound_compartment
from apps.identity.services.locking import hold_accounts
from apps.messaging.domain.chat_rules import EnvelopeKind, ReportKind, ReportStatus
from apps.messaging.domain.errors import FrankingMismatchError
from apps.messaging.domain.franking import RevealedPayload, Stamp, commitment, same
from apps.messaging.models import (
    ChatEnvelope,
    ChatReportEvidence,
    ChatRoom,
    ChatRoomParticipant,
    ChatSafeguardingReport,
)
from apps.messaging.services.chat.access import ChatCaller, reading, safeguarding_context, writing
from apps.messaging.services.chat.franking_keys import key_numbered
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.retention.services.legal_holds import hold_for_case, lock_for_case
from apps.retention.services.subject_keys import SubjectTextSealer

logger = logging.getLogger(__name__)
REPORT = "safeguarding_report"
CHAT_ROOM = "chat_room"
_REPORTS = Keyset("chat-reports", ("-created_at", "-id"))
_sealer = SubjectTextSealer()


@dataclass(frozen=True, slots=True)
class RevealedMessage:
    envelope_id: uuid.UUID
    franking_key: bytes
    payload: RevealedPayload


@dataclass(frozen=True, slots=True)
class NewReport:
    # Chosen by the reporter's device, so sending it again after a lost reply adds nothing.
    report_id: uuid.UUID
    notes: str
    room_id: uuid.UUID | None = None
    revealed: RevealedMessage | None = None
    # For a concern without proof: someone who is or was in the room, or someone who handles reports.
    reported_user_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class ReportView:
    report: ChatSafeguardingReport
    notes: str
    text: str
    outcome: str
    evidence: tuple[ChatReportEvidence, ...]
    reporter_name: str
    reported_name: str


def check_proofs(envelope: ChatEnvelope, revealed: RevealedMessage) -> None:
    """Every comparison is made whatever the others gave, and all failures read the same."""
    payload = revealed.payload
    sent = (envelope.room_id, envelope.epoch, envelope.sender_user_id, envelope.sender_device_id)
    says_who = (payload.room_id, payload.epoch, payload.sender_user_id, payload.sender_device_id) == sent
    listed = sorted(item.attachment_id for item in payload.attachments) == sorted(envelope.linked_attachment_ids)
    kept = bytes(envelope.franking_commitment or b"")
    number = envelope.server_franking_key_id
    server_key = key_numbered(number) if number is not None else None
    try:
        by_sender = same(commitment(revealed.franking_key, payload), kept)
        if number is None or server_key is None:
            raise ValueError("The key is not known.")
        stamp = Stamp(
            key_id=number,
            room_id=envelope.room_id,
            epoch=envelope.epoch,
            message_id=envelope.id,
            sender_user_id=envelope.sender_user_id,
            sender_device_id=envelope.sender_device_id,
            created_at=envelope.server_created_at,
            attachment_ids=tuple(envelope.linked_attachment_ids),
            commitment=kept,
        )
        by_server = same(stamp.tag(server_key), bytes(envelope.server_franking_tag or b""))
    except ValueError:
        raise FrankingMismatchError from None
    if not (says_who and listed and by_sender and by_server):
        raise FrankingMismatchError


def _transcript(payload: RevealedPayload) -> str:
    return json.dumps(
        {
            "room_id": str(payload.room_id),
            "epoch": payload.epoch,
            "sender_user_id": str(payload.sender_user_id),
            "sender_device_id": str(payload.sender_device_id),
            "text": payload.text,
            "attachments": [{**asdict(item), "attachment_id": str(item.attachment_id)} for item in payload.attachments],
        }
    )


def open_transcript(report: ChatSafeguardingReport) -> dict[str, Any]:
    text = _sealer.unseal(REPORT, report.pk, report.sealed_transcript) if report.sealed_transcript else None
    found: dict[str, Any] = json.loads(text) if text else {}
    return found


def open_text(report: ChatSafeguardingReport, sealed: str) -> str:
    return (_sealer.unseal(REPORT, report.pk, sealed) or "") if sealed else ""


def _room_of(user_id: uuid.UUID, room_id: uuid.UUID | None) -> ChatRoom | None:
    """Someone who has left a room may still report what happened there."""
    if room_id is None:
        return None
    was_there = ChatRoomParticipant.objects.filter(room=room_id, user=user_id)
    if not was_there.exists():
        raise NotFoundError("Conversation not found.")
    return ChatRoom.objects.get(pk=room_id)


def _about(room: ChatRoom | None, new: NewReport, actor: AppUser, now: datetime) -> uuid.UUID | None:
    person = new.revealed.payload.sender_user_id if new.revealed else new.reported_user_id
    if person is None:
        return None
    if person == actor.pk:
        raise ValidationError("Choose a message someone else sent.")
    if room is not None and ChatRoomParticipant.objects.filter(room=room, user=person).exists():
        return person
    if new.revealed is None and any(user.pk == person for user in _custodians(now)):
        return person
    raise ValidationError("Choose someone from the conversation, or someone who handles these reports.")


def submit_report(actor: AppUser, new: NewReport, *, now: datetime) -> ChatSafeguardingReport:
    """Takes the report, holds everything about it from erasure, and queues its files for checking, all at once."""
    if new.revealed is None and not new.notes.strip():
        raise ValidationError("Say what happened.")
    with bound_compartment(actor) as context, rls_transaction(context), rls_transaction(context.as_system()):
        repeated = ChatSafeguardingReport.objects.filter(pk=new.report_id).first()
        if repeated is not None:
            if repeated.reporter_id != actor.pk:
                raise ConflictError("Send the report again.")
            return repeated
        room = _room_of(actor.pk, new.room_id)
        sender_id = _about(room, new, actor, now)
        # The report may come from the graduate the conversation is not filed under.
        about = Beneficiary.objects.filter(user=actor).values_list("pk", flat=True).first()
        beneficiary_id = room.beneficiary_id if room is not None and room.beneficiary_id else about
        subjects = [
            (kind, subject_id)
            for kind, subject_id in (
                (CHAT_ROOM, room.pk if room else None),
                ("user", sender_id),
                (BENEFICIARY, beneficiary_id),
            )
            if subject_id is not None
        ]
        people = lock_for_case(subjects)
        hold_accounts(actor.pk, *([sender_id] if sender_id else []))
        reporter = require_current(actor, AppUser.objects.filter(pk=actor.pk).first())
        if room is not None:
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat rooms", names=[room.pk])
            _hold_shared(room.pk)
        envelope = _proven(room, new)
        report = ChatSafeguardingReport.objects.create(
            id=new.report_id,
            kind=(ReportKind.MESSAGE if envelope else ReportKind.NARRATIVE_ONLY).value,
            room=room,
            reported_envelope_id=envelope.id if envelope else None,
            reported_envelope_created_at=envelope.server_created_at if envelope else None,
            reporter=reporter,
            reported_sender_id=sender_id,
            beneficiary_id=beneficiary_id,
            franking_verified=envelope is not None,
            sealed_transcript=(
                _sealer.seal(REPORT, new.report_id, _transcript(new.revealed.payload)) if new.revealed else ""
            ),
            sealed_notes=_sealer.seal(REPORT, new.report_id, new.notes.strip()) if new.notes.strip() else "",
            created_at=now,
        )
        _queue_evidence(report, new.revealed, now)
        hold_for_case(people, report.pk, reporter, now=now)
        # Names nobody, so the event tells no one who reported whom.
        record_audit_event(
            action="chat_report.submit",
            resource_type=REPORT,
            resource_id=str(report.pk),
            outcome="success",
            metadata={"sensitivity": "safeguarding"},
        )
    return report


def _hold_shared(room_id: uuid.UUID) -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM messaging_chatroom WHERE id = %s FOR SHARE", [room_id])


def _proven(room: ChatRoom | None, new: NewReport) -> ChatEnvelope | None:
    if new.revealed is None:
        return None
    envelope = ChatEnvelope.objects.filter(
        id=new.revealed.envelope_id, room=room, kind=EnvelopeKind.APPLICATION.value
    ).first()
    if envelope is None:
        raise NotFoundError("Message not found.")
    check_proofs(envelope, new.revealed)
    return envelope


def _queue_evidence(report: ChatSafeguardingReport, revealed: RevealedMessage | None, now: datetime) -> None:
    for item in revealed.payload.attachments if revealed else ():
        evidence = ChatReportEvidence(
            report=report, attachment_id=item.attachment_id, plaintext_sha256=item.plaintext_sha256
        )
        evidence.enqueue(now)
        evidence.save(force_insert=True)


def _may_be_about(user_id: uuid.UUID) -> Q:
    """A concern that names nobody may be about anyone who had been in the room when it was made."""
    was_there = ChatRoomParticipant.objects.filter(
        room=OuterRef("room"), user=user_id, joined_at__lte=OuterRef("created_at")
    )
    return Q(reported_sender=user_id) | Q(Exists(was_there), reported_sender__isnull=True)


def cases_about(user_id: uuid.UUID) -> list[uuid.UUID]:
    """Those kept from this person. Call with system rights."""
    return list(ChatSafeguardingReport.objects.filter(_may_be_about(user_id)).values_list("pk", flat=True))


def _custodians(now: datetime) -> list[AppUser]:
    """Everyone whose access opens reports, also while their account is on hold. Call with system rights."""
    grants = RoleGrant.objects.filter(
        revoked_at__isnull=True,
        role__in=[role.value for role in RULES[Action.CHAT_SAFEGUARD].roles],
        user__is_active=True,
        user__deactivated_at__isnull=True,
    ).select_related("user")
    held: dict[AppUser, list[RoleGrant]] = defaultdict(list)
    for grant in grants.order_by("user__display_name", "user_id"):
        held[grant.user].append(grant)

    def opens_reports(user: AppUser) -> bool:
        actor = Actor(user.pk, user.member_id, tuple(grant_facts(grant) for grant in held[user]))
        return evaluate_policy(actor, Action.CHAT_SAFEGUARD, safeguarding_context(now)).allowed

    return [user for user in held if opens_reports(user)]


def custodians_to_name(actor: AppUser, *, now: datetime) -> list[tuple[uuid.UUID, str]]:
    """Those a concern can name although they share no conversation with the reporter, so that they cannot read it."""
    with reading(actor, now) as caller:
        caller.decision()
        with caller.elevated():
            return [(user.pk, user.display_name) for user in _custodians(now) if user.pk != actor.pk]


def _is_readable(report: ChatSafeguardingReport, custodians: Collection[uuid.UUID]) -> bool:
    """Whether one of them can handle the report: someone it cannot be about, who did not make it."""
    kept_from = {report.reporter_id, report.reported_sender_id}
    if report.reported_sender_id is None and report.room_id is not None:
        there = ChatRoomParticipant.objects.filter(room=report.room_id, joined_at__lte=report.created_at)
        kept_from.update(there.values_list("user_id", flat=True))
    return not kept_from.issuperset(custodians)


def _able_custodians(now: datetime) -> list[uuid.UUID]:
    return [user.pk for user in _custodians(now) if user.access_refusal() is None]


def _warn_of(unread: int) -> None:
    """Only someone who appoints another custodian can help, so this has to reach them."""
    if unread:
        logger.error("Nobody can handle a report", extra={"event": "chat_report_without_reader", "reports": unread})


def has_custodian(report: ChatSafeguardingReport, now: datetime) -> bool:
    """Whether anyone can handle the report. When nobody can, the log says so."""
    with rls_transaction(SYSTEM_CONTEXT):
        is_readable = _is_readable(report, _able_custodians(now))
    _warn_of(0 if is_readable else 1)
    return is_readable


def count_unread(now: datetime) -> int:
    """How many reports that are not closed nobody can handle any more, since custodians come and go."""
    with rls_transaction(SYSTEM_CONTEXT):
        custodians = _able_custodians(now)
        waiting = ChatSafeguardingReport.objects.exclude(status=ReportStatus.CLOSED.value)
        unread = sum(not _is_readable(report, custodians) for report in waiting.iterator())
    _warn_of(unread)
    return unread


# Custodians


def _visible(caller: ChatCaller) -> QuerySet[ChatSafeguardingReport]:
    """Never the reports that may be about the person asking, whatever they are cleared for."""
    with caller.elevated():
        kept_back = cases_about(caller.user.pk)
    return ChatSafeguardingReport.objects.exclude(pk__in=kept_back)


def find_report(caller: ChatCaller, report_id: uuid.UUID) -> ChatSafeguardingReport:
    found = _visible(caller).filter(pk=report_id).first()
    if found is None:
        raise NotFoundError("Report not found.")
    return found


def count_as_read(caller: ChatCaller, reports: Sequence[ChatSafeguardingReport]) -> None:
    if reports:
        guard_sensitive_read(
            actor_id=caller.user.pk, resource_type=REPORT, record_ids=[item.pk for item in reports], now=caller.now
        )


def list_reports(
    actor: AppUser, *, status: ReportStatus | None, cursor: str | None, limit: int, now: datetime
) -> CursorPage[ChatSafeguardingReport]:
    with reading(actor, now) as caller:
        caller.safeguard()
        rows = _visible(caller)
        if status is not None:
            rows = rows.filter(status=status.value)
        page = cursor_page(rows, _REPORTS, cursor=cursor, limit=limit)
        count_as_read(caller, page.items)
        return page


def read_report(actor: AppUser, report_id: uuid.UUID, *, now: datetime) -> ReportView:
    with reading(actor, now) as caller:
        decision = caller.safeguard()
        report = find_report(caller, report_id)
        count_as_read(caller, [report])
        caller.record("chat_report.read", REPORT, report.pk, decision, is_safeguarding=True)
        return _view(caller, report)


def _view(caller: ChatCaller, report: ChatSafeguardingReport) -> ReportView:
    with caller.elevated():
        people = AppUser.objects.filter(pk__in=[report.reporter_id, report.reported_sender_id])
        names = dict(people.values_list("pk", "display_name"))
    return ReportView(
        report=report,
        notes=open_text(report, report.sealed_notes),
        text=str(open_transcript(report).get("text", "")),
        outcome=open_text(report, report.sealed_outcome),
        evidence=tuple(ChatReportEvidence.objects.filter(report=report).order_by("pk")),
        reporter_name=names.get(report.reporter_id, ""),
        reported_name=names.get(report.reported_sender_id, "") if report.reported_sender_id else "",
    )


def move_report(
    actor: AppUser, report_id: uuid.UUID, status: ReportStatus, outcome: str, *, now: datetime
) -> ReportView:
    """Closing it leaves every hold in place; ending those is a decision of its own."""
    if (status == ReportStatus.CLOSED) != bool(outcome.strip()) or status == ReportStatus.OPEN:
        raise ValidationError("Say what was decided when you close a report, and only then.")
    with writing(actor, now) as caller:
        decision = caller.safeguard()
        find_report(caller, report_id)
        with caller.elevated():
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat reports", step=2)
            report = ChatSafeguardingReport.objects.select_for_update().get(pk=report_id)
            if report.reporter_id == actor.pk:
                raise ConflictError("Someone else handles a report you made.")
            if report.status == ReportStatus.CLOSED:
                raise ConflictError("This report is closed.")
            report.status = status.value
            report.handled_by = caller.user
            if status == ReportStatus.CLOSED:
                report.sealed_outcome = _sealer.seal(REPORT, report.pk, outcome.strip())
                report.closed_at = now
            report.save(update_fields=["status", "handled_by", "sealed_outcome", "closed_at"])
        count_as_read(caller, [report])
        caller.record("chat_report.move", REPORT, report.pk, decision, is_safeguarding=True, status=status.value)
        return _view(caller, find_report(caller, report_id))
