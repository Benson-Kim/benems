"""The database's own rules for committees, checked as the role the application connects with."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.models import Model
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import OFFICE_ALLOWED_ROLES, Office
from apps.workspaces.domain.quorum import Choice
from apps.workspaces.domain.sharing import (
    CONTACT_COOLDOWN_DAYS,
    MIN_LOAD_CHECK,
    AccessMode,
    ContactChannel,
    LinkKind,
    PinnableType,
    ResourceType,
)
from apps.workspaces.models import (
    BeneficiaryContactLoad,
    CommitteeConflictRecusal,
    CommitteeMembership,
    CommitteeMotion,
    CommitteeVote,
    CommitteeWorkspace,
    CrossCommitteeCollaborationLink,
    SchoolActivityWindow,
    WorkspaceResourcePin,
)
from apps.workspaces.services import access, collaborations
from tests.conftest import as_probe, context_of, grant
from tests.people import new_account, new_beneficiary, new_school, staff
from tests.workspaces.support import (
    Team,
    committee,
    committee_scope_of,
    compartment_member,
    contact,
    current,
    custodians,
    motion,
    refused_by_database,
    share,
    visit,
    vote,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.production_database,
    pytest.mark.usefixtures("probe_role"),
]
RECORDS: tuple[type[Model], ...] = (
    CommitteeWorkspace,
    CommitteeMembership,
    WorkspaceResourcePin,
    CrossCommitteeCollaborationLink,
    CommitteeConflictRecusal,
    CommitteeMotion,
    CommitteeVote,
    SchoolActivityWindow,
    BeneficiaryContactLoad,
)


def _seen(person: AppUser, model: type[Model], chosen: RoleGrant | None = None) -> set[Any]:
    context = context_of(person, chosen)
    with as_probe(context):
        return set(model._default_manager.values_list("pk", flat=True))


def _system(statement: Callable[[], object]) -> Callable[[], object]:
    def run() -> object:
        with rls_transaction(SYSTEM_CONTEXT):
            return statement()

    return run


def test_every_table_forces_its_rules() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relname FROM pg_class WHERE relname = ANY (%s) AND relrowsecurity AND relforcerowsecurity",
            [[model._meta.db_table for model in RECORDS]],
        )
        assert len(cursor.fetchall()) == len(RECORDS)


def test_the_rules_name_the_roles_and_days_the_server_uses() -> None:
    from apps.workspaces.db import row_access

    assert set(row_access.MEMBERS) == {role.value for role in access.MEMBERS}
    assert set(row_access.WORKERS) == {role.value for role in access.WORKERS}
    assert set(row_access.OVERSEERS) == {role.value for role in access.OVERSEERS}
    assert (row_access.COOLDOWN_DAYS, row_access.SMALLEST_GROUP) == (CONTACT_COOLDOWN_DAYS, MIN_LOAD_CHECK)


def test_no_actor_sees_nothing() -> None:
    team = Team()
    motion(team.member, team.place)
    for model in RECORDS:
        with as_probe(None):
            assert not model._default_manager.exists()


def test_a_committee_reads_its_own_rows_and_none_of_another() -> None:
    first, second = Team(), Team()
    item = motion(first.member, first.place)
    vote(first.member, item)
    visit(first.member, first.place)
    assert _seen(first.member, CommitteeMotion) == {item.pk}
    for model in RECORDS:
        theirs = _seen(second.member, model)
        assert first.place.pk not in theirs
        if model not in (CommitteeWorkspace, CommitteeMembership):
            assert not theirs
    assert len(_seen(second.member, CommitteeMembership)) == 3


def test_a_link_never_carries_a_record_to_a_third_committee() -> None:
    first, second, third = Team(), Team(), Team()
    item, own = motion(first.member, first.place), motion(second.member, second.place)
    share(first, second, item)
    share(second, third, own)
    assert _seen(second.member, CommitteeMotion) == {item.pk, own.pk}
    assert _seen(third.member, CommitteeMotion) == {own.pk}


def test_an_administrator_without_clearance_reads_no_motion_vote_or_safeguarding_committee() -> None:
    pair, team = custodians(), Team()
    hidden = committee(pair[0], is_safeguarding_compartment=True)
    cleared = compartment_member(hidden, pair)
    vote(cleared, motion(cleared, hidden))
    vote(team.member, motion(team.member, team.place))
    admin = staff(Role.SYSTEM_ADMIN)
    assert _seen(admin, CommitteeWorkspace) == {team.place.pk}
    assert hidden.pk not in _seen(admin, CommitteeWorkspace)
    for model in (CommitteeMotion, CommitteeVote, CommitteeConflictRecusal):
        assert not _seen(admin, model)
    with rls_transaction(SYSTEM_CONTEXT):
        inside = set(CommitteeMembership.objects.filter(workspace=hidden).values_list("pk", flat=True))
    assert not inside & _seen(admin, CommitteeMembership)
    assert _seen(cleared, CommitteeWorkspace) == {hidden.pk}


def test_nothing_is_open_before_someone_chooses_their_access() -> None:
    from dataclasses import replace

    team = Team()
    motion(team.member, team.place)
    with as_probe(replace(context_of(team.member), active_grant_id=None)):
        assert not CommitteeMotion.objects.exists()
        assert not CommitteeWorkspace.objects.exists()
        with connection.cursor() as cursor:
            cursor.execute("SELECT app_has_safeguarding_clearance(NULL)")
            assert cursor.fetchone() == (False,)


def _pin(team: Team, guest: AppUser, item: CommitteeMotion) -> WorkspaceResourcePin:
    return collaborations.pin_for_guest(
        team.chair,
        team.place.pk,
        guest_id=guest.pk,
        resource_type=PinnableType.COMMITTEE_MOTION,
        resource_id=item.pk,
        access_mode=AccessMode.READ,
        days=30,
        now=timezone.now(),
    ).pin


def test_a_guest_reads_only_pinned_rows_and_none_once_it_ends() -> None:
    team, guest = Team(), new_account()
    shown, _kept = motion(team.member, team.place), motion(team.member, team.place)
    pin = _pin(team, guest, shown)
    guest = current(guest)
    assert _seen(guest, CommitteeMotion) == {shown.pk}
    for model in (CommitteeWorkspace, CommitteeMembership, CommitteeVote, SchoolActivityWindow):
        assert not _seen(guest, model)
    with rls_transaction(SYSTEM_CONTEXT):
        given = RoleGrant.objects.get(pk=pin.grant_id)
        past = timezone.now() - timedelta(minutes=1)
        RoleGrant.objects.filter(pk=given.pk).update(valid_from=past - timedelta(days=1), valid_until=past)
    assert not _seen(guest, CommitteeMotion, given)


def test_a_guest_reads_nothing_after_the_pin_is_withdrawn() -> None:
    team, guest = Team(), new_account()
    pin = _pin(team, guest, motion(team.member, team.place))
    context = context_of(current(guest))
    with rls_transaction(SYSTEM_CONTEXT):
        WorkspaceResourcePin.objects.filter(pk=pin.pk).update(revoked_at=timezone.now())
    with as_probe(context):
        assert not CommitteeMotion.objects.exists()


def _link(source: Team, target: CommitteeWorkspace, resource_id: uuid.UUID) -> Callable[[], object]:
    now = timezone.now()
    return _system(
        lambda: CrossCommitteeCollaborationLink.objects.create(
            link_type=LinkKind.RESOURCE.value,
            source_committee=source.place,
            target_committee=target,
            resource_type=ResourceType.COMMITTEE_MOTION.value,
            resource_id=resource_id,
            purpose="Plan together",
            proposed_by=source.member,
            created_at=now,
            expires_at=now + timedelta(days=5),
        )
    )


def test_a_link_names_a_record_its_committee_owns() -> None:
    first, second = Team(), Team()
    foreign = motion(second.member, second.place)
    for resource_id in (foreign.pk, uuid.uuid4()):
        refused_by_database(_link(first, second.place, resource_id), "shares only its own records")


def _recusal(item: CommitteeMotion, person: AppUser, by: AppUser) -> Callable[[], object]:
    return _system(
        lambda: CommitteeConflictRecusal.objects.create(
            workspace_id=item.workspace_id, motion=item, user=person, declared_by=by, reason="Conflict"
        )
    )


def test_nobody_else_takes_a_vote_out_of_the_count() -> None:
    team = Team()
    item = motion(team.chair, team.place)
    vote(team.member, item, Choice.AGAINST)
    refused_by_database(_recusal(item, team.member, team.chair), "their own vote")
    _recusal(item, team.member, team.member)()


def test_someone_who_stood_aside_neither_ends_a_vote_nor_names_another() -> None:
    team = Team()
    item = motion(team.chair, team.place)
    _recusal(item, team.chair, team.chair)()
    refused_by_database(_recusal(item, team.member, team.chair), "stood aside")

    def withdraw(by: AppUser) -> Callable[[], object]:
        ended = {"status": "withdrawn", "finalized_by": by, "finalized_at": timezone.now()}
        votes = {"votes_for": 0, "votes_against": 0, "votes_abstained": 0}
        return _system(lambda: CommitteeMotion.objects.filter(pk=item.pk).update(**ended, **votes))

    refused_by_database(withdraw(team.chair), "stood aside")
    withdraw(team.secretary)()


def test_a_link_never_joins_a_safeguarding_committee_to_another() -> None:
    pair, team = custodians(), Team()
    hidden = committee(pair[0], is_safeguarding_compartment=True)
    item = motion(team.member, team.place)
    refused_by_database(_link(team, hidden, item.pk), "shares only with another one")


def test_a_safeguarding_committee_cannot_write_to_the_shared_tables() -> None:
    pair = custodians()
    hidden = committee(pair[0], is_safeguarding_compartment=True)
    school, starts = new_school(), timezone.now()
    person = new_beneficiary(school)
    refused_by_database(
        _system(
            lambda: SchoolActivityWindow.objects.create(
                workspace=hidden,
                school=school,
                title="Visit",
                starts_at=starts,
                ends_at=starts + timedelta(hours=1),
                created_by=pair[0],
            )
        ),
        "does not use the shared calendar",
    )
    refused_by_database(
        _system(
            lambda: BeneficiaryContactLoad.objects.create(
                workspace=hidden,
                beneficiary=person,
                channel=ContactChannel.CALL.value,
                contact_on=starts.date(),
                recorded_by=pair[0],
            )
        ),
        "does not use the shared calendar",
    )


def test_a_motion_is_adopted_only_by_the_votes_it_has() -> None:
    team = Team()
    item = motion(team.member, team.place)
    vote(team.member, item)

    def adopt(votes: int) -> Callable[[], object]:
        return _system(
            lambda: CommitteeMotion.objects.filter(pk=item.pk).update(
                status="adopted",
                finalized_by=team.chair,
                finalized_at=timezone.now(),
                votes_for=votes,
                votes_against=0,
                votes_abstained=0,
            )
        )

    refused_by_database(adopt(3), "the votes that count")
    refused_by_database(adopt(1), "too few members voted")
    vote(team.secretary, item)
    adopt(2)()


def test_a_vote_cannot_be_changed_deleted_or_cast_for_someone_else() -> None:
    team = Team()
    item = motion(team.member, team.place)
    vote(team.member, item)
    refused_by_database(_system(lambda: CommitteeVote.objects.update(choice="against")), "")
    refused_by_database(_system(lambda: CommitteeVote.objects.all()._raw_delete("default")), "")
    with rls_transaction(SYSTEM_CONTEXT):
        seat = CommitteeMembership.objects.get(user=team.chair)
    refused_by_database(
        _system(
            lambda: CommitteeVote.objects.create(
                motion=item, workspace=team.place, membership=seat, voter=team.chair, choice="for"
            )
        ),
        "their own vote",
    )


def test_a_committee_goes_no_deeper_than_one_level() -> None:
    now = timezone.now()

    def scope(name: str, parent: ScopeNode | None) -> ScopeNode:
        return ScopeNode.objects.create(
            kind=ScopeType.COMMITTEE.value,
            name=name,
            name_key=name.casefold(),
            parent=parent,
            parent_kind=ScopeType.COMMITTEE.value if parent else None,
            created_at=now,
        )

    with rls_transaction(SYSTEM_CONTEXT):
        top = scope("Board", None)
        group = scope("Group", top)
    refused_by_database(_system(lambda: scope("Group of a group", group)), "no working groups of its own")


def _raw_grant(by: AppUser, to: AppUser, role: Role, place: CommitteeWorkspace, **extra: Any) -> Callable[[], object]:
    return _system(
        lambda: RoleGrant.objects.create(
            user=to,
            role=role.value,
            scope_type=ScopeType.COMMITTEE.value,
            scope_id=place.pk,
            scope_ref=place.name,
            approved_by=by,
            **extra,
        )
    )


def test_a_chair_gives_committee_roles_on_their_own_committee_only() -> None:
    first, second, person = Team(), Team(), new_account()
    _raw_grant(first.chair, person, Role.COMMITTEE_MEMBER, first.place)()
    for by, role, place in (
        (first.chair, Role.COMMITTEE_MEMBER, second.place),
        (first.chair, Role.SCHOOL_LIAISON, first.place),
        (first.chair, Role.SYSTEM_ADMIN, first.place),
        (first.secretary, Role.COMMITTEE_MEMBER, first.place),
    ):
        with pytest.raises(DatabaseError), transaction.atomic():
            _raw_grant(by, person, role, place)()


def test_nobody_gives_themselves_access_or_safeguarding_clearance_without_an_appointment() -> None:
    pair, team, person = custodians(), Team(), new_account()
    with pytest.raises(DatabaseError), transaction.atomic():
        _raw_grant(team.chair, team.chair, Role.COMMITTEE_MEMBER, team.place)()
    with pytest.raises(DatabaseError), transaction.atomic():
        _raw_grant(pair[0], person, Role.COMMITTEE_MEMBER, team.place, has_safeguarding_grant=True)()


def test_access_that_ends_cannot_give_access_that_does_not() -> None:
    team, person = Team(), new_account()
    ends = timezone.now() + timedelta(days=10)
    temporary = new_account()
    grant(temporary, Role.ACCESS_ADMINISTRATOR, valid_until=ends)
    for until in (None, ends + timedelta(days=1)):
        with pytest.raises(DatabaseError), transaction.atomic():
            _raw_grant(temporary, person, Role.COMMITTEE_MEMBER, team.place, valid_until=until)()
    _raw_grant(temporary, person, Role.COMMITTEE_MEMBER, team.place, valid_until=ends)()


def test_a_guest_is_never_invited_for_longer_than_ninety_days() -> None:
    team = Team()
    now = timezone.now()
    for until in (None, now + timedelta(days=91)):
        with pytest.raises(DatabaseError), transaction.atomic():
            _raw_grant(
                team.chair,
                new_account(),
                Role.EXTERNAL_GUEST,
                team.place,
                is_resource_pinned=True,
                valid_from=now,
                valid_until=until,
            )()


@pytest.mark.parametrize("office", list(Office))
def test_the_database_accepts_the_roles_of_each_office(office: Office) -> None:
    from tests.workspaces.support import seat

    place = committee()
    for role in OFFICE_ALLOWED_ROLES[office]:
        with transaction.atomic():
            seat(new_account(), place, office, role=Role(role))
            transaction.set_rollback(True)


def test_the_count_of_contacts_follows_a_merged_record_and_answers_only_committees() -> None:
    team, school = Team(), new_school()
    kept, *others = (new_beneficiary(school) for _ in range(5))
    contact(team, kept)
    group = [row.pk for row in (kept, *others)]
    question = "SELECT * FROM app_check_beneficiary_load(%s, %s)"
    with as_probe(context_of(team.member)), connection.cursor() as cursor:
        cursor.execute(question, [group, timezone.localdate()])
        assert cursor.fetchone()[:2] == (5, 1)
        cursor.execute(question, [group[:4], timezone.localdate()])
        assert cursor.fetchone() is None
    with as_probe(context_of(staff(Role.RECORDS_STEWARD))), connection.cursor() as cursor:
        cursor.execute(question, [group, timezone.localdate()])
        assert cursor.fetchone() is None


def test_an_expired_or_unrelated_member_grant_opens_nothing() -> None:
    team, person = Team(), new_account()
    motion(team.member, team.place)
    past = timezone.now() - timedelta(days=1)
    old = grant(
        person,
        Role.COMMITTEE_MEMBER,
        valid_from=past - timedelta(days=1),
        valid_until=past,
        **committee_scope_of(team.place),
    )
    assert not _seen(person, CommitteeMotion, old)
