"""Committees, the people who sit on them and what they decide."""

from __future__ import annotations

from datetime import timedelta
from functools import partial
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.domain.policy import Action, ScopeRef
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, SafeguardingAppointmentApproval
from apps.identity.services import grants, scopes
from apps.identity.services import safeguarding_custody as custody
from apps.identity.services.custody import refuse_own_appointee
from apps.platform.domain.errors import (
    CompartmentRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.models import AuditEvent, OutboxMessage, RestoreTombstone
from apps.platform.records import ExpectedVersion
from apps.platform.services.paging import Page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import OFFICE_ALLOWED_ROLES, GovernanceKind, Office
from apps.workspaces.domain.quorum import Choice, MotionCategory, MotionStatus, Tally, Threshold
from apps.workspaces.models import CommitteeMembership, CommitteeWorkspace
from apps.workspaces.services import committees, governance, memberships
from tests.conftest import grant, under
from tests.people import new_account, staff
from tests.workspaces.support import (
    Team,
    administrator,
    close,
    committee,
    committee_scope_of,
    compartment_member,
    current,
    custodians,
    member,
    motion,
    seat,
    vote,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]


def _appoint(by: AppUser, place: CommitteeWorkspace, person: AppUser, office: Office, **extra: object) -> object:
    wanted = memberships.Appointment(person.pk, office, **extra)  # type: ignore[arg-type]
    return memberships.appoint(by, place.pk, wanted, now=timezone.now())


def test_a_new_committee_shares_its_key_with_its_scope_and_has_nobody_on_it() -> None:
    by = administrator()
    place = committee(by, code="fin-1", name="Finance  committee")
    assert (place.code, place.name, place.version) == ("FIN-1", "Finance committee", 1)
    roster = memberships.list_members(by, place.pk, now=timezone.now())
    assert (roster.seats, roster.others_with_access) == ([], 0)


def test_a_code_address_or_name_belongs_to_one_committee() -> None:
    by = administrator()
    first = committee(by)
    for taken in ({"code": first.code}, {"slug": first.slug}, {"name": first.name.upper()}):
        with pytest.raises(ConflictError):
            committee(by, **taken)


@pytest.mark.parametrize(
    "wrong",
    [
        {"governance_kind": GovernanceKind.BOARD, "requires_dual_control_finance": False},
        {"quorum_count": 1},
        {"mandate_valid_until": timezone.now() + timedelta(days=5)},
        {"governance_kind": GovernanceKind.WORKING_GROUP},
    ],
)
def test_a_committee_must_follow_the_rules_of_its_kind(wrong: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        committee(**wrong)


def test_a_working_group_belongs_to_a_committee_and_has_none_of_its_own() -> None:
    by = administrator()
    parent = committee(by)
    group = committee(by, governance_kind=GovernanceKind.WORKING_GROUP, parent_workspace_id=parent.pk)
    assert group.parent_workspace_id == parent.pk
    with pytest.raises((ValidationError, ConflictError)):
        committee(by, governance_kind=GovernanceKind.WORKING_GROUP, parent_workspace_id=group.pk)


def test_only_an_administrator_sets_up_or_closes_a_committee() -> None:
    team = Team()
    with pytest.raises(PermissionDeniedError):
        committee(team.chair)
    with pytest.raises(PermissionDeniedError):
        committees.archive_workspace(team.chair, team.place.pk, "Done", expected=ExpectedVersion(1), now=timezone.now())


def test_a_closed_committee_stays_readable_and_does_nothing_more() -> None:
    team = Team()
    motion(team.member, team.place)
    committees.archive_workspace(
        administrator(), team.place.pk, "Work is done", expected=ExpectedVersion(1), now=timezone.now()
    )
    page = governance.list_motions(team.member, team.place.pk, cursor=None, limit=10, now=timezone.now())
    assert len(page.items) == 1
    with pytest.raises(ConflictError):
        motion(team.member, team.place)


def test_open_votes_end_with_their_committee() -> None:
    team, other = Team(), Team()
    items = [motion(team.chair, team.place) for _ in range(2)]
    decided, elsewhere = motion(team.chair, team.place), motion(other.chair, other.place)
    vote(team.member, items[0], Choice.AGAINST)
    for person in (team.chair, team.member, team.secretary):
        vote(person, decided)
    close(team.chair, decided)
    admin = administrator()
    committees.archive_workspace(admin, team.place.pk, "Done", expected=ExpectedVersion(1), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        for item in (*items, decided, elsewhere):
            item.refresh_from_db()
        event = AuditEvent.objects.get(action="workspace.archive", resource_id=str(team.place.pk))
    assert [(item.status, item.finalized_by_id) for item in items] == [(MotionStatus.WITHDRAWN, admin.pk)] * 2
    assert (items[0].votes_for, items[0].votes_against, items[0].version) == (0, 1, 2)
    assert (decided.status, elsewhere.status) == (MotionStatus.ADOPTED, MotionStatus.OPEN)
    assert sorted(event.metadata["withdrawn_motions"]) == sorted(str(item.pk) for item in items)


def test_a_group_whose_mandate_ran_out_is_closed_with_its_open_votes() -> None:
    parent, later = committee(), timezone.now() + timedelta(days=2)
    team = Team(
        committee(
            governance_kind=GovernanceKind.WORKING_GROUP,
            parent_workspace_id=parent.pk,
            mandate_valid_until=timezone.now() + timedelta(days=1),
        )
    )
    item = motion(team.chair, team.place)
    committees.archive_workspace(administrator(), team.place.pk, "Mandate over", expected=ExpectedVersion(1), now=later)
    with rls_transaction(SYSTEM_CONTEXT):
        item.refresh_from_db()
    assert item.status == MotionStatus.WITHDRAWN


@pytest.mark.security_authz
def test_someone_who_stood_aside_does_not_end_the_vote_by_closing_the_committee() -> None:
    team, admin, another = Team(), administrator(), administrator()
    held = seat(admin, team.place).role_grant
    item = motion(team.chair, team.place)
    with under(held):
        governance.stand_aside(
            current(admin), team.place.pk, item.pk, member_id=None, reason="Conflict", now=timezone.now()
        )
    with rls_transaction(SYSTEM_CONTEXT):
        oversight = RoleGrant.objects.get(user=admin, role=Role.ACCESS_ADMINISTRATOR)
    end = partial(
        committees.archive_workspace,
        workspace_id=team.place.pk,
        reason="Done",
        expected=ExpectedVersion(1),
        now=timezone.now(),
    )
    with under(oversight), pytest.raises(PermissionDeniedError, match="stood aside"):
        end(current(admin))
    assert end(another).archived_at is not None


def test_a_seat_and_its_access_begin_and_end_together() -> None:
    by, place = administrator(), committee()
    person = member(place, by=by)
    with rls_transaction(SYSTEM_CONTEXT):
        held = CommitteeMembership.objects.select_related("role_grant").get(user=person)
        assert (held.role_grant.role, held.role_grant.scope_id) == (Role.COMMITTEE_MEMBER, place.pk)
        assert held.role_grant.approved_by_id == by.pk
    before = current(person).authorization_revision
    memberships.remove(by, place.pk, held.pk, "Moved away", now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        held.refresh_from_db()
        assert held.ended_at is not None
        assert held.role_grant.__class__.objects.get(pk=held.role_grant_id).revoked_at is not None
        assert OutboxMessage.objects.filter(event_type="identity.grant_revoked").count() == 1
        assert RestoreTombstone.objects.filter(target_id=held.role_grant_id).exists()
        assert AuditEvent.objects.filter(action="workspace.member.remove", resource_id=str(held.pk)).exists()
    assert current(person).authorization_revision > before
    with pytest.raises(CompartmentRequiredError):
        committees.get_workspace(current(person), place.pk, now=timezone.now())


@pytest.mark.parametrize("office", list(Office))
def test_each_office_gives_the_role_that_fits_it(office: Office) -> None:
    held = seat(new_account(), committee(), office)
    with rls_transaction(SYSTEM_CONTEXT):
        assert RoleGrant.objects.get(pk=held.role_grant_id).role == OFFICE_ALLOWED_ROLES[office][0]
    assert held.voting_member is (office is not Office.OBSERVER)


def test_the_roles_of_the_offices_exist() -> None:
    names = {name for allowed in OFFICE_ALLOWED_ROLES.values() for name in allowed}
    assert names <= {role.value for role in Role}


def test_the_chair_fills_every_seat_but_their_own() -> None:
    team = Team()
    _appoint(team.chair, team.place, new_account(), Office.MEMBER)
    for person, office in ((new_account(), Office.CHAIR), (team.chair, Office.MEMBER)):
        with pytest.raises(PermissionDeniedError):
            _appoint(team.chair, team.place, person, office)
    for other in (team.secretary, team.member):
        with pytest.raises(PermissionDeniedError):
            _appoint(other, team.place, new_account(), Office.MEMBER)


def test_a_chair_cannot_fill_a_seat_of_another_committee() -> None:
    first, second = Team(), Team()
    with pytest.raises(NotFoundError):
        _appoint(first.chair, second.place, new_account(), Office.MEMBER)


def test_an_office_takes_no_role_that_does_not_fit_it() -> None:
    place = committee()
    for role in (Role.SYSTEM_ADMIN, Role.EXTERNAL_GUEST, Role.FINANCE_APPROVER):
        with pytest.raises(ValidationError):
            _appoint(administrator(), place, new_account(), Office.MEMBER, role=role)


def test_one_person_holds_one_seat_and_a_committee_has_one_chair() -> None:
    team = Team()
    for person, office in ((team.member, Office.REVIEWER), (new_account(), Office.CHAIR)):
        with pytest.raises(ConflictError):
            _appoint(administrator(), team.place, person, office)


def test_a_seat_that_lapsed_can_be_filled_again() -> None:
    place, person = committee(), new_account()
    first = seat(person, place, valid_until=timezone.now() + timedelta(days=5))
    past = timezone.now() - timedelta(days=1)
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(pk=first.role_grant_id).update(valid_from=past - timedelta(days=1), valid_until=past)
    assert seat(person, place).pk != first.pk


def test_access_in_a_working_group_ends_with_its_mandate() -> None:
    ends = timezone.now() + timedelta(days=20)
    group = committee(
        governance_kind=GovernanceKind.WORKING_GROUP, parent_workspace_id=committee().pk, mandate_valid_until=ends
    )
    held = seat(new_account(), group)
    with rls_transaction(SYSTEM_CONTEXT):
        assert RoleGrant.objects.get(pk=held.role_grant_id).valid_until == ends


def test_names_of_ordinary_members_are_for_those_who_may_see_the_directory() -> None:
    team = Team()
    outsider_view = {
        item.membership.user_id: item.name
        for item in memberships.list_members(team.member, team.place.pk, now=timezone.now()).seats
    }
    assert outsider_view[team.chair.pk]
    assert outsider_view[team.member.pk]


def test_someone_with_access_and_no_seat_is_counted() -> None:
    team = Team()
    grant(new_account(), Role.COMMITTEE_MEMBER, **committee_scope_of(team.place))
    assert memberships.list_members(team.chair, team.place.pk, now=timezone.now()).others_with_access == 1


def test_someone_invited_to_a_committee_can_be_given_a_seat() -> None:
    team, person = Team(), new_account()
    invited = grant(person, Role.COMMITTEE_MEMBER, **committee_scope_of(team.place))
    given = seat(person, team.place, by=team.chair)
    with rls_transaction(SYSTEM_CONTEXT):
        invited.refresh_from_db()
        event = AuditEvent.objects.get(action="workspace.member.appoint", resource_id=str(given.pk))
        announced = OutboxMessage.objects.filter(event_type="identity.grant_revoked", payload__grant_id=str(invited.pk))
        assert announced.count() == 1
    assert invited.revoked_at is not None
    assert given.role_grant_id != invited.pk
    assert event.metadata["replaced_grant_id"] == str(invited.pk)
    roster = memberships.list_members(current(team.chair), team.place.pk, now=timezone.now())
    assert roster.others_with_access == 0
    assert person.pk in {one.membership.user_id for one in roster.seats}


@pytest.mark.parametrize(("invited_days_ago", "is_refused"), [(8, False), (1, True)])
def test_a_seat_in_place_of_an_invitation_does_not_start_the_seven_days_again(
    invited_days_ago: int, is_refused: bool
) -> None:
    by, person, place, now = administrator(), new_account(), committee(), timezone.now()
    since = now - timedelta(days=invited_days_ago)
    invited: dict[str, Any] = {"approved_by": by, "created_at": since, "valid_from": since}
    grant(person, Role.COMMITTEE_MEMBER, **invited, **committee_scope_of(place))
    seat(person, place, by=by)
    where = ScopeRef(ScopeType.COMMITTEE, place.pk)
    check = partial(refuse_own_appointee, by, person, Action.WORKSPACE_APPOINT, now=timezone.now(), scope=where)
    if is_refused:
        with pytest.raises(PermissionDeniedError):
            check()
    else:
        check()


def test_a_seat_with_another_role_leaves_earlier_access_as_it_is() -> None:
    team, person = Team(), new_account()
    invited = grant(person, Role.COMMITTEE_MEMBER, **committee_scope_of(team.place))
    given = seat(person, team.place, Office.OBSERVER, by=team.chair)
    with rls_transaction(SYSTEM_CONTEXT):
        invited.refresh_from_db()
        roles = set(RoleGrant.objects.filter(user=person, revoked_at__isnull=True).values_list("role", flat=True))
        event = AuditEvent.objects.get(action="workspace.member.appoint", resource_id=str(given.pk))
    assert invited.revoked_at is None
    assert roles == {Role.COMMITTEE_MEMBER, Role.COMMITTEE_OBSERVER}
    assert "replaced_grant_id" not in event.metadata
    assert memberships.list_members(current(team.chair), team.place.pk, now=timezone.now()).others_with_access == 1


def test_a_seat_does_not_quietly_take_safeguarding_clearance_away() -> None:
    place, person = committee(), new_account()
    cleared = grant(person, Role.COMMITTEE_MEMBER, has_safeguarding_grant=True, **committee_scope_of(place))
    with pytest.raises(ConflictError):
        seat(person, place)
    with rls_transaction(SYSTEM_CONTEXT):
        cleared.refresh_from_db()
    assert cleared.revoked_at is None


def test_an_appointment_that_fails_leaves_the_access_as_it_was() -> None:
    team, person = Team(), new_account()
    invited = grant(person, Role.COMMITTEE_MEMBER, **committee_scope_of(team.place))
    with pytest.raises(ConflictError):
        seat(person, team.place, Office.CHAIR)
    with rls_transaction(SYSTEM_CONTEXT):
        invited.refresh_from_db()
    assert invited.revoked_at is None


def test_the_votes_decide_a_motion() -> None:
    team = Team()
    item = motion(team.member, team.place)
    vote(team.member, item)
    vote(team.secretary, item)
    assert vote(team.chair, item, Choice.AGAINST).tally == Tally(2, 1, 0)
    done = close(team.chair, item)
    assert (done.motion.status, done.motion.version) == (MotionStatus.ADOPTED, 2)
    assert (done.motion.votes_for, done.motion.votes_against) == (2, 1)
    with pytest.raises(ConflictError):
        close(team.chair, item, version=2)
    with pytest.raises(ConflictError):
        vote(team.member, item)


@pytest.mark.parametrize(
    ("threshold", "tally", "carried"),
    [
        (Threshold.SIMPLE, Tally(2, 1, 0), True),
        (Threshold.SIMPLE, Tally(1, 1, 3), False),
        (Threshold.SIMPLE, Tally(0, 0, 3), False),
        (Threshold.TWO_THIRDS, Tally(2, 1, 0), True),
        (Threshold.TWO_THIRDS, Tally(3, 2, 0), False),
        (Threshold.TWO_THIRDS, Tally(0, 0, 4), False),
    ],
)
def test_what_counts_as_a_majority(threshold: Threshold, tally: Tally, carried: bool) -> None:
    assert tally.carries(threshold) is carried


def test_too_few_votes_decide_nothing() -> None:
    team = Team()
    item = motion(team.member, team.place)
    vote(team.member, item)
    with pytest.raises(ConflictError, match="must vote"):
        close(team.chair, item)
    assert close(team.member, item, withdraw=True).motion.status == MotionStatus.WITHDRAWN


def test_a_vote_is_cast_once_by_someone_entitled_to_it() -> None:
    team = Team()
    item = motion(team.member, team.place)
    observer = member(team.place, Office.OBSERVER)
    vote(team.member, item)
    with pytest.raises(ConflictError):
        vote(team.member, item, Choice.AGAINST)
    with pytest.raises(PermissionDeniedError):
        vote(observer, item)
    assert governance.get_motion(observer, item.pk, now=timezone.now()).tally == Tally(1, 0, 0)


def test_a_vote_of_someone_who_stands_aside_or_left_stops_counting() -> None:
    team = Team()
    item = motion(team.member, team.place)
    for person in (team.member, team.secretary, team.chair):
        vote(person, item)
    governance.stand_aside(
        team.member, team.place.pk, item.pk, member_id=None, reason="My employer sells it", now=timezone.now()
    )
    with rls_transaction(SYSTEM_CONTEXT):
        left = CommitteeMembership.objects.get(user=team.secretary)
    memberships.remove(administrator(), team.place.pk, left.pk, "Left", now=timezone.now())
    assert governance.get_motion(team.chair, item.pk, now=timezone.now()).tally == Tally(1, 0, 0)
    with pytest.raises(ConflictError):
        close(team.chair, item)


def test_a_member_who_changes_office_keeps_the_vote_they_cast() -> None:
    place = committee()
    chair, person = member(place, Office.CHAIR), member(place)
    item = motion(chair, place)
    vote(person, item)
    with rls_transaction(SYSTEM_CONTEXT):
        earlier = CommitteeMembership.objects.get(user=person)
    memberships.remove(administrator(), place.pk, earlier.pk, "Becomes secretary", now=timezone.now())
    seat(person, place, Office.SECRETARY)
    with pytest.raises(ConflictError):
        vote(current(person), item)
    vote(chair, item)
    decided = close(chair, item)
    assert (decided.motion.status, decided.tally) == ("adopted", Tally(2, 0, 0))


@pytest.mark.production_database
def test_a_vote_lost_while_the_motion_closes_asks_for_another_look(monkeypatch: pytest.MonkeyPatch) -> None:
    team = Team()
    item = motion(team.member, team.place)
    for person in (team.member, team.secretary, team.chair):
        vote(person, item)
    monkeypatch.setattr(governance, "count_votes", lambda *_: Tally(4, 0, 0))
    with pytest.raises(ConflictError, match="Load the motion again"):
        close(team.chair, item)


def test_someone_who_stood_aside_cannot_vote_and_only_a_lead_can_name_another() -> None:
    team = Team()
    item = motion(team.member, team.place)
    with pytest.raises(PermissionDeniedError):
        governance.stand_aside(
            team.member, team.place.pk, item.pk, member_id=team.chair.pk, reason="Conflict", now=timezone.now()
        )
    governance.stand_aside(
        team.chair, team.place.pk, item.pk, member_id=team.member.pk, reason="Conflict", now=timezone.now()
    )
    with pytest.raises(PermissionDeniedError):
        vote(team.member, item)


@pytest.mark.security_authz
def test_only_the_person_who_voted_can_take_their_vote_out_of_the_count() -> None:
    team = Team()
    item = motion(team.chair, team.place)
    vote(team.member, item, Choice.AGAINST)
    aside = partial(governance.stand_aside, reason="Conflict", now=timezone.now())
    for lead in (team.chair, team.secretary):
        with pytest.raises(PermissionDeniedError, match="only they"):
            aside(lead, team.place.pk, item.pk, member_id=team.member.pk)
    assert governance.get_motion(team.chair, item.pk, now=timezone.now()).tally == Tally(0, 1, 0)
    aside(team.member, team.place.pk, item.pk, member_id=team.member.pk)
    assert governance.get_motion(team.chair, item.pk, now=timezone.now()).tally == Tally(0, 0, 0)


@pytest.mark.security_authz
def test_a_chair_cannot_end_the_seat_of_someone_whose_vote_is_still_counted() -> None:
    team = Team()
    item = motion(team.chair, team.place)
    vote(team.member, item, Choice.AGAINST)
    with rls_transaction(SYSTEM_CONTEXT):
        held = CommitteeMembership.objects.get(user=team.member)
    end = partial(
        memberships.remove, workspace_id=team.place.pk, membership_id=held.pk, note="Left", now=timezone.now()
    )
    with pytest.raises(ConflictError, match="still open"):
        end(team.chair)
    for person in (team.chair, team.secretary):
        vote(person, item)
    close(team.chair, item)
    assert end(team.chair).membership.ended_at is not None


@pytest.mark.security_authz
def test_someone_who_stood_aside_decides_nothing_about_the_motion() -> None:
    team = Team()
    item = motion(team.chair, team.place)
    aside = partial(governance.stand_aside, reason="Conflict", now=timezone.now())
    aside(team.chair, team.place.pk, item.pk, member_id=None)
    with pytest.raises(PermissionDeniedError, match="stood aside"):
        aside(team.chair, team.place.pk, item.pk, member_id=team.member.pk)
    for person in (team.member, team.secretary):
        vote(person, item)
    for withdraw in (False, True):
        with pytest.raises(PermissionDeniedError, match="stood aside"):
            close(team.chair, item, withdraw=withdraw)
    assert close(team.secretary, item).motion.status == MotionStatus.ADOPTED


def test_a_second_person_closes_a_vote_about_money() -> None:
    team = Team()
    item = motion(team.chair, team.place, MotionCategory.FINANCE)
    vote(team.member, item)
    vote(team.secretary, item)
    with pytest.raises(PermissionDeniedError):
        close(team.chair, item)
    assert close(team.secretary, item).motion.status == MotionStatus.ADOPTED


def test_closing_a_vote_needs_the_latest_version_and_a_lead() -> None:
    team = Team()
    item = motion(team.member, team.place)
    with pytest.raises(PreconditionFailedError):
        close(team.chair, item, version=4)
    with pytest.raises(PermissionDeniedError):
        close(team.member, item)


@pytest.mark.security_authz
def test_a_committee_sees_nothing_of_another() -> None:
    first, second = Team(), Team()
    item = motion(first.member, first.place)
    for ask in (
        lambda: committees.get_workspace(second.chair, first.place.pk, now=timezone.now()),
        lambda: governance.get_motion(second.chair, item.pk, now=timezone.now()),
        lambda: memberships.list_members(second.chair, first.place.pk, now=timezone.now()),
        lambda: vote(second.chair, item),
    ):
        with pytest.raises(NotFoundError):
            ask()


@pytest.mark.security_authz
@pytest.mark.parametrize("role", [Role.SYSTEM_ADMIN, Role.ACCESS_ADMINISTRATOR, Role.LEADERSHIP_COORDINATOR])
def test_overseers_see_that_a_committee_exists_and_not_what_it_decides(role: Role) -> None:
    team = Team()
    item = motion(team.member, team.place)
    overseer = staff(role)
    assert committees.get_workspace(overseer, team.place.pk, now=timezone.now()).pk == team.place.pk
    with pytest.raises(PermissionDeniedError):
        governance.list_motions(overseer, team.place.pk, cursor=None, limit=10, now=timezone.now())
    with pytest.raises(NotFoundError):
        governance.get_motion(overseer, item.pk, now=timezone.now())


@pytest.mark.security_authz
def test_a_safeguarding_committee_is_known_only_to_those_cleared_for_it() -> None:
    pair = custodians()
    hidden = committee(pair[0], is_safeguarding_compartment=True)
    assert hidden.default_sensitivity_tier == "safeguarding"
    person = compartment_member(hidden, pair)
    assert committees.get_workspace(person, hidden.pk, now=timezone.now()).pk == hidden.pk
    for outsider in (pair[0], administrator(), Team().chair):
        with pytest.raises(NotFoundError):
            committees.get_workspace(outsider, hidden.pk, now=timezone.now())
        page = committees.list_workspaces(outsider, cursor=None, limit=100, now=timezone.now())
        assert hidden.pk not in {row.pk for row in page.items}


@pytest.mark.security_authz
def test_no_list_names_a_safeguarding_committee_to_someone_not_cleared_for_it() -> None:
    pair = custodians()
    hidden = committee(pair[0], is_safeguarding_compartment=True)
    compartment_member(hidden, pair)
    outsider = staff(Role.SYSTEM_ADMIN)
    now, page = timezone.now(), Page(limit=100)

    def named(person: AppUser) -> list[bool]:
        return [
            hidden.pk in {row.pk for row in scopes.list_scopes(person, page, now=now).items},
            hidden.pk in {row.scope_id for row in grants.list_grants(person, page, now=now).items},
            hidden.pk in {row.scope_id for row in custody.list_appointments(person, page, now=now).items},
        ]

    assert named(outsider) == [False, False, False]
    assert named(pair[1]) == [True, True, True]
    with rls_transaction(SYSTEM_CONTEXT):
        appointment = SafeguardingAppointmentApproval.objects.get(scope_id=hidden.pk)
    with pytest.raises(NotFoundError):
        custody.get_appointment(outsider, appointment.pk, now=now)
    # Whoever proposed it knows already
    assert custody.get_appointment(pair[0], appointment.pk, now=now).pk == appointment.pk


@pytest.mark.security_authz
def test_access_without_clearance_tells_nothing_of_a_safeguarding_committee() -> None:
    hidden, person = committee(is_safeguarding_compartment=True), new_account()
    grant(person, Role.COMMITTEE_MEMBER, **committee_scope_of(hidden))
    assert committees.own_workspaces(current(person), now=timezone.now()) == []


@pytest.mark.security_authz
def test_the_chair_of_a_safeguarding_committee_clears_nobody() -> None:
    pair = custodians()
    hidden = committee(pair[0], is_safeguarding_compartment=True)
    chair = compartment_member(hidden, pair, Office.CHAIR)
    with pytest.raises(PermissionDeniedError):
        seat(new_account(), hidden, Office.MEMBER, chair)


def test_a_working_group_of_a_safeguarding_committee_handles_safeguarding_too() -> None:
    pair = custodians()
    hidden = committee(pair[1], is_safeguarding_compartment=True)
    with pytest.raises(ValidationError):
        committee(pair[1], governance_kind=GovernanceKind.WORKING_GROUP, parent_workspace_id=hidden.pk)


def test_closing_a_committee_does_not_give_away_a_hidden_working_group() -> None:
    admin, place = administrator(), committee()
    committee(
        admin,
        governance_kind=GovernanceKind.WORKING_GROUP,
        parent_workspace_id=place.pk,
        is_safeguarding_compartment=True,
    )
    closed = committees.archive_workspace(admin, place.pk, "Done", expected=ExpectedVersion(1), now=timezone.now())
    assert closed.archived_at is not None


def test_someone_finds_every_committee_they_can_open_before_choosing_one() -> None:
    first, second, person = committee(), committee(), new_account()
    seat(person, first)
    seat(person, second, Office.SECRETARY)
    found = committees.own_workspaces(current(person), now=timezone.now())
    assert {(item.workspace.pk, item.seat.office if item.seat else "") for item in found} == {
        (first.pk, "member"),
        (second.pk, "secretary"),
    }
