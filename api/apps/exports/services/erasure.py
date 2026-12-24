"""Withdrawing exports when a person is erased."""

from __future__ import annotations

from datetime import datetime

from apps.exports.models import Export

_LIVE = (Export.Status.AWAITING_APPROVAL, Export.Status.QUEUED, Export.Status.PROCESSING, Export.Status.READY)


def withdraw_personal_exports(*, now: datetime) -> int:
    """End every export that still holds personal records, and return how many there were.

    An export does not record whom it is about, so all of them end, whoever is being erased. None would have
    lasted more than a few days. The caller runs this in its own system transaction, after the person's
    records are erased, so an export asked for again no longer finds them.
    """
    live = Export.objects.select_for_update().filter(status__in=_LIVE, personal_records__gt=0)
    exports = list(live.order_by("pk"))
    for export in exports:
        export.expire(now)
    return len(exports)
