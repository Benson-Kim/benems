"""What a legal hold does to an erasure that is waiting: it stops, and goes on from there when the last hold ends."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from apps.platform.domain.errors import ConflictError
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.personal_data import Subject
from apps.retention.models import ErasureRequest, LegalHold, SubjectKey

# The same words for every hold, so nobody learns from them that a safeguarding case exists.
HOLD_REASON = "Active statutory or legal retention hold"
UNBLOCKED = "retention.erasure_unblocked"

Status = ErasureRequest.Status


def under_any_hold(subject: Subject) -> bool:
    return LegalHold.objects.filter(
        subject_kind=subject.kind, subject_id__in=subject.every_id(), released_at__isnull=True
    ).exists()


def refuse_if_held(subject: Subject) -> None:
    if under_any_hold(subject):
        raise ConflictError(HOLD_REASON)


def has_erasure_begun(subject_kind: str, subject_ids: Collection[uuid.UUID]) -> bool:
    """Whether an erasure of any of these is past the point where it could still be stopped."""
    begun = ErasureRequest.objects.filter(
        subject_kind=subject_kind, subject_id__in=subject_ids, status__in=[Status.RECORDED, Status.COMPLETED]
    )
    # A restore can bring back an erasure without the request that led to it.
    destroyed = SubjectKey.objects.filter(
        subject_kind=subject_kind, subject_id__in=subject_ids, destroyed_at__isnull=False
    )
    return begun.exists() or destroyed.exists()


def block_erasures(subject: Subject) -> int:
    waiting = ErasureRequest.objects.select_for_update().filter(
        subject_kind=subject.kind,
        subject_id__in=subject.every_id(),
        status__in=[Status.REQUESTED, Status.APPROVED],
    )
    blocked = 0
    for erasure in waiting.order_by("pk"):
        erasure.block()
        blocked += 1
    return blocked


def unblock_erasures(subject: Subject) -> list[ErasureRequest]:
    """The erasures that go on, which is none while another hold still stands."""
    if under_any_hold(subject):
        return []
    blocked = ErasureRequest.objects.select_for_update().filter(
        subject_kind=subject.kind, subject_id__in=subject.every_id(), status=Status.BLOCKED_BY_LEGAL_HOLD
    )
    resumed = list(blocked.order_by("pk"))
    for erasure in resumed:
        erasure.unblock()
    for erasure in resumed:
        enqueue_outbox_event(
            UNBLOCKED,
            {
                "erasure_id": str(erasure.pk),
                "subject_kind": erasure.subject_kind,
                "subject_id": str(erasure.subject_id),
                "status": erasure.status,
            },
        )
    return resumed
