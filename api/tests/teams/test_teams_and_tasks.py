from __future__ import annotations

import importlib
from datetime import timedelta

import pytest
from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.teams.domain import tasks as rules
from apps.teams.domain.tasks import MOVES, TaskCommand, TaskState, next_state
from apps.teams.models import Task, TaskChange, TeamMember
from apps.teams.selectors import members as member_reads
from apps.teams.selectors import tasks as task_reads
from apps.teams.services import members, tasks
from tests.conftest import as_probe, grant, register_scope
from tests.programme import (
    Acting,
    as_person,
    make_event,
    match,
    member,
    new_user,
    refused,
    scoped_user,
    without_triggers,
)

pytestmark = pytest.mark.django_db


def _task(admin: AppUser, owner: TeamMember, **extra: object) -> Task:
    draft = tasks.TaskDraft(title="Book the hall", owner_id=owner.pk, **extra)  # type: ignore[arg-type]
    with as_person(admin):
        return tasks.create_task(admin, draft)


@pytest.fixture
def admin() -> AppUser:
    return new_user(Role.SYSTEM_ADMIN)


def test_archiving_and_deleting_a_profile_leaves_the_account_and_audit_history(admin: AppUser, acting: Acting) -> None:
    account = new_user(Role.EVENT_COORDINATOR)
    before = AppUser.objects.filter(pk=account.pk).values().get()
    with acting(admin):
        profile = members.create_member(admin, members.MemberDraft(name="Achieng"))
        profile = members.link_account(admin, profile.pk, account.pk, match(profile.version))
        profile = members.archive_member(admin, profile.pk, "Left the team", match(profile.version))
        members.delete_member(admin, profile.pk, match(profile.version))
    assert not TeamMember.objects.filter(pk=profile.pk).exists()
    assert AppUser.objects.filter(pk=account.pk).values().get() == before
    assert RoleGrant.objects.filter(user=account, revoked_at__isnull=True).count() == 1
    with rls_transaction(SYSTEM_CONTEXT):
        recorded = AuditEvent.objects.filter(resource_id=str(profile.pk)).order_by("created_at")
        assert [event.action for event in recorded] == [
            "team.member.create",
            "team.member.link",
            "team.member.archive",
            "team.member.delete",
        ]


def test_an_account_named_by_a_profile_cannot_be_deleted() -> None:
    account = new_user()
    member(user=account)
    with pytest.raises(ProtectedError):
        account.delete()


def test_a_profile_is_deleted_only_once_archived_and_unused(admin: AppUser, acting: Acting) -> None:
    owner = member()
    _task(admin, owner)
    with acting(admin):
        with pytest.raises(ConflictError, match="Archive"):
            members.delete_member(admin, owner.pk, match(1))
        members.archive_member(admin, owner.pk, "Left", match(1))
        with pytest.raises(ConflictError, match="other records"):
            members.delete_member(admin, owner.pk, match(2))


def test_a_former_owner_in_the_history_of_a_task_keeps_their_profile(admin: AppUser, acting: Acting) -> None:
    former, assigned_since, owner = member(), member(), member()
    task = _task(admin, former)
    with acting(admin):
        tasks.update_task(admin, task.pk, {"owner_id": assigned_since.pk}, match(1))
        tasks.update_task(admin, task.pk, {"owner_id": owner.pk}, match(2))
        for person in (former, assigned_since):
            members.archive_member(admin, person.pk, "Left", match(1))
            with pytest.raises(ConflictError, match="other records"):
                members.delete_member(admin, person.pk, match(2))


@pytest.mark.production_database
def test_the_database_keeps_a_profile_that_the_history_names(
    admin: AppUser, production_database: None, probe_role: str
) -> None:
    former, owner, unused = member(), member(), member()
    task = _task(admin, former)
    with as_person(admin):
        tasks.update_task(admin, task.pk, {"owner_id": owner.pk}, match(1))
    with as_probe(actor_context_for_user(admin)):
        refused("23514", TeamMember.objects.filter(pk=former.pk).delete)
        assert TeamMember.objects.filter(pk=unused.pk).delete()[0] == 1


def test_only_a_system_admin_deletes_and_only_organization_roles_change_the_roster(
    admin: AppUser, acting: Acting
) -> None:
    profile = member()
    leader = new_user(Role.LEADERSHIP_COORDINATOR)
    coordinator = scoped_user(Role.EVENT_COORDINATOR, make_event(admin).pk)
    with acting(coordinator):
        assert member_reads.get_member(coordinator, profile.pk).pk == profile.pk
    with acting(leader):
        members.archive_member(leader, profile.pk, "Left", match(1))
        with pytest.raises(PermissionDeniedError):
            members.delete_member(leader, profile.pk, match(2))
    with acting(coordinator), pytest.raises(PermissionDeniedError):
        members.create_member(coordinator, members.MemberDraft(name="Someone"))


def test_an_account_has_one_profile(admin: AppUser, acting: Acting) -> None:
    account, second = new_user(), member()
    member(user=account)
    with acting(admin), pytest.raises(ConflictError, match="already has"):
        members.link_account(admin, second.pk, account.pk, match(1))


@pytest.mark.security_authz
def test_an_event_role_reads_and_changes_only_tasks_of_events_it_holds(admin: AppUser, acting: Acting) -> None:
    mine, other = make_event(admin), make_event(admin)
    owner = member()
    own = _task(admin, owner, event_id=mine.pk)
    foreign = _task(admin, owner, event_id=other.pk)
    shared = _task(admin, owner)
    coordinator = scoped_user(Role.EVENT_COORDINATOR, mine.pk)
    with acting(coordinator):
        assert [task.pk for task in task_reads.list_tasks(coordinator, cursor=None, limit=50).items] == [own.pk]
        for hidden in (foreign, shared):
            with pytest.raises(NotFoundError):
                task_reads.get_task(coordinator, hidden.pk)
            with pytest.raises(NotFoundError):
                tasks.update_task(coordinator, hidden.pk, {"title": "Mine"}, match(1))
            with pytest.raises(NotFoundError):
                tasks.move_task(coordinator, hidden.pk, TaskCommand.START, "", match(1))
        with pytest.raises(PermissionDeniedError):
            tasks.update_task(coordinator, own.pk, {"event_id": other.pk}, match(1))
        with pytest.raises(PermissionDeniedError):
            tasks.update_task(coordinator, own.pk, {"event_id": None}, match(1))
        with pytest.raises(PermissionDeniedError):
            tasks.create_task(coordinator, tasks.TaskDraft(title="Everywhere", owner_id=owner.pk))
        changed = tasks.update_task(coordinator, own.pk, {"title": "Book two halls"}, match(1))
    assert (changed.title, changed.version) == ("Book two halls", 2)


def test_a_participant_moves_a_task_but_does_not_edit_it(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    helper = scoped_user(Role.MISSION_TEAM_MEMBER, event.pk)
    task = _task(admin, member(), event_id=event.pk, collaborator_ids=(member(user=helper).pk,))
    with acting(helper):
        with pytest.raises(PermissionDeniedError):
            tasks.update_task(helper, task.pk, {"title": "Other"}, match(1))
        moved = tasks.move_task(helper, task.pk, TaskCommand.COMPLETE, "", match(1))
        assert moved.completed_at is not None
        assert [change.kind for change in task_reads.task_history(helper, task.pk, cursor=None, limit=9).items] == [
            "CREATED",
            "TRANSITION",
        ]


@pytest.mark.security_authz
def test_a_participant_whose_grant_ended_no_longer_sees_the_task(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    helper = scoped_user(
        Role.MISSION_TEAM_MEMBER,
        event.pk,
        valid_from=timezone.now() - timedelta(days=9),
        valid_until=timezone.now() - timedelta(days=1),
    )
    task = _task(admin, member(user=helper), event_id=event.pk)
    with acting(helper), pytest.raises(PermissionDeniedError):
        task_reads.get_task(helper, task.pk)


def test_a_coordinator_moves_other_peoples_tasks_while_the_rule_allows_it(
    admin: AppUser, acting: Acting, monkeypatch: pytest.MonkeyPatch
) -> None:
    event = make_event(admin)
    task = _task(admin, member(), event_id=event.pk)
    coordinator = scoped_user(Role.EVENT_COORDINATOR, event.pk)
    with acting(coordinator):
        tasks.move_task(coordinator, task.pk, TaskCommand.START, "", match(1))
        monkeypatch.setattr(rules, "COORDINATORS_MOVE_OTHERS_TASKS", False)
        with pytest.raises(PermissionDeniedError):
            tasks.move_task(coordinator, task.pk, TaskCommand.COMPLETE, "", match(2))


@pytest.mark.parametrize("command", list(TaskCommand))
@pytest.mark.parametrize("state", list(TaskState))
def test_every_move_outside_the_table_is_refused(state: TaskState, command: TaskCommand) -> None:
    move = MOVES[command]
    if state in move.sources:
        assert next_state(state, command, "because") == move.target
        if move.needs_reason:
            with pytest.raises(ValidationError):
                next_state(state, command, "")
    else:
        with pytest.raises(ConflictError):
            next_state(state, command, "because")


def test_a_closed_task_is_reopened_before_it_is_edited(admin: AppUser, acting: Acting) -> None:
    task = _task(admin, member())
    with acting(admin):
        tasks.move_task(admin, task.pk, TaskCommand.COMPLETE, "", match(1))
        with pytest.raises(ConflictError, match="Reopen"):
            tasks.update_task(admin, task.pk, {"title": "Late"}, match(2))
        reopened = tasks.move_task(admin, task.pk, TaskCommand.REOPEN, "Not finished", match(2))
    assert (reopened.state, reopened.completed_at) == ("TODO", None)


def test_reassigning_a_task_keeps_history_and_wants_current_members(admin: AppUser, acting: Acting) -> None:
    owner, helper, gone = member(), member(), member()
    task = _task(admin, owner, collaborator_ids=(helper.pk,))
    with acting(admin):
        members.archive_member(admin, gone.pk, "Left", match(1))
        with pytest.raises(ValidationError, match="current"):
            tasks.update_task(admin, task.pk, {"owner_id": gone.pk}, match(1))
        with pytest.raises(ValidationError, match="already on the task"):
            tasks.update_task(admin, task.pk, {"owner_id": helper.pk}, match(1))
        changed = tasks.update_task(admin, task.pk, {"owner_id": helper.pk, "collaborator_ids": [owner.pk]}, match(1))
        assert [joined.member_id for joined in changed.collaborations.all()] == [owner.pk]
        assigned = task_reads.task_history(admin, task.pk, cursor=None, limit=9).items[-1]
    assert (assigned.kind, assigned.from_value, assigned.to_value) == ("ASSIGNED", str(owner.pk), str(helper.pk))


def test_a_task_names_only_a_registered_event(admin: AppUser, acting: Acting) -> None:
    school, owner = register_scope(ScopeType.SCHOOL, "Hilltop School"), member()
    with acting(admin), pytest.raises(ValidationError, match="event"):
        tasks.create_task(admin, tasks.TaskDraft(title="Visit", owner_id=owner.pk, event_id=school.pk))


def test_a_stale_version_is_refused(admin: AppUser, acting: Acting) -> None:
    task = _task(admin, member())
    with acting(admin):
        tasks.update_task(admin, task.pk, {"title": "First"}, match(1))
        with pytest.raises(PreconditionFailedError):
            tasks.update_task(admin, task.pk, {"title": "Second"}, match(1))


@pytest.mark.production_database
def test_the_database_refuses_a_task_on_a_scope_that_is_not_an_event(admin: AppUser) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    school = register_scope(ScopeType.SCHOOL, "Hilltop School")
    task = _task(admin, member())
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE teams_task SET event_id = %s, event_kind = 'EVENT' WHERE id = %s", [school.pk, task.pk])
    change = TaskChange.objects.get(task=task)
    with pytest.raises(DatabaseError), transaction.atomic():
        TaskChange.objects.filter(pk=change.pk).update(reason="Rewritten")


@pytest.mark.security_authz
def test_who_left_the_team_is_for_the_organization_to_see(admin: AppUser, acting: Acting) -> None:
    gone, here = member(), member()
    coordinator = scoped_user(Role.EVENT_COORDINATOR, make_event(admin).pk)
    with acting(admin):
        members.archive_member(admin, gone.pk, "Private reason", match(1))
        assert [m.pk for m in member_reads.list_members(admin, cursor=None, limit=9, archived=True).items] == [gone.pk]
    with acting(coordinator):
        assert [m.pk for m in member_reads.list_members(coordinator, cursor=None, limit=9).items] == [here.pk]
        with pytest.raises(NotFoundError):
            member_reads.get_member(coordinator, gone.pk)
        with pytest.raises(PermissionDeniedError):
            member_reads.list_members(coordinator, cursor=None, limit=9, archived=True)
        if connection.vendor == "postgresql":
            assert not TeamMember.objects.filter(pk=gone.pk).exists()


@pytest.mark.security_authz
@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_lets_a_participant_move_a_task_and_nothing_else(admin: AppUser, acting: Acting) -> None:
    here, there = make_event(admin), make_event(admin)
    helper = scoped_user(Role.MISSION_TEAM_MEMBER, here.pk)
    grant(helper, Role.MISSION_TEAM_MEMBER, ScopeType.EVENT, scope_id=there.pk)
    task = _task(admin, member(user=helper), event_id=here.pk)
    rows = Task.objects.filter(pk=task.pk)
    with acting(helper):
        refused("42501", rows.update, title="Mine")
        refused("42501", rows.update, event=there.pk)
        refused("42501", rows.update, owner=member().pk)
        assert rows.update(state="IN_PROGRESS") == 1


@pytest.mark.security_authz
def test_authority_is_judged_before_the_version(admin: AppUser, acting: Acting) -> None:
    """A stale-version answer would tell someone without authority which version is live."""
    event = make_event(admin)
    helper = scoped_user(Role.MISSION_TEAM_MEMBER, event.pk)
    task = _task(admin, member(user=helper), event_id=event.pk)
    with acting(helper), pytest.raises(PermissionDeniedError):
        tasks.update_task(helper, task.pk, {"title": "Other"}, match(99))


def test_a_participants_move_records_which_rule_allowed_it(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    helper = scoped_user(Role.MISSION_TEAM_MEMBER, event.pk)
    task = _task(admin, member(user=helper), event_id=event.pk)
    with acting(helper):
        tasks.move_task(helper, task.pk, TaskCommand.START, "", match(1))
    with rls_transaction(SYSTEM_CONTEXT):
        entry = AuditEvent.objects.get(action="team.task.move")
    assert (entry.policy_id, entry.actor_role) == ("pol.task.participant.v1", "Mission team member")


@pytest.mark.security_authz
def test_someone_whose_time_on_the_team_ended_no_longer_reaches_their_tasks(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    helper = scoped_user(Role.MISSION_TEAM_MEMBER, event.pk)
    profile = member(user=helper)
    task = _task(admin, profile, event_id=event.pk)
    today = timezone.localdate()
    with as_person(admin):
        members.update_member(admin, profile.pk, {"active_until": today}, match(1))
    with acting(helper):
        assert task_reads.get_task(helper, task.pk).pk == task.pk
        assert Task.objects.filter(pk=task.pk).exists()
    with as_person(admin):
        members.update_member(admin, profile.pk, {"active_until": today - timedelta(days=1)}, match(2))
    with acting(helper):
        with pytest.raises(NotFoundError):
            task_reads.get_task(helper, task.pk)
        with pytest.raises(NotFoundError):
            tasks.move_task(helper, task.pk, TaskCommand.START, "", match(1))
        if connection.vendor == "postgresql":
            assert not Task.objects.filter(pk=task.pk).exists()


def test_the_database_counts_days_in_the_organizations_time_zone(production_database: None) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT prosrc FROM pg_proc WHERE proname = 'teams_actor_takes_part'")
        assert f"AT TIME ZONE '{settings.TIME_ZONE}'" in cursor.fetchone()[0]


def test_history_is_paged_and_says_why(admin: AppUser, acting: Acting) -> None:
    task = _task(admin, member())
    with acting(admin):
        for version in range(1, 5):
            command = TaskCommand.BLOCK if version % 2 else TaskCommand.START
            tasks.move_task(admin, task.pk, command, f"Reason {version}" if version % 2 else "", match(version))
        seen, cursor = [], None
        while True:
            page = task_reads.task_history(admin, task.pk, cursor=cursor, limit=2)
            seen += [(change.kind, change.to_value, change.reason, change.actor_id) for change in page.items]
            cursor = page.next_cursor
            if cursor is None:
                break
    assert [(kind, to) for kind, to, _, _ in seen[1:]] == [("TRANSITION", "BLOCKED"), ("TRANSITION", "IN_PROGRESS")] * 2
    assert [reason for _, _, reason, _ in seen] == ["", "Reason 1", "", "Reason 3", ""]
    assert {actor for *_, actor in seen} == {admin.pk}


def test_the_database_knows_the_same_moves() -> None:
    module = importlib.import_module("apps.teams.migrations.0002_team_rules")
    moves = {(source.value, move.target.value): move.needs_reason for move in MOVES.values() for source in move.sources}
    assert set(module.MOVES) == set(moves)
    assert set(module.MOVES_WITH_REASON) == {pair for pair, needs_reason in moves.items() if needs_reason}


@pytest.mark.security_authz
@pytest.mark.production_database
def test_the_database_refuses_illegal_moves(admin: AppUser, production_database: None, probe_role: str) -> None:
    owner = member()
    legal = importlib.import_module("apps.teams.migrations.0002_team_rules").MOVES
    for source in TaskState:
        for target in TaskState:
            if source == target:
                continue
            task = _task(admin, owner)
            rows = Task.objects.filter(pk=task.pk)
            with as_person(admin), without_triggers():
                rows.update(state=source.value, completed_at=timezone.now() if source == TaskState.DONE else None)
            done = timezone.now() if target == TaskState.DONE else None
            change = {"state": target.value, "completed_at": done, "state_reason": "Because"}
            with as_probe(actor_context_for_user(admin)):
                if (source.value, target.value) in legal:
                    assert rows.update(**change) == 1
                else:
                    refused("23514", rows.update, **change)
    task = _task(admin, owner)
    rows = Task.objects.filter(pk=task.pk)
    with as_probe(actor_context_for_user(admin)):
        refused("23514", rows.update, state="BLOCKED", state_reason="  ")
        refused("23514", rows.update, state_reason="No move")
        refused("23514", Task.objects.create, title="Done already", owner=owner, state="IN_PROGRESS")
        rows.update(state="CANCELLED", state_reason="Not needed")
        refused("23514", rows.update, title="Rewritten")


@pytest.mark.security_authz
@pytest.mark.production_database
def test_nobody_writes_history_by_hand(admin: AppUser, production_database: None, probe_role: str) -> None:
    task, someone = _task(admin, member()), new_user()
    context = actor_context_for_user(admin)
    assert context is not None
    for actor in (context, context.as_system()):
        with as_probe(actor):
            for person in (admin, someone):
                refused("42501", TaskChange.objects.create, task=task, actor=person, kind="TRANSITION", to_value="DONE")
            Task.objects.filter(pk=task.pk).update(title=task.title)
    with as_probe(context):
        before = timezone.now()
        Task.objects.filter(pk=task.pk).update(state="IN_PROGRESS", updated_at=before - timedelta(days=30))
        entry = TaskChange.objects.get(task=task, kind="TRANSITION")
    assert (entry.actor_id, entry.from_value, entry.to_value) == (admin.pk, "TODO", "IN_PROGRESS")
    assert abs(entry.created_at - before) < timedelta(minutes=1)
