"""Erasing a person, keeping them under a legal hold, and what stays of the work they did."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.grants import disable_user
from apps.platform.domain.errors import ConflictError
from apps.platform.models import IdempotencyRecord
from apps.platform.services.personal_data import ERASED_TEXT, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.erasure import decide_erasure, request_erasure
from apps.retention.services.legal_holds import place_hold
from apps.teams.domain.enums import TaskCommand, TeamVolunteerRole
from apps.teams.models import Task, TaskChange, TeamMemberVolunteerRole
from apps.teams.personal_data import load_team_member
from apps.teams.services import members, tasks
from tests.conftest import sign_in
from tests.teams.support import REASON, Team, fresh, match, person, send

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def controls(tmp_path: Path, settings: Any) -> None:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")


def _erase(team: Team, kind: str, subject_id: uuid.UUID) -> None:
    second = person(Role.SYSTEM_ADMIN)
    now = timezone.now()
    request = request_erasure(team.admin, kind, subject_id, REASON, now=now)
    decide_erasure(second, request.pk, approve=True, now=now)
    call_command("kh_run_erasures")
    with rls_transaction(SYSTEM_CONTEXT):
        request.refresh_from_db()
    assert request.status == "completed"


def _close(team: Team, account: AppUser) -> None:
    disable_user(team.admin, account.pk, "Left", now=timezone.now())


def test_every_stored_field_is_classified() -> None:
    assert [name for name in registry.unclassified() if name.startswith("teams.")] == []


def test_a_member_is_known_with_the_work_that_is_theirs(team: Team) -> None:
    member = team.member()
    duty, task = team.duty(member), team.task(member)
    subject = load_team_member(member.pk)
    assert subject is not None
    assert (subject.kind, subject.subject_id, subject.records) == (
        "team_member",
        member.pk,
        frozenset({duty.pk, task.pk}),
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
    _erase(team, "team_member", member.pk)
    erased = fresh(member)
    assert (erased.name, erased.name_key, erased.county) == (ERASED_TEXT, f"erased-{member.pk.hex}", "")
    assert (erased.user_id, erased.graduate_id, erased.on_leave) == (None, None, False)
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
        _erase(team, "team_member", member.pk)
        assert fresh(member).name == ERASED_TEXT


def test_erasing_an_account_blanks_what_it_wrote_and_leaves_the_member(team: Team) -> None:
    account = person(Role.CONTENT_EDITOR)
    member = team.member_with_account(account)
    task = team.move(team.task(member), TaskCommand.BLOCK, by=account, reason="They told me why")
    task = team.move(task, TaskCommand.START, by=account, reason="")
    team.move(team.task(member), TaskCommand.BLOCK, reason="Somebody else wrote this")
    _close(team, account)
    _erase(team, "user", account.pk)
    with rls_transaction(SYSTEM_CONTEXT):
        written = TaskChange.objects.filter(kind="TRANSITION")
        reasons = dict.fromkeys(written.values_list("reason", flat=True))
        steps = set(written.filter(task=task).values_list("from_value", "to_value"))
    assert set(reasons) == {ERASED_TEXT, "", "Somebody else wrote this"}
    assert steps == {("TODO", "BLOCKED"), ("BLOCKED", "IN_PROGRESS")}
    assert (fresh(member).name, fresh(member).user_id) == (member.name, account.pk)


def test_words_about_a_person_are_erased_wherever_the_task_stands(team: Team) -> None:
    about = team.member()
    closed = team.move(team.task(description=f"See {about.pk}"), TaskCommand.CANCEL, reason=f"Asked by {about.pk}")
    archived = tasks.archive_task(
        team.manager, team.task().pk, f"For {about.pk}", expected=match(1), now=timezone.now()
    ).task
    _erase(team, "team_member", about.pk)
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
    with pytest.raises(ConflictError, match="legal hold"):
        _erase(team, "team_member", member.pk)
    _close(team, account)
    _erase(team, "user", account.pk)
    assert fresh(member).name == member.name
