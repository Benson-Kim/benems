"""Remembering who was counted without remembering who they are."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from django.db.models import Count, Max, TextField
from django.db.models.functions import Cast

from apps.platform.domain.errors import ConflictError
from apps.platform.services.crypto import KeyRing, reseal, seal, unseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.publications.domain.figures import Cohort, EarlierFigures
from apps.publications.models import MembershipKey, PublicationSnapshot, SnapshotCohort

_HASH_LENGTH = 32


def _key() -> bytes:
    """Run in system context. A new key would make every comparison pass, so one is made only at the start."""
    stored = MembershipKey.objects.first()
    if stored is None:
        if PublicationSnapshot.objects.exists():
            raise ConflictError("Earlier figures can no longer be compared, so new ones cannot be prepared.")
        stored, _ = MembershipKey.objects.get_or_create(
            id=1, defaults={"sealed_key": seal(secrets.token_hex(32), KeyRing.MFA)}
        )
    return bytes.fromhex(unseal(stored.sealed_key, KeyRing.MFA))


def disguise(cohort: Cohort) -> Cohort:
    key = _key()
    return {
        hmac.new(key, person.encode("utf-8"), hashlib.sha256).hexdigest()[:_HASH_LENGTH]: groups
        for person, groups in cohort.items()
    }


def remember(snapshot: PublicationSnapshot, everyone: Cohort, shown: Sequence[frozenset[str]]) -> None:
    members: dict[str, list[int]] = {person: [] for person in everyone}
    for position, people in enumerate(shown):
        for person in people:
            members[person].append(position)
    SnapshotCohort.objects.create(snapshot=snapshot, members=members)


@dataclass(frozen=True, slots=True)
class Recalled:
    """The newest published sequence, how many snapshots there are, and who was counted in each."""

    latest: int
    snapshots: int
    cohorts: list[str]


def counted_so_far() -> tuple[int, int]:
    """The newest published sequence, and how many snapshots there are."""
    found = PublicationSnapshot.objects.aggregate(latest=Max("sequence"), snapshots=Count("pk"))
    return found["latest"] or 0, found["snapshots"]


def recall() -> Recalled:
    """Drafts count as much as published figures, discarded ones included: whoever prepared them has read them."""
    cohorts = SnapshotCohort.objects.order_by("snapshot__prepared_at", "pk")
    return Recalled(
        *counted_so_far(),
        list(cohorts.annotate(text=Cast("members", TextField())).values_list("text", flat=True)),
    )


def earlier_figures(recalled: Recalled) -> list[EarlierFigures]:
    """Reading many cohorts takes a while, so this runs after the transaction that fetched them."""
    earlier = []
    for text in recalled.cohorts:
        members: dict[str, list[int]] = json.loads(text)
        shown: defaultdict[int, set[str]] = defaultdict(set)
        for person, positions in members.items():
            for position in positions:
                shown[position].add(person)
        earlier.append(EarlierFigures(frozenset(members), tuple(map(frozenset, shown.values()))))
    return earlier


def reseal_membership_key() -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        stored = MembershipKey.objects.select_for_update().first()
        if stored is None:
            return 0
        stored.sealed_key = reseal(stored.sealed_key, KeyRing.MFA)
        stored.save(update_fields=["sealed_key"])
    return 1
