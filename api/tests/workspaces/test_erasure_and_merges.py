"""What stays in committee records once a person is erased, or two records of one person are joined."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.apps import apps
from django.core.management import call_command
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary, MajorityTransitionCase
from apps.beneficiaries.services import majority_transition as transitions
from apps.beneficiaries.services import merges
from apps.identity.domain.roles import Role
from apps.platform.domain.errors import DomainError, NotFoundError
from apps.platform.records import ExpectedVersion
from apps.platform.services.durable_store import FileStore
from apps.platform.services.personal_data import ERASED_TEXT
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import ErasureRequest
from apps.retention.services.erasure import decide_erasure, request_erasure, run_erasure
from apps.workspaces.domain.quorum import MotionCategory, MotionStatus, Threshold, VoteChoice
from apps.workspaces.models import (
    BeneficiaryContactLoad,
    CommitteeConflictRecusal,
    CommitteeMembership,
    CommitteeMotion,
)
from apps.workspaces.services import collaborations, coordination, governance, memberships
from tests.conftest import change_account
from tests.people import new_beneficiary, new_school, staff
from tests.workspaces.support import Team, administrator, close, contact, member, motion, proposal, vote

pytestmark = pytest.mark.django_db
CODE = "KH-7001"


@pytest.fixture
def store(tmp_path: Path, settings: Any) -> FileStore:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")
    return FileStore(tmp_path / "controls")


def _approved_erasure(kind: str, subject_id: uuid.UUID) -> ErasureRequest:
    requester, decider = staff(Role.SYSTEM_ADMIN), staff(Role.SYSTEM_ADMIN)
    now = timezone.now()
    asked = request_erasure(requester, kind, subject_id, "They asked in writing", now=now)
    return decide_erasure(decider, asked.pk, approve=True, now=now)


def _erase(kind: str, subject_id: uuid.UUID, store: FileStore) -> None:
    approved = _approved_erasure(kind, subject_id)
    assert run_erasure(approved.pk, store, now=timezone.now()).status == "completed"


def _committee_rows() -> str:
    with rls_transaction(SYSTEM_CONTEXT):
        return str([list(model._default_manager.values()) for model in apps.get_app_config("workspaces").get_models()])


def test_what_committees_wrote_about_an_erased_person_goes_and_the_decision_stays(store: FileStore) -> None:
    team, other, row = Team(), Team(), new_beneficiary(new_school(), kh_code=CODE)
    now = timezone.now()
    item = governance.move_motion(
        team.member,
        team.place.pk,
        title=f"Support for {CODE}",
        body=f"{CODE} needs help",
        category=MotionCategory.GENERAL,
        threshold=Threshold.SIMPLE,
        now=now,
    ).motion
    kept = motion(team.member, team.place)
    vote(team.chair, item)
    coordination.plan_window(
        team.member,
        team.place.pk,
        row.school_id,
        title=f"Meet {CODE}",
        note=f"Ask for {CODE}",
        starts_at=now + timedelta(days=2),
        ends_at=now + timedelta(days=2, hours=1),
        now=now,
    )
    collaborations.propose_link(
        team.member, replace(proposal(team.place, other.place, item), purpose=f"They know {CODE}"), now=now
    )
    assert CODE in _committee_rows()
    _erase("beneficiary", row.pk, store)
    assert CODE not in _committee_rows()
    with rls_transaction(SYSTEM_CONTEXT):
        assert CommitteeMotion.objects.get(pk=item.pk).title == ERASED_TEXT
        assert CommitteeMotion.objects.get(pk=kept.pk).title == kept.title
    assert governance.get_motion(team.chair, item.pk, now=now).tally.cast == 1


def test_a_past_member_is_erased_from_the_notes_about_their_seat(store: FileStore) -> None:
    by, team = administrator(), Team()
    person = member(team.place, by=by, note="Lives near the office")
    with rls_transaction(SYSTEM_CONTEXT):
        held = CommitteeMembership.objects.get(user=person)
    memberships.remove(by, team.place.pk, held.pk, "Moved to another county", now=timezone.now())
    change_account(person, is_active=False)
    _erase("user", person.pk, store)
    with rls_transaction(SYSTEM_CONTEXT):
        held.refresh_from_db()
    assert (held.appointment_note, held.removal_note) == (ERASED_TEXT, ERASED_TEXT)
    assert held.ended_at is not None


@pytest.mark.usefixtures("application_role", "store")
@pytest.mark.parametrize("outcome", [MotionStatus.ADOPTED, MotionStatus.REJECTED, MotionStatus.WITHDRAWN])
def test_the_reason_someone_stood_aside_goes_with_them_after_the_decision(outcome: MotionStatus) -> None:
    team = Team()
    item = motion(team.member, team.place)
    aside = governance.stand_aside(
        team.member, team.place.pk, item.pk, member_id=None, reason="My cousin applied", now=timezone.now()
    )
    for person in (team.chair, team.secretary):
        vote(person, item, VoteChoice.FOR if outcome is MotionStatus.ADOPTED else VoteChoice.AGAINST)
    closed = close(team.chair, item, withdraw=outcome is MotionStatus.WITHDRAWN)
    assert closed.motion.status == outcome
    change_account(team.member, is_active=False)
    asked = _approved_erasure("user", team.member.pk)
    call_command("kh_run_erasures")
    with rls_transaction(SYSTEM_CONTEXT):
        asked.refresh_from_db()
        kept = CommitteeConflictRecusal.objects.get(pk=aside.pk)
        assert CommitteeMotion.objects.get(pk=item.pk).status == outcome
    assert (asked.status, kept.reason) == ("completed", ERASED_TEXT)
    assert (kept.user_id, kept.motion_id) == (team.member.pk, item.pk)


def test_no_contact_is_recorded_with_an_erased_person(store: FileStore) -> None:
    team, row = Team(), new_beneficiary(new_school(), kh_code=CODE)
    _erase("beneficiary", row.pk, store)
    with pytest.raises(NotFoundError):
        contact(team, row)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not BeneficiaryContactLoad.objects.exists()


def test_a_merge_brings_contacts_and_an_open_case_to_the_record_kept() -> None:
    team, school = Team(), new_school()
    duplicate, kept = new_beneficiary(school), new_beneficiary(school)
    contact(team, duplicate)
    transitions.queue_majority_transitions(now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        MajorityTransitionCase.objects.filter(beneficiary=kept).delete()
        versions = dict(Beneficiary.objects.values_list("pk", "version"))
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        duplicate.pk,
        kept.pk,
        source_version=versions[duplicate.pk],
        target_version=versions[kept.pk],
        reason="Same person",
    )
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), asked.pk)
    with rls_transaction(SYSTEM_CONTEXT):
        assert [row.beneficiary_id for row in BeneficiaryContactLoad.objects.all()] == [kept.pk]
    # The archived duplicate still stands for the person: naming either record counts for the one kept.
    assert contact(team, duplicate, kept) == 1
    with rls_transaction(SYSTEM_CONTEXT):
        assert {row.beneficiary_id for row in BeneficiaryContactLoad.objects.all()} == {kept.pk}
        assert [row.beneficiary_id for row in MajorityTransitionCase.objects.all()] == [kept.pk]


def test_a_stale_close_after_an_erasure_is_refused(store: FileStore) -> None:
    team, row = Team(), new_beneficiary(new_school(), kh_code=CODE)
    item = governance.move_motion(
        team.member,
        team.place.pk,
        title=f"Support for {CODE}",
        body="",
        category=MotionCategory.GENERAL,
        threshold=Threshold.SIMPLE,
        now=timezone.now(),
    ).motion
    for person in (team.chair, team.secretary):
        vote(person, item)
    _erase("beneficiary", row.pk, store)
    with pytest.raises(DomainError):
        governance.close_motion(
            team.chair, team.place.pk, item.pk, withdraw=False, expected=ExpectedVersion(1), now=timezone.now()
        )
