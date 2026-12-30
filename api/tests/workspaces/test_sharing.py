"""What one committee shows to another or to a guest, and what the shared calendar gives away."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import (
    CompartmentRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import GovernanceKind, Office
from apps.workspaces.domain.sharing import (
    CONTACT_COOLDOWN_DAYS,
    MIN_LOAD_CHECK,
    AccessMode,
    ContactChannel,
    LinkKind,
    LinkStatus,
    ResourceType,
)
from apps.workspaces.models import BeneficiaryContactLoad, CommitteeMotion, SchoolActivityWindow, WorkspaceResourcePin
from apps.workspaces.services import collaborations, committees, coordination, governance
from tests.people import new_account, new_beneficiary, new_school
from tests.workspaces.support import (
    Team,
    administrator,
    committee,
    compartment_member,
    contact,
    current,
    custodians,
    member,
    motion,
    proposal,
    share,
    visit,
    vote,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]


def _sees(person: AppUser, item: CommitteeMotion) -> bool:
    try:
        governance.get_motion(person, item.pk, now=timezone.now())
    except NotFoundError:
        return False
    return True


def test_three_people_agree_before_another_committee_sees_a_record() -> None:
    source, target = Team(), Team()
    item = motion(source.member, source.place)
    now = timezone.now()
    link = collaborations.propose_link(source.member, proposal(source.place, target.place, item), now=now).link
    with pytest.raises(NotFoundError):
        collaborations.get_link(target.chair, link.pk, now=now)
    for person in (source.member, target.chair):
        with pytest.raises((PermissionDeniedError, NotFoundError)):
            collaborations.approve_source(person, link.pk, expected=ExpectedVersion(1), now=now)
    collaborations.approve_source(source.chair, link.pk, expected=ExpectedVersion(1), now=now)
    assert not _sees(target.member, item)
    with pytest.raises(PermissionDeniedError):
        collaborations.accept_target(target.member, link.pk, expected=ExpectedVersion(2), now=now)
    opened = collaborations.accept_target(target.chair, link.pk, expected=ExpectedVersion(2), now=now)
    assert opened.status == LinkStatus.ACTIVE
    assert _sees(target.member, item)


def test_sharing_ends_with_the_committee_that_shared_and_not_with_the_one_that_reads() -> None:
    source, target = Team(), Team()
    item = motion(source.member, source.place)
    link = share(source, target, item).link

    def shown_after_closing(team: Team) -> str:
        committees.archive_workspace(
            administrator(), team.place.pk, "Work is done", expected=ExpectedVersion(1), now=timezone.now()
        )
        return collaborations.get_link(target.chair, link.pk, now=timezone.now()).status

    assert shown_after_closing(target) == LinkStatus.ACTIVE
    assert _sees(target.member, item)
    assert shown_after_closing(source) == "expired"
    assert not _sees(target.member, item)


def test_the_proposer_cannot_also_approve() -> None:
    source, target = Team(), Team()
    item, now = motion(source.chair, source.place), timezone.now()
    link = collaborations.propose_link(source.chair, proposal(source.place, target.place, item), now=now).link
    with pytest.raises(PermissionDeniedError):
        collaborations.approve_source(source.chair, link.pk, expected=ExpectedVersion(1), now=now)


def test_a_committee_that_sees_a_record_learns_the_outcome_and_no_names() -> None:
    source, target = Team(), Team()
    item = motion(source.member, source.place)
    vote(source.member, item)
    share(source, target, item)
    seen = governance.get_motion(target.member, item.pk, now=timezone.now())
    assert seen.is_shared
    assert (seen.names, seen.own_choice, seen.recused_ids, seen.tally.cast) == ({}, None, frozenset(), 0)
    with pytest.raises(NotFoundError):
        vote(target.member, item)


@pytest.mark.security_authz
def test_what_is_shared_with_a_committee_goes_no_further() -> None:
    first, second, third = Team(), Team(), Team()
    item, own = motion(first.member, first.place), motion(second.member, second.place)
    share(first, second, item)
    share(second, third, own)
    assert _sees(third.member, own)
    assert not _sees(third.member, item)
    with pytest.raises(ValidationError):
        collaborations.propose_link(second.member, proposal(second.place, third.place, item), now=timezone.now())
    links = collaborations.list_links(third.member, cursor=None, limit=20, now=timezone.now()).items
    assert [view.link.source_committee_id for view in links] == [second.place.pk]


@pytest.mark.parametrize("side", ["source", "target"])
def test_either_committee_ends_it_alone_and_at_once(side: str) -> None:
    teams = {"source": Team(), "target": Team()}
    item = motion(teams["source"].member, teams["source"].place)
    link = share(teams["source"], teams["target"], item).link
    collaborations.revoke_link(teams[side].chair, link.pk, "", now=timezone.now())
    assert not _sees(teams["target"].member, item)
    with pytest.raises(ConflictError):
        collaborations.revoke_link(teams[side].chair, link.pk, "", now=timezone.now())


def test_sharing_ends_by_itself() -> None:
    source, target = Team(), Team()
    item = motion(source.member, source.place)
    share(source, target, item)
    later = timezone.now() + timedelta(days=31)
    with pytest.raises(NotFoundError):
        governance.get_motion(target.member, item.pk, now=later)
    (view,) = collaborations.list_links(target.member, cursor=None, limit=5, now=later).items
    assert (view.status, view.motion) == ("expired", None)


def test_a_proposal_is_bounded_and_names_what_it_shares() -> None:
    source, target = Team(), Team()
    item = motion(source.member, source.place)
    good = proposal(source.place, target.place, item)
    from dataclasses import replace

    for wrong in (
        replace(good, days=181),
        replace(good, resource_id=None),
        replace(good, link_type=LinkKind.JOINT_CHANNEL),
        replace(good, target_code="NO-SUCH"),
        replace(good, target_code=source.place.code),
        replace(good, purpose=" "),
    ):
        with pytest.raises(ValidationError):
            collaborations.propose_link(source.member, wrong, now=timezone.now())


@pytest.mark.security_authz
def test_a_safeguarding_committee_and_others_cannot_share_or_learn_of_each_other() -> None:
    pair, open_team = custodians(), Team()
    hidden = committee(pair[0], is_safeguarding_compartment=True)
    cleared = compartment_member(hidden, pair)
    secret, item = motion(cleared, hidden), motion(open_team.member, open_team.place)
    with pytest.raises(ValidationError) as unknown:
        collaborations.propose_link(open_team.member, proposal(open_team.place, hidden, item), now=timezone.now())
    from dataclasses import replace

    with pytest.raises(ValidationError) as missing:
        collaborations.propose_link(
            open_team.member,
            replace(proposal(open_team.place, hidden, item), target_code="NO-SUCH"),
            now=timezone.now(),
        )
    assert str(unknown.value) == str(missing.value)
    with pytest.raises(ValidationError):
        collaborations.propose_link(cleared, proposal(hidden, open_team.place, secret), now=timezone.now())


def _pin(
    team: Team,
    guest: AppUser,
    item: CommitteeMotion | SchoolActivityWindow,
    mode: AccessMode = AccessMode.READ,
    days: int = 30,
) -> collaborations.GuestPin:
    kind = ResourceType.COMMITTEE_MOTION if isinstance(item, CommitteeMotion) else ResourceType.SCHOOL_ACTIVITY_WINDOW
    return collaborations.pin_for_guest(
        team.chair,
        team.place.pk,
        guest_id=guest.pk,
        resource_type=kind,
        resource_id=item.pk,
        access_mode=mode,
        days=days,
        now=timezone.now(),
    )


@pytest.mark.security_authz
def test_a_guest_opens_the_pinned_record_and_nothing_else() -> None:
    team, guest = Team(), new_account()
    shown, kept = motion(team.member, team.place), motion(team.member, team.place)
    pin = _pin(team, guest, shown)
    guest = current(guest)
    assert _sees(guest, shown)
    assert not _sees(guest, kept)
    assert [found.pin.pk for found in collaborations.pinned_records(guest, now=timezone.now())] == [pin.pin.pk]
    with pytest.raises(NotFoundError):
        committees.get_workspace(guest, team.place.pk, now=timezone.now())
    with pytest.raises(NotFoundError):
        vote(guest, shown)


def test_a_guest_loses_everything_when_the_last_pin_or_the_time_ends() -> None:
    team, guest = Team(), new_account()
    item = motion(team.member, team.place)
    pin = _pin(team, guest, item)
    guest = current(guest)
    later = timezone.now() + timedelta(days=31)
    assert collaborations.pinned_records(guest, now=later) == []
    collaborations.unpin_guest(team.chair, team.place.pk, pin.pin.pk, now=timezone.now())
    with pytest.raises(CompartmentRequiredError):
        _sees(current(guest), item)
    with rls_transaction(SYSTEM_CONTEXT):
        assert RoleGrant.objects.get(user=guest, role=Role.EXTERNAL_GUEST.value).revoked_at is not None


def test_each_record_stays_open_to_a_guest_only_for_the_days_the_chair_gave() -> None:
    team, guest = Team(), new_account()
    lasting, brief = motion(team.member, team.place), motion(team.member, team.place)
    _pin(team, guest, lasting)
    first = _pin(team, guest, brief, days=1)
    guest, tomorrow = current(guest), timezone.now() + timedelta(days=1, minutes=1)
    assert first.until is not None
    assert first.until < tomorrow
    assert {found.pin.resource_id for found in collaborations.pinned_records(guest, now=tomorrow)} == {lasting.pk}
    with pytest.raises(NotFoundError):
        governance.get_motion(guest, brief.pk, now=tomorrow)
    with rls_transaction(SYSTEM_CONTEXT):
        WorkspaceResourcePin.objects.filter(pk=first.pin.pk).update(revoked_at=timezone.now())
    # No longer than the access the guest already has
    again = _pin(team, guest, brief, days=80)
    with rls_transaction(SYSTEM_CONTEXT):
        assert again.until == RoleGrant.objects.get(user=guest).valid_until


def test_a_guest_never_outstays_the_chair() -> None:
    place, guest = committee(), new_account()
    soon = timezone.now() + timedelta(days=5)
    chair = member(place, Office.CHAIR, valid_until=soon)
    item, second = motion(chair, place), motion(chair, place)

    def pin(record: CommitteeMotion, days: int) -> object:
        return collaborations.pin_for_guest(
            chair,
            place.pk,
            guest_id=guest.pk,
            resource_type=ResourceType.COMMITTEE_MOTION,
            resource_id=record.pk,
            access_mode=AccessMode.READ,
            days=days,
            now=timezone.now(),
        )

    pin(item, 4)
    with pytest.raises(ValidationError, match="cannot outlast"):
        pin(second, 30)


def test_only_the_chair_shows_a_record_to_a_guest_and_only_the_committees_own() -> None:
    team, other, guest = Team(), Team(), new_account()
    item, foreign = motion(team.member, team.place), motion(other.member, other.place)
    with pytest.raises(PermissionDeniedError):
        collaborations.pin_for_guest(
            team.secretary,
            team.place.pk,
            guest_id=guest.pk,
            resource_type=ResourceType.COMMITTEE_MOTION,
            resource_id=item.pk,
            access_mode=AccessMode.READ,
            days=30,
            now=timezone.now(),
        )
    with pytest.raises(ValidationError):
        _pin(team, guest, foreign)
    with pytest.raises(ValidationError):
        _pin(team, guest, item, AccessMode.WRITE)


def test_nobody_is_a_guest_of_the_committee_they_sit_on() -> None:
    team = Team()
    item = motion(team.member, team.place)
    with pytest.raises(ConflictError, match="sits on the committee"):
        _pin(team, team.secretary, item)


def test_a_guest_changes_a_visit_only_when_the_pin_says_so() -> None:
    team = Team()
    window = visit(team.member, team.place)
    reader, writer = new_account(), new_account()
    _pin(team, reader, window)
    _pin(team, writer, window, AccessMode.WRITE)
    with pytest.raises(PermissionDeniedError):
        coordination.change_window(
            current(reader), window.pk, {"title": "Mine"}, expected=ExpectedVersion(1), now=timezone.now()
        )
    changed = coordination.change_window(
        current(writer), window.pk, {"title": "Moved"}, expected=ExpectedVersion(1), now=timezone.now()
    )
    assert (changed.title, changed.version) == ("Moved", 2)


def _calendar(person: AppUser, window: SchoolActivityWindow) -> coordination.SchoolCalendar:
    day = timedelta(days=1)
    return coordination.school_calendar(
        person,
        window.school_id,
        starts_at=window.starts_at - day,
        ends_at=window.ends_at + day,
        now=timezone.now(),
    )


@pytest.mark.security_authz
def test_others_learn_when_a_school_is_busy_and_nothing_more() -> None:
    first, second, third = Team(), Team(), Team()
    school = new_school().pk
    one, two = visit(first.member, first.place, school), visit(second.member, second.place, school)
    seen = _calendar(third.member, one)
    assert seen.own == []
    # Two visits that overlap read as one, so nobody can count the committees behind it.
    assert [(slot.starts_at, slot.ends_at) for slot in seen.busy] == [(one.starts_at, two.ends_at)]
    assert [row.pk for row in _calendar(first.member, one).own] == [one.pk]


def test_a_cancelled_visit_frees_the_school_and_stays_cancelled() -> None:
    team, other = Team(), Team()
    window = visit(team.member, team.place)
    coordination.change_window(
        team.member, window.pk, {"state": "cancelled"}, expected=ExpectedVersion(1), now=timezone.now()
    )
    assert _calendar(other.member, window).busy == []
    with pytest.raises(ConflictError):
        coordination.change_window(
            team.member, window.pk, {"state": "planned"}, expected=ExpectedVersion(2), now=timezone.now()
        )


def test_contacts_of_any_committee_count_and_none_is_named() -> None:
    first, second = Team(), Team()
    school = new_school()
    people = [new_beneficiary(school, f"Person {number}") for number in range(5)]
    today = timezone.localdate()
    ids = [row.pk for row in people]
    assert contact(first, *people[:2]) == 2
    found = coordination.check_contacts(second.member, ids, today + timedelta(days=1), now=timezone.now())
    clear = today + timedelta(days=CONTACT_COOLDOWN_DAYS)
    assert (found.total_checked, found.in_cooldown_count, found.next_clear_date) == (5, 2, clear)
    later = coordination.check_contacts(second.member, ids, clear, now=timezone.now())
    assert (later.in_cooldown_count, later.next_clear_date) == (0, None)


@pytest.mark.security_authz
def test_a_safeguarding_committee_leaves_no_trace_on_the_shared_calendar() -> None:
    pair = custodians()
    hidden = committee(pair[0], is_safeguarding_compartment=True)
    cleared = compartment_member(hidden, pair)
    with pytest.raises(ConflictError):
        visit(cleared, hidden)
    with pytest.raises(ConflictError):
        coordination.record_contacts(
            cleared,
            hidden.pk,
            [new_beneficiary(new_school()).pk],
            channel=ContactChannel.VISIT,
            contact_on=timezone.localdate(),
            now=timezone.now(),
        )


@pytest.mark.security_authz
def test_a_count_of_contacts_is_never_about_fewer_than_five_people() -> None:
    team, school, now = Team(), new_school(), timezone.now()
    people = [new_beneficiary(school, f"Person {number}") for number in range(MIN_LOAD_CHECK)]
    ids = [row.pk for row in people]
    contact(team, people[0])

    def asked(among: list[uuid.UUID]) -> int:
        return coordination.check_contacts(team.member, among, timezone.localdate(), now=now).in_cooldown_count

    assert asked(ids) == 1
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=ids[-1]).update(archived_at=now, archive_reason="Left the programme")
        duplicate = new_beneficiary(school)
        Beneficiary.objects.filter(pk=duplicate.pk).update(
            archived_at=now, archive_reason="Merged as a duplicate.", merged_into=people[0]
        )
    for among in (ids[:1], ids, [*ids[:-1], duplicate.pk], [*ids[:-1], uuid.uuid4()]):
        with pytest.raises(ValidationError, match="at least 5"):
            asked(among)
    group = [*ids[:-1], new_beneficiary(school).pk]
    assert asked(group) == 1
    both = coordination.check_contacts(team.member, [*group, duplicate.pk], timezone.localdate(), now=now)
    assert (both.total_checked, both.in_cooldown_count) == (5, 1)


def test_no_contact_is_recorded_with_an_archived_person() -> None:
    team, school = Team(), new_school()
    active, archived = new_beneficiary(school), new_beneficiary(school)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=archived.pk).update(archived_at=timezone.now(), archive_reason="Left")
    with pytest.raises(NotFoundError):
        contact(team, active, archived)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not BeneficiaryContactLoad.objects.exists()
    assert contact(team, active) == 1


def test_someone_without_a_committee_cannot_ask_about_contacts() -> None:
    outsider = member(committee(), Office.OBSERVER)
    with pytest.raises(PermissionDeniedError):
        coordination.check_contacts(
            outsider, [new_beneficiary(new_school()).pk], timezone.localdate(), now=timezone.now()
        )


def test_a_working_group_opens_to_its_committee_only_with_access_to_what_is_below() -> None:
    from tests.conftest import grant
    from tests.workspaces.support import committee_scope_of

    parent = Team()
    group = Team(committee(governance_kind=GovernanceKind.WORKING_GROUP, parent_workspace_id=parent.place.pk))
    item = motion(group.member, group.place)
    assert not _sees(parent.member, item)
    wider = new_account()
    grant(wider, Role.COMMITTEE_MEMBER, include_descendants=True, **committee_scope_of(parent.place))
    assert _sees(wider, item)
