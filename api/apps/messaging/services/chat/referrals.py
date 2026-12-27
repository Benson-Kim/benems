"""Handing a report to an authority outside. Two settled custodians agree, the worker builds one signed archive, and it
is delivered once."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import secrets
import uuid
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.utils import timezone

from apps.detection.services.signing import KeyServiceSigner, ManifestSigner
from apps.filestore.storage import ObjectStorage, StorageError, StoredObject, object_storage
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.custody import require_independent, require_settled, require_still_trusted
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.chat_rules import ScanVerdict
from apps.messaging.domain.errors import ArchiveDeliveredError, DownloadUsedError
from apps.messaging.models import (
    ChatEnvelope,
    ChatReportEvidence,
    ChatSafeguardingReport,
    SafeguardingReferralExport,
    SafeguardingReferralRequest,
    SafeguardingReferralToken,
)
from apps.messaging.services.chat.access import ChatCaller, reading, writing
from apps.messaging.services.chat.evidence import open_stored
from apps.messaging.services.chat.reports import count_as_read, find_report, open_text, open_transcript
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

logger = logging.getLogger(__name__)
REFERRAL = "safeguarding_referral"
ARCHIVE_TYPE = "application/zip"
FORMAT = "benems-referral-archive-v1"
NOT_SCANNED = "not_scanned"


def _refuse_involved(caller: ChatCaller, report: ChatSafeguardingReport) -> None:
    if report.reporter_id == caller.user.pk:
        raise PermissionDeniedError(
            "Someone else decides about a report you made.", details={"policy_id": "pol.chat.referral"}
        )


def propose_referral(
    actor: AppUser, report_id: uuid.UUID, recipient: str, *, takes_unscanned_files: bool = False, now: datetime
) -> SafeguardingReferralRequest:
    """``takes_unscanned_files``: the case goes to the authority without waiting for a scanner."""
    with writing(actor, now) as caller:
        decision = caller.safeguard()
        report = find_report(caller, report_id)
        _refuse_involved(caller, report)
        require_settled(caller.user, Action.CHAT_SAFEGUARD, now=now)
        with caller.elevated():
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat reports", step=2)
            ChatSafeguardingReport.objects.select_for_update().get(pk=report.pk)
            waiting = SafeguardingReferralRequest.objects.filter(
                report=report, status=SafeguardingReferralRequest.PROPOSED
            )
            if waiting.exists():
                raise ConflictError("A referral of this report is waiting for a decision.")
            referral = SafeguardingReferralRequest.objects.create(
                report=report,
                recipient=recipient,
                takes_unscanned_files=takes_unscanned_files,
                proposed_by=caller.user,
                created_at=now,
                status=SafeguardingReferralRequest.PROPOSED,
            )
        caller.record("chat_referral.propose", REFERRAL, referral.pk, decision, is_safeguarding=True)
    return referral


def _find(caller: ChatCaller, referral_id: uuid.UUID) -> SafeguardingReferralRequest:
    found = SafeguardingReferralRequest.objects.filter(pk=referral_id).first()
    if found is None:
        raise NotFoundError("Referral not found.")
    find_report(caller, found.report_id)
    return found


def list_referrals(actor: AppUser, report_id: uuid.UUID, *, now: datetime) -> list[SafeguardingReferralRequest]:
    with reading(actor, now) as caller:
        caller.safeguard()
        report = find_report(caller, report_id)
        count_as_read(caller, [report])
        return list(SafeguardingReferralRequest.objects.filter(report=report).order_by("-created_at"))


def decide_referral(
    actor: AppUser, referral_id: uuid.UUID, *, approve: bool, now: datetime
) -> SafeguardingReferralRequest:
    with writing(actor, now) as caller:
        decision = caller.safeguard()
        _find(caller, referral_id)
        with caller.elevated():
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat referrals", step=3)
            referral = SafeguardingReferralRequest.objects.select_for_update().get(pk=referral_id)
            if referral.status != SafeguardingReferralRequest.PROPOSED:
                raise ConflictError("This referral was already decided.")
            if approve:
                _refuse_involved(caller, ChatSafeguardingReport.objects.get(pk=referral.report_id))
                proposer = referral.proposed_by
                require_still_trusted(proposer)
                require_independent(caller.user, Action.CHAT_SAFEGUARD, proposer, Action.CHAT_SAFEGUARD, now=now)
                referral.enqueue(now)
            else:
                referral.end(SafeguardingReferralRequest.REJECTED)
            referral.decided_by = caller.user
            referral.decided_at = now
            referral.save()
        caller.record(
            "chat_referral.approve" if approve else "chat_referral.reject",
            REFERRAL,
            referral.pk,
            decision,
            is_safeguarding=True,
        )
    return referral


# The worker's part


class _Sink(io.RawIOBase):
    """Takes what the archive writer gives and hands it on piece by piece, so no archive is ever whole in memory."""

    def __init__(self) -> None:
        self._pieces: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, data: Any, /) -> int:
        piece = bytes(data)
        self._pieces.append(piece)
        return len(piece)

    def drain(self) -> Iterator[bytes]:
        pieces, self._pieces = self._pieces, []
        yield from pieces


def _entry(name: str, at: datetime) -> zipfile.ZipInfo:
    return zipfile.ZipInfo(name, date_time=at.timetuple()[:6])


def _manifest(
    referral: SafeguardingReferralRequest, evidence: list[ChatReportEvidence], lost: dict[uuid.UUID, ScanVerdict]
) -> dict[str, Any]:
    report = referral.report
    envelope = (
        ChatEnvelope.objects.filter(
            id=report.reported_envelope_id, server_created_at=report.reported_envelope_created_at
        ).first()
        if report.reported_envelope_id and report.reported_envelope_created_at
        else None
    )
    proof = envelope and {
        "message_id": str(envelope.id),
        "server_created_at": envelope.server_created_at.isoformat(),
        "wire_base64": base64.b64encode(bytes(envelope.mls_wire_bytes)).decode("ascii"),
        "commitment_hex": bytes(envelope.franking_commitment or b"").hex(),
        "server_tag_hex": bytes(envelope.server_franking_tag or b"").hex(),
        "server_key_number": envelope.server_franking_key_id,
    }
    return {
        "format": FORMAT,
        "referral_id": str(referral.pk),
        "report_id": str(report.pk),
        "recipient": referral.recipient,
        "proposed_by": str(referral.proposed_by_id),
        "approved_by": str(referral.decided_by_id),
        "approved_at": referral.decided_at.isoformat() if referral.decided_at else None,
        "reported_at": report.created_at.isoformat(),
        "message_was_proven": report.franking_verified,
        "message": open_transcript(report) or None,
        "proof": proof,
        "notes": open_text(report, report.sealed_notes),
        "files": [
            {
                # Null when the archive holds no such file. The verdict then says why.
                "name": None if item.pk in lost else _file_name(item),
                "sha256": item.plaintext_sha256,
                "size": item.size,
                "verdict": lost.get(item.pk) or (NOT_SCANNED if item.finished_at is None else item.verdict),
            }
            for item in evidence
        ],
    }


def _file_name(item: ChatReportEvidence) -> str:
    if item.finished_at is None:
        return f"unscanned-files/{item.attachment_id}.bin"
    folder = "files" if item.verdict == ScanVerdict.CLEAN else "dangerous-files"
    return f"{folder}/{item.attachment_id}.bin"


def _lost(evidence: list[ChatReportEvidence], storage: ObjectStorage) -> dict[uuid.UUID, ScanVerdict]:
    """The files the archive cannot hold, each with the reason: gone from storage, or not the one that was sent."""
    lost: dict[uuid.UUID, ScanVerdict] = {}
    for item in evidence:
        if item.finished_at is None:
            found = open_stored(item, storage)
            if isinstance(found, ScanVerdict):
                lost[item.pk] = found
        elif not item.output_key:
            lost[item.pk] = ScanVerdict(item.verdict)
    return lost


def _open(item: ChatReportEvidence, storage: ObjectStorage) -> bytes:
    """One the scanner never saw is opened as the sender stored it."""
    if item.finished_at is None:
        found = open_stored(item, storage)
        if isinstance(found, ScanVerdict):
            raise StorageError("A stored file went missing while the archive was made.")
        return found
    with storage.open(item.output_key) as source:
        return source.read(rules.MAX_ATTACHMENT + 1)


def _archive(
    manifest: bytes, signature: bytes, files: list[ChatReportEvidence], storage: ObjectStorage, at: datetime
) -> Iterator[bytes]:
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr(_entry("manifest.json", at), manifest)
        archive.writestr(_entry("manifest.sig", at), signature)
        yield from sink.drain()
        for item in files:
            data = _open(item, storage)
            if hashlib.sha256(data).hexdigest() != item.plaintext_sha256:
                raise StorageError("A stored file is not the one that was checked.")
            archive.writestr(_entry(_file_name(item), at), data)
            yield from sink.drain()
    yield from sink.drain()


def referral_signer() -> ManifestSigner:
    return KeyServiceSigner(settings.SAFEGUARDING_SIGNING_KEY_ID)


def process_next(now: datetime, *, storage: ObjectStorage | None = None, signer: ManifestSigner | None = None) -> bool:
    with rls_transaction(SYSTEM_CONTEXT):
        job = SafeguardingReferralRequest.claim(now)
    if job is None:
        return False
    if job.status == SafeguardingReferralRequest.GIVEN_UP:
        logger.error("A referral was given up", extra={"event": "chat_referral_failed", "job_id": str(job.pk)})
        return True
    store = storage or object_storage()
    with rls_transaction(SYSTEM_CONTEXT):
        evidence = list(ChatReportEvidence.objects.filter(report=job.report_id).order_by("pk"))
        # Waits until every file was checked, unless both custodians agreed that the case cannot wait for that.
        is_ready = job.takes_unscanned_files or all(item.finished_at is not None for item in evidence)
    try:
        if not is_ready:
            raise StorageError("A file has not been checked yet.")
        lost = _lost(evidence, store)
        with rls_transaction(SYSTEM_CONTEXT):
            listed = _manifest(job, evidence, lost)
        manifest = json.dumps(listed, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        chosen = signer or referral_signer()
        signature = chosen.sign(manifest)
        files = [item for item in evidence if item.pk not in lost]
        stored = store.put(job.output_key, _archive(manifest, signature, files, store, now), ARCHIVE_TYPE)
    except Exception as failure:
        logger.warning(
            "A referral waits",
            extra={"event": "chat_referral_waits", "job_id": str(job.pk), "reason": type(failure).__name__},
        )
        with rls_transaction(SYSTEM_CONTEXT):
            current = job.held()
            if current is not None:
                current.postpone(timezone.now())
        return True
    _publish(job, stored, signature, chosen.key_id)
    return True


def _publish(job: SafeguardingReferralRequest, stored: StoredObject, signature: bytes, key_id: str) -> None:
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        current = job.held()
        if current is None or current.decided_by_id is None:
            return
        SafeguardingReferralExport.objects.create(
            request=current,
            report_id=current.report_id,
            proposed_by_id=current.proposed_by_id,
            approved_by_id=current.decided_by_id,
            object_key=stored.key,
            archive_size=stored.size,
            archive_sha256=stored.sha256,
            signature=signature,
            signing_key=key_id,
            created_at=now,
        )
        current.end(SafeguardingReferralRequest.READY)
        current.save()


# Delivery


@dataclass(frozen=True, slots=True)
class ArchiveToken:
    token: str
    expires_at: datetime


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _export_of(caller: ChatCaller, referral_id: uuid.UUID) -> SafeguardingReferralExport:
    referral = _find(caller, referral_id)
    export = SafeguardingReferralExport.objects.filter(request=referral).first()
    if export is None:
        raise ConflictError("The archive is not ready.")
    if caller.user.pk not in {export.proposed_by_id, export.approved_by_id}:
        raise PermissionDeniedError(
            "Only the two people who agreed the referral can collect it.", details={"policy_id": "pol.chat.referral"}
        )
    return export


def issue_archive_token(
    actor: AppUser, session_key_hash: str, referral_id: uuid.UUID, *, now: datetime
) -> ArchiveToken:
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(seconds=rules.TOKEN_SECONDS)
    with writing(actor, now) as caller:
        decision = caller.safeguard()
        export = _export_of(caller, referral_id)
        with caller.elevated():
            if SafeguardingReferralToken.objects.filter(export=export, consumed_at__isnull=False).exists():
                raise ArchiveDeliveredError
            SafeguardingReferralToken.objects.create(
                token_hash=_digest(token),
                export=export,
                actor=caller.user,
                session_key_hash=session_key_hash,
                created_at=now,
                expires_at=expires_at,
            )
        caller.record("chat_referral.token", REFERRAL, referral_id, decision, is_safeguarding=True)
    return ArchiveToken(token, expires_at)


def collect_archive[T](
    actor: AppUser,
    session_key_hash: str,
    referral_id: uuid.UUID,
    token: str,
    deliver: Callable[[SafeguardingReferralExport], T],
    *,
    now: datetime,
) -> T:
    """``deliver`` opens the archive. When it cannot, the one delivery is not used up."""
    with writing(actor, now) as caller:
        decision = caller.safeguard()
        export = _export_of(caller, referral_id)
        with caller.elevated():
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat referrals", step=3)
            SafeguardingReferralRequest.objects.select_for_update().get(pk=referral_id)
            tokens = SafeguardingReferralToken.objects.filter(export=export)
            if tokens.filter(consumed_at__isnull=False).exists():
                raise ArchiveDeliveredError
            used = tokens.filter(
                token_hash=_digest(token), actor=caller.user, session_key_hash=session_key_hash, expires_at__gt=now
            ).update(consumed_at=now)
            if used != 1:
                raise DownloadUsedError
        caller.record(
            "chat_referral.deliver",
            REFERRAL,
            referral_id,
            decision,
            is_safeguarding=True,
            sha256=export.archive_sha256,
        )
        return deliver(export)
