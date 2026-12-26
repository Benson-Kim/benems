"""What happens to allocations when a duplicate student record is merged into the one that is kept.

Allocations not yet paid move, and what they say is sealed again under the kept student's key. Paid ones never
change, so they stay on the duplicate, whose record points at the kept one. Both run as the system."""

from __future__ import annotations

import uuid

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.access import lineage
from apps.beneficiaries.services.sealed_text import reveal, seal_text
from apps.finance.domain.enums import AllocationStatus
from apps.finance.locks import Step, before_locking
from apps.finance.models import MissionAllocation
from apps.finance.models.allocations import SEALED_TEXT
from apps.platform.domain.errors import ConflictError

_PAID = Q(status=AllocationStatus.DISBURSED.value)


def require_no_clashing_allocation(source: Beneficiary, target: Beneficiary) -> None:
    """Two that are both paid are left alone: nothing could settle them, and neither row moves. What was paid to
    an earlier duplicate of the kept record stayed on that duplicate, so it counts here too."""
    active = MissionAllocation.objects.filter(archived_at__isnull=True)
    same = active.filter(
        beneficiary__in=lineage(target), event_id=OuterRef("event_id"), support_kind=OuterRef("support_kind")
    )
    clash = active.filter(beneficiary=source).filter(
        (Q(Exists(same)) & ~_PAID) | (Q(Exists(same.exclude(_PAID))) & _PAID)
    )
    if clash.exists():
        raise ConflictError(
            "Both records have the same kind of allocation on one event. Archive or pay one of them before merging."
        )


def move_open_allocations(source: Beneficiary, target: Beneficiary) -> list[uuid.UUID]:
    now = timezone.now()
    before_locking(Step.ALLOCATION)
    rows = list(MissionAllocation.objects.select_for_update().filter(beneficiary=source).exclude(_PAID).order_by("pk"))
    reveal(rows, *SEALED_TEXT)
    for row in rows:
        for name in SEALED_TEXT:
            setattr(row, name, seal_text(target.pk, getattr(row, name)))
        row.beneficiary = target
        row.save_revision(("beneficiary", *SEALED_TEXT), now)
    return [row.pk for row in rows]
