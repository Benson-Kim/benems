"""No donor can work out anything about fewer than five people, alone or with every other donor and the public."""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import timedelta
from typing import Any

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.donors.domain.values import ProgrammeKind
from apps.donors.models import DRAFT_LIFETIME, DonorImpactSnapshot, DonorPartner, DonorSnapshotCohort
from apps.donors.services import portal, snapshots
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.errors import PermissionDeniedError, ValidationError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.publications.services import membership
from apps.publications.services.snapshots import prepare_figures
from tests.conftest import context_of
from tests.donors.support import donor_person, funds, new_donor, students, supported
from tests.file_world import graduates
from tests.people import staff

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz, pytest.mark.usefixtures("application_role")]


def _prepare(donor: DonorPartner, people: list[Any], by: AppUser | None = None) -> DonorImpactSnapshot:
    event, _ = supported(people)
    link = funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    return snapshots.prepare_snapshot(by or staff(Role.RECORDS_STEWARD), donor.pk, link.pk, now=timezone.now())


def _publish(snapshot: DonorImpactSnapshot) -> DonorImpactSnapshot:
    return snapshots.publish_snapshot(
        staff(Role.LEADERSHIP_COORDINATOR), snapshot.donor_partner_id, snapshot.pk, now=timezone.now()
    )


def _shown(kept: Iterable[DonorImpactSnapshot]) -> list[frozenset[str]]:
    """The people behind each figure anyone was shown, from what the comparison keeps."""
    found = []
    with rls_transaction(SYSTEM_CONTEXT):
        for cohort in DonorSnapshotCohort.objects.filter(snapshot__in=[item.pk for item in kept]):
            members: Mapping[str, list[int]] = cohort.members
            figures: defaultdict[int, set[str]] = defaultdict(set)
            for person, positions in members.items():
                for position in positions:
                    figures[position].add(person)
            found += [frozenset(people) for people in figures.values()]
    return found


def _smallest_group(figures: list[frozenset[str]]) -> int:
    """Someone who holds every report adds, ignores or subtracts each figure."""
    smallest = 10**9
    for signs in itertools.product((-1, 0, 1), repeat=len(figures)):
        balance: defaultdict[str, int] = defaultdict(int)
        for sign, people in zip(signs, figures, strict=True):
            for person in people:
                balance[person] += sign
        size = sum(1 for amount in balance.values() if amount)
        if size:
            smallest = min(smallest, size)
    return smallest


def test_two_unlinked_donors_cannot_find_the_eleventh_student() -> None:
    people = students(11)
    first, second = _prepare(new_donor("First Example"), people[:10]), _prepare(new_donor("Second Example"), people)
    assert first.figures["total"] == 10
    assert second.figures["total"] is None
    assert _smallest_group(_shown([first, second])) >= 5


def test_a_discarded_draft_still_counts_because_someone_read_it() -> None:
    people = students(11)
    first = _prepare(new_donor("First Example"), people[:10])
    snapshots.discard_snapshot(staff(Role.RECORDS_STEWARD), first.donor_partner_id, first.pk, now=timezone.now())
    assert _prepare(new_donor("Second Example"), people).figures["total"] is None


def test_public_and_donor_figures_are_compared_with_each_other() -> None:
    people = students(11)
    with graduates() as source:
        source.groups = {f"beneficiary:{person.pk}": ("2025",) for person in people[:10]}
        public = prepare_figures(staff(Role.SYSTEM_ADMIN), source.key, now=timezone.now())
        assert public.figures["total"] == 10
        assert _prepare(new_donor(), people).figures["total"] is None

        others = students(11)
        assert _prepare(new_donor(), others[:10]).figures["total"] == 10
        source.groups = {f"beneficiary:{person.pk}": ("2025",) for person in others}
        assert prepare_figures(staff(Role.SYSTEM_ADMIN), source.key, now=timezone.now()).figures["total"] is None


def test_groups_that_differ_by_enough_people_are_both_shown() -> None:
    people = students(15)
    assert _prepare(new_donor(), people[:10]).figures["total"] == 10
    assert _prepare(new_donor(), people).figures["total"] == 15


def test_a_small_group_is_hidden_and_nobody_is_named_in_what_is_kept() -> None:
    people = students(8) + students(3, county="Turkana")
    snapshot = _prepare(new_donor(), people)
    counties = {cell["label"]: cell["value"] for cell in snapshot.figures["tables"][1]["cells"]}
    assert counties.get("Turkana") is None
    with rls_transaction(SYSTEM_CONTEXT):
        kept = str(DonorSnapshotCohort.objects.get(pk=snapshot.pk).members)
    assert not any(str(person.pk) in kept or person.full_name in kept for person in people)


def test_figures_prepared_meanwhile_for_any_donor_are_noticed() -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        before = membership.counted_so_far()[1]
    _prepare(new_donor(), students(6))
    with rls_transaction(SYSTEM_CONTEXT):
        assert membership.counted_so_far()[1] == before + 1


def test_figures_stored_while_the_earlier_ones_are_read_are_never_counted_as_read(monkeypatch: Any) -> None:
    count = membership.counted_so_far

    def stored_just_before_counting() -> tuple[int, int]:
        monkeypatch.setattr(membership, "counted_so_far", count)
        assert prepare_figures(staff(Role.LEADERSHIP_COORDINATOR), "test-graduates", now=timezone.now())
        return count()

    with graduates() as source:
        source.set(class_of_2020=9, class_of_2021=8)
        monkeypatch.setattr(membership, "counted_so_far", stored_just_before_counting)
        with rls_transaction(SYSTEM_CONTEXT):
            recalled = membership.recall()
    assert len(recalled.cohorts) == recalled.snapshots == 1


def test_a_donor_sees_only_their_own_published_figures() -> None:
    donor, other = new_donor(), new_donor("Another Example")
    contact, stranger = donor_person(donor), donor_person(other)
    preparer = staff(Role.LEADERSHIP_COORDINATOR)
    snapshot = _prepare(donor, students(10), by=preparer)
    with rls_transaction(context_of(contact)):
        assert not DonorImpactSnapshot.objects.exists()
    with pytest.raises(PermissionDeniedError):
        snapshots.publish_snapshot(preparer, donor.pk, snapshot.pk, now=timezone.now())
    _publish(snapshot)
    [seen] = portal.overview(contact, now=timezone.now()).snapshots
    assert seen.pk == snapshot.pk
    with rls_transaction(context_of(stranger)):
        assert not DonorImpactSnapshot.objects.exists()
    with rls_transaction(context_of(contact)):
        assert not DonorSnapshotCohort.objects.exists()


def test_published_figures_and_whom_they_counted_never_change() -> None:
    snapshot = _publish(_prepare(new_donor(), students(6)))
    rows = DonorImpactSnapshot.objects.filter(pk=snapshot.pk)
    cohorts = DonorSnapshotCohort.objects.filter(pk=snapshot.pk)
    for change in (
        lambda: rows.update(status="discarded", published_by=None, published_at=None),
        lambda: rows.update(figures={}),
        lambda: rows.delete(),
        lambda: cohorts.update(members={}),
        lambda: cohorts.delete(),
    ):
        with pytest.raises(DatabaseError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
            change()


def test_a_draft_nobody_published_lapses_and_is_still_compared() -> None:
    snapshot = _prepare(new_donor(), students(6))
    snapshots.remove_lapsed(timezone.now())
    later = timezone.now() + DRAFT_LIFETIME + timedelta(minutes=1)
    snapshots.remove_lapsed(later)
    with rls_transaction(SYSTEM_CONTEXT):
        assert DonorImpactSnapshot.objects.get(pk=snapshot.pk).status == "discarded"
        assert DonorSnapshotCohort.objects.filter(pk=snapshot.pk).exists()


def test_a_programme_that_reaches_nobody_has_no_figures() -> None:
    with pytest.raises(ValidationError, match="nobody"):
        _prepare(new_donor(), [])
