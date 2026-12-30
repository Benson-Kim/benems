"""No donor can work out anything about fewer than five people, alone or with every other donor and the public."""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from datetime import timedelta
from functools import partial
from typing import Any

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import Beneficiary
from apps.donors.domain.counties import COUNTIES, OTHER_COUNTY, county_label
from apps.donors.domain.longitudinal import protect
from apps.donors.domain.values import ProgrammeKind
from apps.donors.models import DRAFT_LIFETIME, DonorImpactSnapshot, DonorPartner, DonorSnapshotCohort
from apps.donors.services import portal, snapshots
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.publications.models import CountedPeople, PublicationSnapshot, SnapshotCohort
from apps.publications.services import membership
from apps.publications.services.snapshots import lock_publications, prepare_figures, publish_figures
from tests.conftest import context_of
from tests.donors.support import donor_person, funds, new_donor, students, supported
from tests.file_world import graduates
from tests.finance.support import a_student
from tests.people import staff

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz, pytest.mark.usefixtures("application_role")]


def _prepare(donor: DonorPartner, people: list[Any], by: AppUser | None = None) -> DonorImpactSnapshot:
    event, _ = supported(people)
    link = funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    return snapshots.prepare_snapshot(by or staff(Role.RECORDS_STEWARD), donor.pk, link.pk, now=timezone.now())


def test_an_event_that_supports_nobody_yet_says_what_figures_need() -> None:
    with pytest.raises(ValidationError, match=r"^There is nobody to count yet"):
        _prepare(new_donor(), [])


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


def _cells(snapshot: DonorImpactSnapshot, table: str) -> dict[str, int | None]:
    [found] = [one for one in snapshot.figures["tables"] if one["key"] == table]
    assert len({cell["label"] for cell in found["cells"]}) == len(found["cells"])
    return {cell["label"]: cell["value"] for cell in found["cells"]}


def test_a_hidden_group_is_never_named() -> None:
    donor, few = new_donor(), students(3, county="Turkana")
    event, _ = supported(students(12) + students(9, county="Nairobi") + few)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk__in=[person.pk for person in few]).update(stage=BeneficiaryStage.GRADUATE.value)
    link = funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    snapshot = snapshots.prepare_snapshot(staff(Role.RECORDS_STEWARD), donor.pk, link.pk, now=timezone.now())
    assert _cells(snapshot, "county") == {"Kisumu": 12, "Other counties (hidden)": None}
    assert "Turkana" not in str(snapshot.figures)
    assert "Nairobi" not in str(snapshot.figures)
    assert BeneficiaryStage.GRADUATE.value not in _cells(snapshot, "stage")


@pytest.mark.parametrize("children", [1, 4, 5])
def test_schoolchildren_are_counted_and_a_few_never_stand_out(children: int) -> None:
    at_school = students(children)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk__in=[one.pk for one in at_school]).update(stage=BeneficiaryStage.SECONDARY.value)
    snapshot = _prepare(new_donor(), students(12) + at_school)
    # The total beside twelve college students would give the few children away
    assert snapshot.figures["total"] == (12 + children if children >= 5 else None)
    stages = _cells(snapshot, "stage")
    assert (BeneficiaryStage.SECONDARY.value in stages) == (children >= 5)
    assert _smallest_group(_shown([snapshot])) >= 5
    written = str(snapshot.figures)
    assert not any(text in written for one in at_school for text in (one.full_name, one.kh_code, one.school.name))


def test_one_schoolchild_more_is_not_seen_by_a_second_donor() -> None:
    people, [child] = students(10), students(1)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=child.pk).update(stage=BeneficiaryStage.SECONDARY.value)
    first = _prepare(new_donor("First Example"), people)
    second = _prepare(new_donor("Second Example"), [*people, child])
    assert (first.figures["total"], second.figures["total"]) == (10, None)
    assert _smallest_group(_shown([first, second])) >= 5


def test_one_schoolchild_more_since_the_last_report_is_not_seen_by_the_same_donor() -> None:
    donor, people, [child] = new_donor(), students(10), students(1)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=child.pk).update(stage=BeneficiaryStage.SECONDARY.value)
    event, office = supported(people)
    link = funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    steward = staff(Role.RECORDS_STEWARD)
    first = _publish(snapshots.prepare_snapshot(steward, donor.pk, link.pk, now=timezone.now()))
    office.approved(a_student(child), amount=100)
    second = snapshots.prepare_snapshot(steward, donor.pk, link.pk, now=timezone.now())
    assert (first.figures["total"], second.figures["total"]) == (10, None)
    assert BeneficiaryStage.SECONDARY.value not in str(second.figures)
    assert _smallest_group(_shown([first, second])) >= 5


def test_only_a_known_county_becomes_a_label() -> None:
    written = ("Kisumu", " kisumu  county", "KISUMU", "Muranga", "Murang'a County", "murang\u2019a")
    known = [person for county in written for person in students(2, county=county)]
    others = [person for county in ("", "Next to Zawadi Example", "Uganda") for person in students(2, county=county)]
    snapshot = _prepare(new_donor(), known + others)
    assert _cells(snapshot, "county") == {"Kisumu": 6, "Murang'a": 6, OTHER_COUNTY: 6}
    assert "Zawadi" not in str(snapshot.figures)


def test_there_are_forty_seven_counties() -> None:
    assert len(COUNTIES) == len({county_label(name.upper()) for name in COUNTIES}) == 47


def test_nobody_is_named_in_what_is_kept() -> None:
    people = students(8) + students(3, county="Turkana")
    snapshot = _prepare(new_donor(), people)
    with rls_transaction(SYSTEM_CONTEXT):
        kept = str(DonorSnapshotCohort.objects.get(pk=snapshot.pk).members)
    assert not any(str(person.pk) in kept or person.full_name in kept for person in people)


def _join(duplicate: Beneficiary, kept: Beneficiary) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=duplicate.pk).update(
            merged_into=kept, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )


@pytest.mark.parametrize(("joined", "newcomers"), [(1, 3), (2, 1), (3, 4)])
def test_joining_duplicates_never_makes_a_small_change_look_large(joined: int, newcomers: int) -> None:
    people, kept = students(17), students(joined)
    assert _prepare(new_donor(), people).figures["total"] == 17
    for duplicate, one in zip(people, kept, strict=False):
        _join(duplicate, one)
    later = _prepare(new_donor(), kept + people[joined:] + students(newcomers))
    assert later.figures["total"] is None
    assert not any(table["cells"] for table in later.figures["tables"])


def test_someone_counted_twice_before_counts_once_when_compared() -> None:
    people = students(18)
    assert _prepare(new_donor(), people).figures["total"] == 18
    _join(people[0], people[1])
    assert _prepare(new_donor(), people[1:] + students(4)).figures["total"] is None
    assert _prepare(new_donor(), people[1:] + students(9)).figures["total"] == 26


def test_joined_records_are_recognized_in_public_figures_too() -> None:
    people, [kept] = students(12), students(1)
    with graduates() as source:
        source.groups = {f"beneficiary:{person.pk}": ("2025",) for person in people}
        assert prepare_figures(staff(Role.SYSTEM_ADMIN), source.key, now=timezone.now()).figures["total"] == 12
        _join(people[0], kept)
        now_counted = [kept, *people[1:], *students(3)]
        assert _prepare(new_donor(), now_counted).figures["total"] is None
        source.groups = {f"beneficiary:{person.pk}": ("2025",) for person in now_counted}
        assert prepare_figures(staff(Role.SYSTEM_ADMIN), source.key, now=timezone.now()).figures["total"] is None


def test_records_joined_during_the_search_are_noticed(monkeypatch: Any) -> None:
    people = students(12)

    def join_meanwhile(*args: Any) -> Any:
        _join(people[0], people[1])
        return protect(*args)

    monkeypatch.setattr("apps.donors.services.snapshots.protect", join_meanwhile)
    with pytest.raises(ConflictError, match="Try again"):
        _prepare(new_donor(), people)


def _is_published(snapshot: DonorImpactSnapshot | PublicationSnapshot) -> bool:
    with rls_transaction(SYSTEM_CONTEXT):
        return type(snapshot)._default_manager.get(pk=snapshot.pk).status == "published"


def _twelve_and_five() -> tuple[list[Beneficiary], list[Beneficiary]]:
    return students(12), students(5, county="Kisii")


@pytest.mark.parametrize("are_counted", [True, False])
def test_figures_are_not_published_after_records_were_joined(are_counted: bool) -> None:
    """Also when the figures counted neither record: an earlier set may have."""
    many, few = _twelve_and_five()
    draft = _prepare(new_donor(), many + few)
    assert _cells(draft, "county") == {"Kisumu": 12, "Kisii": 5}
    _join(*(few if are_counted else students(2))[:2])
    with pytest.raises(ConflictError, match="were joined since these figures"):
        _publish(draft)
    assert not _is_published(draft)


def test_figures_an_earlier_set_was_compared_with_are_not_published_after_a_join() -> None:
    many, others = students(12), students(12, county="Kisii")
    [second_record] = students(1)
    newcomers = students(3) + students(6, county="Kisii")
    donor = new_donor()
    assert _publish(_prepare(donor, many + others)).figures["total"] == 24
    draft = _prepare(donor, [second_record, *many[1:], *others, *newcomers])
    assert draft.figures["total"] == 33
    _join(second_record, many[0])
    with pytest.raises(ConflictError, match="Prepare them again"):
        _publish(draft)
    assert not _is_published(draft)


def test_figures_prepared_after_a_join_are_published() -> None:
    many, few = _twelve_and_five()
    _join(many[0], many[1])
    assert _is_published(_publish(_prepare(new_donor(), many[1:] + few)))


def test_public_figures_are_not_published_after_records_were_joined() -> None:
    many, few = _twelve_and_five()
    with graduates() as source:
        source.groups = {f"beneficiary:{person.pk}": ("2024",) for person in many}
        source.groups |= {f"beneficiary:{person.pk}": ("2025",) for person in few}
        draft = prepare_figures(staff(Role.SYSTEM_ADMIN), source.key, now=timezone.now())
        assert draft.figures["total"] == 17
        _join(few[0], few[1])
        with pytest.raises(ConflictError, match="were joined since these figures"):
            publish_figures(staff(Role.CONTENT_APPROVER), draft.pk, now=timezone.now())
        assert not _is_published(draft)
        del source.groups[f"beneficiary:{few[0].pk}"]
        again = prepare_figures(staff(Role.SYSTEM_ADMIN), source.key, now=timezone.now())
        assert _is_published(publish_figures(staff(Role.CONTENT_APPROVER), again.pk, now=timezone.now()))


@pytest.mark.parametrize("where", ["publications", "donors"])
def test_records_joined_while_publishing_waits_its_turn_are_noticed(monkeypatch: Any, where: str) -> None:
    people = students(12)

    def join_meanwhile() -> None:
        _join(people[0], people[1])
        lock_publications()

    with graduates() as source:
        source.groups = {f"beneficiary:{person.pk}": ("2025",) for person in people}
        public = prepare_figures(staff(Role.SYSTEM_ADMIN), source.key, now=timezone.now())
    draft = _prepare(new_donor(), people)
    publish: Callable[[], object] = partial(_publish, draft)
    if where == "publications":
        publish = partial(publish_figures, staff(Role.CONTENT_APPROVER), public.pk, now=timezone.now())
    monkeypatch.setattr(f"apps.{where}.services.snapshots.lock_publications", join_meanwhile)
    with pytest.raises(ConflictError, match="were joined since these figures"):
        publish()


@pytest.mark.parametrize("cohort", [SnapshotCohort, DonorSnapshotCohort])
def test_figures_that_never_noted_the_joins_are_not_published(cohort: type[CountedPeople]) -> None:
    for now in ("", "a" * 64):
        with pytest.raises(ConflictError, match="Prepare them again"):
            cohort(members={}).require_same_joins(now)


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
