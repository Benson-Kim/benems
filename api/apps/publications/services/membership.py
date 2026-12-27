"""Remembering who was counted without remembering who they are."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from django.db.models import Count, Max, TextField
from django.db.models.functions import Cast

from apps.platform.domain.errors import ConflictError
from apps.platform.services.crypto import KeyRing, reseal, seal, unseal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.publications.domain.figures import Cohort, EarlierFigures
from apps.publications.models import MembershipKey, PublicationSnapshot, SnapshotCohort

_HASH_LENGTH = 32


class ComparedStore(Protocol):
    """Another place that keeps who was counted in figures somebody has read, in the shape ``members_of`` gives."""

    def count(self) -> int:
        """How many cohorts there are. It never goes down, so an equal number means nothing was added."""
        ...

    def members(self) -> list[str]:
        """Every cohort as JSON text, oldest first."""
        ...


# Pairs of the id of a record that was joined into another and the id of the record that was kept.
JoinedRecords = Callable[[], Iterable[tuple[str, str]]]
_stores: dict[str, ComparedStore] = {}
_joined: dict[str, JoinedRecords] = {}


def compare_with(name: str, store: ComparedStore) -> None:
    """No figures are shown, to anyone, that could be combined with those in ``store``."""
    _stores[name] = store


def recognize_joined(name: str, records: JoinedRecords) -> None:
    """Someone whose records were joined is one person in every comparison, old figures included. An old figure that
    counted both records still counts them twice, as the number people read does.

    Nobody is counted under an id that was itself joined into another, so one step always finds the last."""
    _joined[name] = records


def _other_stores() -> list[ComparedStore]:
    return [store for _, store in sorted(_stores.items())]


def _key() -> bytes:
    """Run in system context. A new key would make every comparison pass, so one is made only at the start."""
    stored = MembershipKey.objects.first()
    if stored is None:
        if counted_so_far()[1]:
            raise ConflictError("Earlier figures can no longer be compared, so new ones cannot be prepared.")
        stored, _ = MembershipKey.objects.get_or_create(
            id=1, defaults={"sealed_key": seal(secrets.token_hex(32), KeyRing.MFA)}
        )
    return bytes.fromhex(unseal(stored.sealed_key, KeyRing.MFA))


def _digest(key: bytes, person: str) -> str:
    return hmac.new(key, person.encode("utf-8"), hashlib.sha256).hexdigest()[:_HASH_LENGTH]


def _joined_digests() -> dict[str, str]:
    key = _key()
    return {_digest(key, old): _digest(key, kept) for records in _joined.values() for old, kept in records()}


def disguise(cohort: Cohort, joined: Mapping[str, str]) -> Cohort:
    key = _key()
    disguised = {_digest(key, person): groups for person, groups in cohort.items()}
    return {joined.get(person, person): groups for person, groups in disguised.items()}


def members_of(everyone: Cohort, shown: Sequence[frozenset[str]]) -> dict[str, list[int]]:
    """Each person with the positions of the shown figures that counted them."""
    members: dict[str, list[int]] = {person: [] for person in everyone}
    for position, people in enumerate(shown):
        for person in people:
            members[person].append(position)
    return members


@dataclass(frozen=True, slots=True)
class Recalled:
    """The newest published sequence, how many snapshots there are in every store, who was counted in each, and for
    each record joined into another, its digest and that of the record that was kept."""

    latest: int
    snapshots: int
    cohorts: list[str]
    joined: Mapping[str, str]

    @property
    def joins_digest(self) -> str:
        return _joins_digest(self.joined)


def _joins_digest(joined: Mapping[str, str]) -> str:
    return hashlib.sha256(json.dumps(sorted(joined.items())).encode()).hexdigest()


def current_joins_digest() -> str:
    """Call holding the publications lock, in the transaction that publishes."""
    return _joins_digest(_joined_digests())


def remember(
    snapshot: PublicationSnapshot, everyone: Cohort, shown: Sequence[frozenset[str]], recalled: Recalled
) -> None:
    SnapshotCohort.objects.create(
        snapshot=snapshot, members=members_of(everyone, shown), joins_digest=recalled.joins_digest
    )


def counted_so_far() -> tuple[int, int]:
    """The newest published sequence, and how many snapshots there are in every store."""
    found = PublicationSnapshot.objects.aggregate(latest=Max("sequence"), snapshots=Count("pk"))
    return found["latest"] or 0, found["snapshots"] + sum(store.count() for store in _other_stores())


def recall() -> Recalled:
    """Drafts count as much as published figures, discarded ones included: whoever prepared them has read them.

    Counted before anything is read, so figures stored meanwhile make the count look old instead of going unread."""
    counted = counted_so_far()
    joined = _joined_digests()
    cohorts = SnapshotCohort.objects.order_by("snapshot__prepared_at", "pk")
    texts = list(cohorts.annotate(text=Cast("members", TextField())).values_list("text", flat=True))
    for store in _other_stores():
        texts += store.members()
    return Recalled(*counted, texts, joined)


def require_nothing_new(recalled: Recalled) -> None:
    """Call holding the publications lock, before storing figures compared with ``recalled``."""
    if counted_so_far() != (recalled.latest, recalled.snapshots):
        raise ConflictError("Someone else prepared or published figures at the same moment. Try again.")
    if _joined_digests() != recalled.joined:
        raise ConflictError("Two records of one person were joined at the same moment. Try again.")


def earlier_figures(recalled: Recalled) -> list[EarlierFigures]:
    """Reading many cohorts takes a while, so this runs after the transaction that fetched them."""
    earlier = []
    for text in recalled.cohorts:
        members: dict[str, list[int]] = json.loads(text)
        cohort: set[str] = set()
        shown: defaultdict[int, list[str]] = defaultdict(list)
        for counted_as, positions in members.items():
            person = recalled.joined.get(counted_as, counted_as)
            cohort.add(person)
            for position in positions:
                shown[position].append(person)
        figures = tuple(tuple(sorted(people)) for people in shown.values())
        earlier.append(EarlierFigures(frozenset(cohort), figures))
    return earlier


def reseal_membership_key() -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        stored = MembershipKey.objects.select_for_update().first()
        if stored is None:
            return 0
        stored.sealed_key = reseal(stored.sealed_key, KeyRing.MFA)
        stored.save(update_fields=["sealed_key"])
    return 1
