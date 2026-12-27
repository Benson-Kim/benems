"""Committee rules that must hold when requests arrive together, each on its own connection."""

from __future__ import annotations

from functools import partial

import pytest
from django.db import transaction
from django.utils import timezone

from apps.beneficiaries.domain.majority import CONSENT_POLICY_VERSION, ConsentAction, ConsentPurpose, MajorityStatus
from apps.beneficiaries.models import AdultDataConsentRecord, Beneficiary, MajorityTransitionCase
from apps.beneficiaries.services import majority_transition as transitions
from apps.beneficiaries.services import merges
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.grants import GrantRequest, grant_role
from apps.platform.domain.errors import ConflictError
from apps.platform.records import ExpectedVersion
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import Office
from apps.workspaces.domain.quorum import MotionStatus, VoteChoice
from apps.workspaces.domain.sharing import LinkStatus
from apps.workspaces.models import CommitteeMembership, CommitteeMotion, CommitteeVote, CrossCommitteeCollaborationLink
from apps.workspaces.services import collaborations, memberships
from tests.concurrency import blocked, together
from tests.people import graduate_scope, new_account, new_beneficiary, new_graduate, new_school, staff
from tests.workspaces.support import Team, administrator, close, committee, member, motion, proposal, seat, vote

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]
ROUNDS = 3


@pytest.fixture(autouse=True)
def the_audit_chain_stays_whole(transactional_db: None) -> object:
    yield
    assert verify_audit_chain()[1] is None


def _names(outcomes: list[object]) -> list[str]:
    return sorted(type(one).__name__ if isinstance(one, Exception) else "ok" for one in outcomes)


def test_a_vote_and_the_end_of_voting_take_turns() -> None:
    team = Team()
    for _ in range(ROUNDS):
        item = motion(team.member, team.place)
        for person in (team.chair, team.secretary):
            vote(person, item)
        late, ended = together(partial(vote, team.member, item, VoteChoice.AGAINST), partial(close, team.chair, item))
        assert not isinstance(ended, Exception), ended
        with rls_transaction(SYSTEM_CONTEXT):
            stored = CommitteeMotion.objects.get(pk=item.pk)
            cast = CommitteeVote.objects.filter(motion=item).count()
        assert stored.status == MotionStatus.ADOPTED
        assert (stored.votes_for, stored.votes_against) == (2, cast - 2)
        assert cast == (2 if isinstance(late, Exception) else 3)


def test_one_person_votes_once() -> None:
    team = Team()
    for _ in range(ROUNDS):
        item = motion(team.member, team.place)
        outcomes = together(
            *(partial(vote, team.member, item, choice) for choice in (VoteChoice.FOR, VoteChoice.AGAINST))
        )
        assert _names(outcomes) == ["ConflictError", "ok"]


def test_a_vote_does_not_outlast_the_seat_it_was_cast_from() -> None:
    by = administrator()
    team = Team()
    for _ in range(ROUNDS):
        voter = member(team.place, Office.MEMBER, by)
        item = motion(team.member, team.place)
        with rls_transaction(SYSTEM_CONTEXT):
            held = CommitteeMembership.objects.get(user=voter)
        for person in (team.chair, team.secretary):
            vote(person, item)
        remove = partial(memberships.remove, by, team.place.pk, held.pk, "Left", now=timezone.now())
        _, removed = together(partial(vote, voter, item, VoteChoice.AGAINST), remove)
        assert not isinstance(removed, Exception), removed
        assert close(team.chair, item).tally.cast == 2


def test_a_committee_never_has_two_chairs() -> None:
    admins = administrator(), administrator()
    for _ in range(ROUNDS):
        place = committee()
        outcomes = together(*(partial(seat, new_account(), place, Office.CHAIR, by) for by in admins))
        assert _names(outcomes) == ["ConflictError", "ok"]
        with rls_transaction(SYSTEM_CONTEXT):
            assert RoleGrant.objects.filter(scope_id=place.pk, revoked_at__isnull=True).count() == 1


def test_one_person_gets_one_seat() -> None:
    admins = administrator(), administrator()
    for _ in range(ROUNDS):
        place, person = committee(), new_account()
        assert _names(together(*(partial(seat, person, place, Office.MEMBER, by) for by in admins))) == [
            "ConflictError",
            "ok",
        ]


def _ready_to_accept(source: Team, target: Team) -> CrossCommitteeCollaborationLink:
    now, item = timezone.now(), motion(source.member, source.place)
    link = collaborations.propose_link(source.member, proposal(source.place, target.place, item), now=now).link
    return collaborations.approve_source(source.chair, link.pk, expected=ExpectedVersion(1), now=now).link


def _accept(person: AppUser, link: CrossCommitteeCollaborationLink) -> object:
    return collaborations.accept_target(person, link.pk, expected=ExpectedVersion(link.version), now=timezone.now())


def test_a_proposal_is_accepted_once() -> None:
    source, target = Team(), Team()
    for _ in range(ROUNDS):
        link = _ready_to_accept(source, target)
        outcomes = together(*(partial(_accept, person, link) for person in (target.chair, target.secretary)))
        assert _names(outcomes).count("ok") == 1


def test_an_end_to_sharing_wins_over_accepting_it() -> None:
    source, target = Team(), Team()
    for _ in range(ROUNDS):
        link = _ready_to_accept(source, target)
        end = partial(collaborations.revoke_link, source.chair, link.pk, "Not after all", now=timezone.now())
        _, ended = together(partial(_accept, target.chair, link), end)
        assert not isinstance(ended, Exception), ended
        with rls_transaction(SYSTEM_CONTEXT):
            stored = CrossCommitteeCollaborationLink.objects.get(pk=link.pk)
        assert stored.status == LinkStatus.REVOKED


def _asked() -> tuple[AppUser, Beneficiary]:
    """An adult with an account whose age was confirmed, and who has been asked for consent."""
    user, row = new_graduate(new_school())
    transitions.queue_majority_transitions(now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        case = MajorityTransitionCase.objects.get(beneficiary=row)
    confirmed = transitions.verify_majority_eligibility(
        staff(Role.RECORDS_STEWARD),
        case.pk,
        transitions.AgeEvidence("ID file 12", "", date_of_birth=timezone.localdate().replace(year=2001, day=1)),
        expected=ExpectedVersion(case.version),
        now=timezone.now(),
    )
    transitions.issue_majority_portal_invitation(
        staff(Role.SYSTEM_ADMIN),
        case.pk,
        email=None,
        reason="Came of age",
        expected=ExpectedVersion(confirmed.case.version),
        now=timezone.now(),
    )
    return user, row


def _answer(user: AppUser) -> transitions.OwnConsent:
    return transitions.record_adult_student_consent(
        user,
        dict.fromkeys(ConsentPurpose, ConsentAction.GRANTED),
        policy_version=CONSENT_POLICY_VERSION,
        now=timezone.now(),
    )


def test_consent_is_given_once() -> None:
    for _ in range(ROUNDS):
        user, row = _asked()
        assert _names(together(partial(_answer, user), partial(_answer, user))) == ["ConflictError", "ok"]
        with rls_transaction(SYSTEM_CONTEXT):
            assert AdultDataConsentRecord.objects.filter(beneficiary=row).count() == len(ConsentPurpose)
            assert MajorityTransitionCase.objects.get(beneficiary=row).status == MajorityStatus.COMPLETED


def test_nobody_becomes_a_guardian_on_a_duplicate_while_it_is_merged() -> None:
    user, kept = _asked()
    _answer(user)
    with rls_transaction(SYSTEM_CONTEXT):
        kept.refresh_from_db()
    duplicate = new_beneficiary(new_school())
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        duplicate.pk,
        kept.pk,
        source_version=duplicate.version,
        target_version=kept.version,
        reason="Same person",
    )
    parent = GrantRequest(
        user_id=new_account().pk,
        role=Role.GUARDIAN_PROXY,
        scope_type=ScopeType.GRADUATE,
        scope_id=graduate_scope(duplicate).pk,
        reason="Their parent",
    )
    giver, approver = staff(Role.SYSTEM_ADMIN), staff(Role.SYSTEM_ADMIN)
    with transaction.atomic():
        merges.approve_merge(approver, asked.pk)
        waiting = blocked(partial(grant_role, giver, parent))
    outcome = waiting()
    assert isinstance(outcome, ConflictError), outcome
    assert "answers for themselves" in outcome.message
