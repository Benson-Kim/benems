"""Who counts as a minor, as the database counts it."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime

from django.db import connection
from django.db.models import F
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.beneficiaries.domain.majority import MajorityStatus, is_adult
from apps.beneficiaries.models import Beneficiary


def count_as_minors(beneficiary_ids: Collection[uuid.UUID], now: datetime) -> set[uuid.UUID]:
    """Of these, everyone who has not completed the move to adulthood. Call with system rights."""
    ids = list(beneficiary_ids)
    if not ids:
        return set()
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM unnest(%s::uuid[]) AS id WHERE app_beneficiary_is_minor(id)", [ids])
            return {row[0] for row in cursor.fetchall()}
    return set(ids) - _through_the_move(ids, now)


def _through_the_move(ids: Collection[uuid.UUID], now: datetime) -> set[uuid.UUID]:
    kept_as = dict(
        Beneficiary.objects.filter(pk__in=ids)
        .annotate(kept_id=Coalesce(F("merged_into_id"), F("id")))
        .values_list("pk", "kept_id")
    )
    today = timezone.localdate(now)
    adults = {
        person.pk
        for person in Beneficiary.objects.filter(
            pk__in=kept_as.values(),
            dob_verified_at__isnull=False,
            attained_majority_at__isnull=False,
            majority_case__status=MajorityStatus.COMPLETED.value,
        ).exclude(stage="Secondary student")
        if is_adult(person.date_of_birth, person.birth_year, today)
    }
    return {pk for pk, kept_id in kept_as.items() if kept_id in adults}
