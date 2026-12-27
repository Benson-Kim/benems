"""Erasing a person, keeping them under a legal hold, and what stays of the work they did."""

from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from django.utils import timezone

from apps.beneficiaries.services import merges
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.grants import disable_user
from apps.platform.domain.errors import ConflictError
from apps.platform.models import IdempotencyRecord
from apps.platform.services.personal_data import ERASED_TEXT, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.legal_holds import place_hold, release_hold
from apps.teams.domain.enums import TaskCommand, TeamVolunteerRole
from apps.teams.domain.errors import AccountLinkError
from apps.teams.models import Task, TaskChange, TaskCollaborator, TeamMemberVolunteerRole
from apps.teams.personal_data import load_team_member
from apps.teams.services import duties, members, tasks
from tests.conftest import sign_in
from tests.people import new_beneficiary, new_school, staff
from tests.teams.support import REASON, Team, erase, fresh, match, person, send

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def controls(tmp_path: Path, settings: Any) -> None:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")


def _close(team: Team, account: AppUser) -> None:
    disable_user(team.admin, account.pk, "Left", now=timezone.now())


def test_every_stored_field_is_classified() -> None:
    assert [name for name in registry.unclassified() if name.startswith("teams.")] == []


def test_a_member_is_known_with_the_work_that_is_theirs(team: Team) -> None:
    member = team.member()
    duty, task = team.duty(member), team.task(member)
    received, joined = team.duty(), team.task(collaborator_ids=(member.pk,))
    _, following = duties.hand_over_duty(
        team.manager,
        received.pk,
        to_member_id=member.pk,
        until_date=date(2030, 1, 1),
        expected=match(1),
        now=timezone.now(),
    )
    with rls_transaction(SYSTEM_CONTEXT):
        place = TaskCollaborator.objects.get(task=joined)
    subject = load_team_member(member.pk)
    assert subject is not None
    assert (subject.kind, subject.subject_id, subject.records) == (
        "team_member",
        member.pk,
        frozenset({duty.pk, task.pk, received.pk, following.duty.pk, place.pk}),
    )
    assert load_team_member(uuid.uuid4()) is None


def test_erasing_a_member_keeps_the_work_and_loses_the_person(team: Team) -> None:
    client = sign_in(team.manager)
    made = send(client, "POST", "team-members", {"name": "Amina Otieno", "county": "Meru"}, key="one").json()
    member = members.update_member(
        team.manager,
        uuid.UUID(made["id"]),
        {"volunteer_roles": [TeamVolunteerRole.MENTOR], "on_leave": True, "graduate_id": uuid.uuid4()},
        expected=match(1),
        now=timezone.now(),
    ).member
    member = team.link(member, person(Role.CONTENT_EDITOR))
    duty, task = team.duty(member), team.task(member, title="Call them", description=f"About {member.pk}")
    other = team.task(title="Untouched", description="Nobody in particular")
    erase(team, "team_member", member.pk)
    erased = fresh(member)
    assert (erased.name, erased.name_key, erased.county) == (ERASED_TEXT, f"erased-{member.pk.hex}", "")
    assert (erased.user_id, erased.last_user_id, erased.graduate_id, erased.on_leave) == (None, None, None, False)
    assert (erased.archived_at is not None, erased.archive_reason) == (True, ERASED_TEXT)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not TeamMemberVolunteerRole.objects.filter(member=member).exists()
        assert "Amina" not in str(list(IdempotencyRecord.objects.values_list("response_body", flat=True)))
    assert fresh(duty).member_id == fresh(task).owner_id == member.pk
    assert (fresh(task).title, fresh(task).description) == (ERASED_TEXT, ERASED_TEXT)
    assert fresh(other).description == "Nobody in particular"
    page = client.get(f"/api/v1/tasks/{task.pk}").json()
    assert page["owner_name"] == ERASED_TEXT
    with pytest.raises(ConflictError):
        members.restore_member(team.manager, member.pk, expected=match(erased.version), now=timezone.now())


def test_two_people_can_be_erased(team: Team) -> None:
    for member in (team.member(), team.archived()):
        erase(team, "team_member", member.pk)
        assert fresh(member).name == ERASED_TEXT


def test_erasing_an_account_blanks_what_it_wrote_and_leaves_the_member(team: Team) -> None:
    account = person(Role.CONTENT_EDITOR)
    member = team.member_with_account(account)
    task = team.move(team.task(member), TaskCommand.BLOCK, by=account, reason="They told me why")
    task = team.move(task, TaskCommand.START, by=account, reason="")
    team.move(team.task(member), TaskCommand.BLOCK, reason="Somebody else wrote this")
    _close(team, account)
    erase(team, "user", account.pk)
    with rls_transaction(SYSTEM_CONTEXT):
        written = TaskChange.objects.filter(kind="TRANSITION")
        reasons = dict.fromkeys(written.values_list("reason", flat=True))
        steps = set(written.filter(task=task).values_list("from_value", "to_value"))
    assert set(reasons) == {ERASED_TEXT, "", "Somebody else wrote this"}
    assert steps == {("TODO", "BLOCKED"), ("BLOCKED", "IN_PROGRESS")}
    assert (fresh(member).name, fresh(member).user_id) == (member.name, account.pk)
    unlinked = members.unlink_account(team.admin, member.pk, expected=match(member.version), now=timezone.now()).member
    with pytest.raises(AccountLinkError):
        team.link(unlinked, person())


def test_words_about_a_person_are_erased_wherever_the_task_stands(team: Team) -> None:
    about = team.member()
    closed = team.move(team.task(description=f"See {about.pk}"), TaskCommand.CANCEL, reason=f"Asked by {about.pk}")
    archived = tasks.archive_task(
        team.manager, team.task().pk, f"For {about.pk}", expected=match(1), now=timezone.now()
    ).task
    erase(team, "team_member", about.pk)
    assert (fresh(closed).description, fresh(closed).archive_reason, fresh(closed).state) == (
        ERASED_TEXT,
        "",
        "CANCELLED",
    )
    assert (fresh(archived).description, fresh(archived).archive_reason) == ("", ERASED_TEXT)
    with rls_transaction(SYSTEM_CONTEXT):
        assert TaskChange.objects.get(task=closed, kind="TRANSITION").reason == ERASED_TEXT
        assert Task.objects.filter(title=ERASED_TEXT).count() == 2


def test_a_hold_on_one_record_does_not_cover_the_other(team: Team) -> None:
    account = person(Role.CONTENT_EDITOR)
    member = team.member_with_account(account)
    place_hold(team.admin, "team_member", member.pk, REASON, now=timezone.now())
    with pytest.raises(ConflictError, match="legal retention hold"):
        erase(team, "team_member", member.pk)
    _close(team, account)
    erase(team, "user", account.pk)
    assert fresh(member).name == member.name


def test_erasing_a_graduate_unlinks_them_and_leaves_the_member_on_the_team(team: Team) -> None:
    graduate, other = (new_beneficiary(new_school()).pk for _ in range(2))
    member, bystander = team.member(graduate_id=graduate, county="Meru"), team.member(graduate_id=other)
    task, closed = team.task(graduate_id=graduate, description="Their first visit"), team.task(graduate_id=graduate)
    closed = team.move(closed, TaskCommand.COMPLETE)
    archived = tasks.archive_task(
        team.manager, team.task(graduate_id=graduate).pk, REASON, expected=match(1), now=timezone.now()
    ).task
    unrelated = team.task(graduate_id=other)
    client = sign_in(team.manager)
    assert len(client.get(f"/api/v1/tasks?graduate_id={graduate}").json()["items"]) == 2

    erase(team, "beneficiary", graduate)
    for archived_too in ("", "&archived=true"):
        assert client.get(f"/api/v1/tasks?graduate_id={graduate}{archived_too}").json()["items"] == []
    assert [fresh(one).graduate_id for one in (task, closed, archived)] == [None, None, None]
    assert (fresh(task).title, fresh(task).description, fresh(closed).state) == (ERASED_TEXT, ERASED_TEXT, "DONE")
    kept = fresh(member)
    assert (kept.graduate_id, kept.name, kept.county, kept.archived_at) == (None, member.name, "Meru", None)
    assert kept.version == member.version + 1
    assert (fresh(bystander).graduate_id, fresh(unrelated).graduate_id) == (other, other)
    assert (fresh(bystander).version, fresh(unrelated).title) == (bystander.version, unrelated.title)


def _reasons(*about: Task) -> set[str]:
    with rls_transaction(SYSTEM_CONTEXT):
        return set(TaskChange.objects.filter(task__in=about, kind="TRANSITION").values_list("reason", flat=True))


def test_erasing_a_graduate_removes_the_reasons_in_the_history_of_their_tasks(team: Team) -> None:
    graduate, other = (new_beneficiary(new_school()).pk for _ in range(2))
    theirs = team.move(team.task(graduate_id=graduate), TaskCommand.BLOCK, reason="The aunt is away")
    theirs = team.move(theirs, TaskCommand.START, reason="")
    unrelated = team.move(team.task(graduate_id=other), TaskCommand.BLOCK, reason="No car today")
    of_nobody = team.move(team.task(), TaskCommand.BLOCK, reason="Waiting for the printer")
    hold = place_hold(team.admin, "beneficiary", graduate, REASON, now=timezone.now())
    with pytest.raises(ConflictError, match="legal retention hold"):
        erase(team, "beneficiary", graduate)
    assert _reasons(theirs) == {"The aunt is away", ""}

    release_hold(person(Role.SYSTEM_ADMIN), hold.pk, now=timezone.now())
    erase(team, "beneficiary", graduate)
    assert _reasons(theirs) == {ERASED_TEXT, ""}
    assert _reasons(unrelated, of_nobody) == {"No car today", "Waiting for the printer"}


def test_the_history_of_a_merged_duplicate_goes_with_the_person(team: Team) -> None:
    school = new_school()
    duplicate, kept = new_beneficiary(school), new_beneficiary(school)
    under_each = [
        team.move(team.task(graduate_id=one.pk), TaskCommand.BLOCK, reason=f"Reason {number}")
        for number, one in enumerate((duplicate, kept))
    ]
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        duplicate.pk,
        kept.pk,
        source_version=duplicate.version,
        target_version=kept.version,
        reason=REASON,
    )
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), asked.pk)
    erase(team, "beneficiary", kept.pk)
    assert _reasons(*under_each) == {ERASED_TEXT}


def test_nobody_is_linked_to_a_graduate_who_was_erased(team: Team) -> None:
    graduate = new_beneficiary(new_school()).pk
    member, task = team.member(), team.task()
    erase(team, "beneficiary", graduate)
    link: dict[str, Any] = {"graduate_id": graduate}
    client = sign_in(team.manager)
    for method, path, body, version in (
        ("POST", "team-members", {"name": "Amina Otieno", **link}, None),
        ("PATCH", f"team-members/{member.pk}", link, 1),
        ("POST", "tasks", {"title": "Plan", "owner_id": member.pk, **link}, None),
        ("PATCH", f"tasks/{task.pk}", link, 1),
    ):
        refused = send(client, method, path, body, version=version)
        assert refused.status_code == 409, (method, path, refused.content)
    assert (fresh(member).graduate_id, fresh(task).graduate_id) == (None, None)
