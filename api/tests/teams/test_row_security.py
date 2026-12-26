"""What each person can reach in the database itself, connected the way the application is in production."""

from __future__ import annotations

import importlib
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from functools import partial
from typing import Any

import pytest
from django.db import ProgrammingError, connection, models, transaction
from django.db.utils import DatabaseError, IntegrityError
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.platform.services.rls import ActorContext, rls_transaction
from apps.teams import models as m
from apps.teams.domain import rules
from apps.teams.domain.enums import DutyScopeType, TaskCommand, TeamVolunteerRole
from apps.teams.services import context, members, queries
from tests.conftest import PROBE_ROLE, as_probe, change_account, context_of, no_truncate_triggers
from tests.teams.support import REASON, Team, account_of, fresh, match, person, scoped

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database", "probe_role"),
]
TABLES: tuple[type[models.Model], ...] = (
    m.TeamMember,
    m.TeamMemberVolunteerRole,
    m.DutyAssignment,
    m.Task,
    m.TaskCollaborator,
    m.TaskChange,
)
migration = importlib.import_module("apps.teams.migrations.0002_teams_rls_and_worm")


def _context(user: AppUser) -> ActorContext:
    return context_of(user)


@contextmanager
def _signed_in(user: AppUser, *, system: bool = False) -> Iterator[None]:
    """One request of its own: earlier writes in the test's transaction leave waiting checks running at once."""
    with as_probe(_context(user).as_system() if system else _context(user)), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        yield


def _refused(work: Callable[[], object], says: str = "", state: str = "42501") -> None:
    with pytest.raises(DatabaseError) as refusal, transaction.atomic():
        work()
    assert getattr(refusal.value.__cause__, "sqlstate", "") == state, refusal.value
    assert says in str(refusal.value)


@pytest.fixture
def scene(team: Team) -> dict[str, Any]:
    owner = team.member_with_account(person(Role.CONTENT_EDITOR), volunteer_roles=(TeamVolunteerRole.MENTOR,))
    helper = team.member_with_account(person(Role.CONTENT_EDITOR))
    archived_member = team.archived(team.member_with_account(person(Role.CONTENT_EDITOR)))
    tasks = {
        "general": team.task(owner),
        "event": team.task(event_id=team.event.pk),
        "session": team.task(event_id=team.event.pk, session_id=team.session.pk, collaborator_ids=(helper.pk,)),
        "archived": team.task(owner, event_id=team.event.pk),
    }
    archive = importlib.import_module("apps.teams.services.tasks").archive_task
    tasks["archived"] = archive(team.manager, tasks["archived"].pk, REASON, expected=match(1), now=timezone.now()).task
    duties = {
        "general": team.duty(owner),
        "event": team.duty(scope_type=DutyScopeType.EVENT, scope_id=team.event.pk),
        "school": team.duty(scope_type=DutyScopeType.SCHOOL, scope_id=team.school.pk),
    }
    return {"team": team, "owner": owner, "helper": helper, "left": archived_member, "tasks": tasks, "duties": duties}


def _people(scene: dict[str, Any]) -> dict[str, AppUser]:
    team = scene["team"]
    closed = scoped(Role.EVENT_COORDINATOR, team.event)
    change_account(closed, recovery_pending=True)
    return {
        "manager": team.manager,
        "staff": person(Role.MISSION_TEAM_MEMBER),
        "event": scoped(Role.EVENT_COORDINATOR, team.event),
        "event and sessions": scoped(Role.EVENT_COORDINATOR, team.event, include_descendants=True),
        "session": scoped(Role.RETREAT_COORDINATOR, team.session),
        "event staff": scoped(Role.MISSION_TEAM_MEMBER, team.event),
        "other event": scoped(Role.EVENT_COORDINATOR, team.other_event),
        "school": scoped(Role.ACCESS_ADMINISTRATOR, team.school),
        "owner": account_of(scene["owner"]),
        "helper": account_of(scene["helper"]),
        "left": account_of(scene["left"]),
        "stranger": person(Role.CONTENT_EDITOR),
    }


def _named(rows: dict[str, Any], ids: set[uuid.UUID]) -> set[str]:
    return {name for name, row in rows.items() if row.pk in ids}


def test_each_person_sees_only_their_part(scene: dict[str, Any]) -> None:
    everything = {"general", "event", "session", "archived"}
    tasks = {
        "manager": everything,
        "staff": everything - {"archived"},
        "event": {"event", "archived"},
        "event and sessions": {"event", "session", "archived"},
        "session": {"session"},
        "event staff": {"event"},
        "owner": {"general"},
        "helper": {"session"},
    }
    duties = {
        "manager": {"general", "event", "school"},
        "event": {"event"},
        "event and sessions": {"event"},
        "school": {"school"},
        "owner": {"general"},
    }
    for name, user in _people(scene).items():
        with _signed_in(user):
            seen = set(m.Task.objects.values_list("pk", flat=True))
            held = set(m.DutyAssignment.objects.values_list("pk", flat=True))
            assert _named(scene["tasks"], seen) == tasks.get(name, set()), name
            assert _named(scene["duties"], held) == duties.get(name, set()), name
            # What hangs on a task is seen exactly with it.
            assert set(m.TaskChange.objects.values_list("task_id", flat=True)) == seen, name
            assert set(m.TaskCollaborator.objects.values_list("task_id", flat=True)) <= seen, name


def test_who_sees_the_members(scene: dict[str, Any]) -> None:
    with rls_transaction(_context(scene["team"].manager).as_system()):
        everyone = set(m.TeamMember.objects.values_list("pk", flat=True))
        current = set(m.TeamMember.objects.filter(archived_at__isnull=True).values_list("pk", flat=True))
    assert everyone > current
    for name, user in _people(scene).items():
        with _signed_in(user):
            seen = set(m.TeamMember.objects.values_list("pk", flat=True))
        expected = {
            "manager": everyone,
            "owner": {scene["owner"].pk},
            "helper": {scene["helper"].pk},
            "left": set(),
            "stranger": set(),
        }.get(name, current)
        assert seen == expected, name


def test_the_services_and_the_database_agree(scene: dict[str, Any]) -> None:
    """The two are written separately, so each would show a mistake in the other."""
    for name, user in _people(scene).items():
        now = timezone.now()
        bound = _context(user)
        caller = context.Caller(user, now, bound, load_actor(user, active_grant_id=bound.active_grant_id))
        for model, visible in (
            (m.TeamMember, context.visible_members),
            (m.DutyAssignment, context.visible_duties),
            (m.Task, context.visible_tasks),
        ):
            with caller.elevated():
                by_service = set(visible(caller).values_list("pk", flat=True))
            with _signed_in(user):
                by_database = set(model._default_manager.values_list("pk", flat=True))
            assert by_service == by_database, (name, model.__name__)


def test_a_closed_account_and_an_anonymous_request_see_nothing(scene: dict[str, Any]) -> None:
    account = account_of(scene["owner"])
    change_account(account, recovery_pending=True)
    for signed_in in (_signed_in(account), as_probe(None)):
        with signed_in:
            assert [model._default_manager.count() for model in TABLES] == [0] * len(TABLES)


def test_nobody_writes_with_their_own_rights(scene: dict[str, Any]) -> None:
    now = timezone.now()
    member = scene["owner"]
    rows: tuple[Callable[[], models.Model], ...] = (
        lambda: m.TeamMember(name="New Person", name_key="new person"),
        lambda: m.TeamMemberVolunteerRole(member=member, role="Tutor"),
        lambda: m.DutyAssignment(member=member, duty="PSS", scope_type="ORGANIZATION"),
        lambda: m.Task(title="Plan", owner=member, updated_at=now),
        lambda: m.TaskCollaborator(task=scene["tasks"]["event"], member=member),
    )
    for user in (scene["team"].manager, scene["team"].admin, account_of(member)):
        with _signed_in(user):
            for build in rows:
                _refused(lambda build=build: build().save(force_insert=True))  # type: ignore[misc]
            for model in TABLES:
                assert _touched(partial(_rewrite, model)) == 0
                assert _touched(partial(_delete, model)) == 0


def _rewrite(model: type[models.Model]) -> int:
    with connection.cursor() as cursor:
        cursor.execute(f'UPDATE "{model._meta.db_table}" SET id = id')  # noqa: S608
        return int(cursor.rowcount)


def _delete(model: type[models.Model]) -> int:
    with connection.cursor() as cursor:
        cursor.execute(f'DELETE FROM "{model._meta.db_table}"')  # noqa: S608
        return int(cursor.rowcount)


def _touched(work: Callable[[], int]) -> int:
    """Rows changed; a refusal changes none."""
    try:
        with transaction.atomic():
            return work()
    except ProgrammingError:
        return 0


# --- Guards that hold for the server's own code too -----------------------------------------------


def test_an_account_is_linked_only_to_a_current_member_and_only_while_it_works(team: Team) -> None:
    current, archived, account = team.member(), team.archived(), person()
    with _signed_in(team.admin, system=True):
        change = m.TeamMember.objects.filter
        _refused(
            lambda: change(pk=archived.pk).update(user=account, last_user=account), "archived member takes no account"
        )
        for state in ({"is_active": False}, {"deactivated_at": timezone.now()}, {"recovery_pending": True}):
            with transaction.atomic():
                AppUser.objects.filter(pk=account.pk).update(**state)
                _refused(lambda: change(pk=current.pk).update(user=account, last_user=account), "can sign in")
                transaction.set_rollback(True)
        assert change(pk=current.pk).update(user=account, last_user=account) == 1


def _swaps(member: m.TeamMember, account: AppUser) -> Iterator[Callable[[], object]]:
    """Every way to leave the account a member has had, short of erasing them."""
    row = m.TeamMember.objects.filter(pk=member.pk)
    yield lambda: row.update(user=account, last_user=account)
    yield lambda: row.update(user=None, last_user=None)
    yield lambda: row.update(user=None, last_user=account)


def test_no_statement_moves_a_named_member_to_another_account(team: Team) -> None:
    named, free, other = team.member_with_account(), team.member_with_account(), person()
    team.move(team.task(named), TaskCommand.CANCEL)
    row = m.TeamMember.objects.filter(pk=named.pk)
    with _signed_in(team.admin, system=True):
        for swap in _swaps(named, other):
            _refused(swap, "keeps their account")
        assert row.update(user=None) == 1
        for swap in _swaps(named, other):
            _refused(swap, "keeps their account")
        with pytest.raises(IntegrityError), transaction.atomic():
            row.update(user=other)
        assert row.update(user=named.user_id) == 1
        for swap in _swaps(free, other):
            with transaction.atomic():
                assert swap() == 1
                transaction.set_rollback(True)


def test_a_record_kept_by_another_module_names_a_member_too(team: Team) -> None:
    member, other = team.member_with_account(), person()
    with connection.cursor() as cursor:
        cursor.execute("CREATE TABLE teams_sample (place int, driver uuid REFERENCES teams_teammember (id))")
        cursor.execute("INSERT INTO teams_sample VALUES (1, %s)", [member.pk])
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    with _signed_in(team.admin, system=True):
        _refused(next(_swaps(member, other)), "keeps their account")


def test_a_member_is_deleted_only_when_archived_and_without_anaccount_of(team: Team) -> None:
    linked = team.member_with_account()
    current, archived_link, archived = team.member(), team.archived(linked), team.archived()
    with _signed_in(team.admin, system=True):
        for kept in (current, archived_link):
            _refused(lambda kept=kept: m.TeamMember.objects.filter(pk=kept.pk).delete())  # type: ignore[misc]
        assert m.TeamMember.objects.filter(pk=archived.pk).delete()[0] == 1


def test_a_duty_keeps_its_holder_and_a_handover_is_final(team: Team) -> None:
    giver, taker, gone = team.member(), team.member(), team.archived()
    duty = team.duty(giver)
    with _signed_in(team.manager, system=True):
        found = m.DutyAssignment.objects.filter(pk=duty.pk)
        _refused(lambda: found.update(member=taker), "keeps its holder")
        _refused(lambda: found.update(duty="PSS"), "keeps its holder")
        _refused(lambda: found.update(handover_to_member=gone, until_date=timezone.now().date()), "archived member")
        _refused(
            lambda: m.DutyAssignment.objects.create(member=gone, duty="PSS", scope_type="ORGANIZATION"),
            "archived member",
        )
        assert found.update(handover_to_member=taker, until_date=timezone.now().date()) == 1
        _refused(lambda: found.update(until_date=None, handover_to_member=None), "final")


def test_places_must_be_registered_as_what_they_are_called(team: Team) -> None:
    member = team.member()
    with _signed_in(team.manager, system=True):
        for kind, scope_id in (("SCHOOL", team.event.pk), ("EVENT", uuid.uuid4())):
            _refused(
                lambda kind=kind, scope_id=scope_id: m.DutyAssignment.objects.create(  # type: ignore[misc]
                    member=member, duty="PSS", scope_type=kind, scope_id=scope_id
                ),
                state="23503",
            )
        task = m.Task(title="Plan", owner=member)
        task.place(team.other_event.pk, team.session.pk)
        _refused(lambda: task.save(force_insert=True), "belongs to the event")
        task.place(team.school.pk, None)
        _refused(lambda: task.save(force_insert=True), state="23503")


def _step(task: m.Task, state: str, **changes: object) -> int:
    now = timezone.now()
    done = {"completed_at": now if state == "DONE" else None}
    found = m.Task.objects.filter(pk=task.pk)
    return found.update(state=state, version=models.F("version") + 1, updated_at=now, **(done | changes))


def test_the_database_allows_exactly_the_steps_of_the_domain(team: Team) -> None:
    domain = {(source, move.target) for move in rules.MOVES.values() for source in move.sources}
    assert set(migration.MOVES) == domain
    explained = {(source, move.target) for move in rules.MOVES.values() if move.needs_reason for source in move.sources}
    assert set(migration.MOVES_WITH_REASON) == explained
    task = team.task()
    # Rolled back as a whole: the history these steps would need is never written.
    with _signed_in(team.manager, system=True), transaction.atomic():
        _refused(lambda: _step(task, "IN_PROGRESS", title="Something else"), "changes nothing else")
        _refused(lambda: m.Task.objects.filter(pk=task.pk).update(title="Same version"), "version up")
        assert _step(task, "DONE") == 1
        for state in ("IN_PROGRESS", "BLOCKED", "CANCELLED"):
            _refused(lambda state=state: _step(task, state), "cannot take that step")  # type: ignore[misc]
        _refused(lambda: _step(task, "DONE", title="Late edit"), "closed task")
        _refused(lambda: _step(task, "TODO", archived_at=timezone.now(), archive_reason=REASON), "nothing else")
        transaction.set_rollback(True)


def test_a_change_without_its_history_is_refused_at_commit(team: Team) -> None:
    owner, other = team.member(), team.member()
    task = team.task(owner)
    changes: tuple[tuple[Callable[[], object], str], ...] = (
        (lambda: m.Task.objects.create(title="Plan", owner=owner), "starts its history"),
        (lambda: _step(task, "IN_PROGRESS"), "moving a task"),
        (lambda: _step(task, "TODO", owner=other), "giving a task"),
    )
    for change, says in changes:

        def commit(change: Callable[[], object] = change) -> None:
            with _signed_in(team.manager, system=True), connection.cursor() as cursor:
                change()
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

        _refused(commit, says)
    assert fresh(task).version == 1


def test_history_is_true_and_explained(team: Team) -> None:
    owner = team.member()
    task = team.task(owner)

    def write(by: AppUser = team.manager, **values: object) -> None:
        now = m.Task.objects.values_list("updated_at", flat=True).get(pk=task.pk)
        m.TaskChange.objects.create(**({"task": task, "actor_user": by, "occurred_at": now} | values))

    with _signed_in(team.manager, system=True):
        _refused(lambda: write(kind="CREATED", to_value=str(owner.pk)), "created once")
        _refused(lambda: write(kind="ASSIGNED", from_value=str(uuid.uuid4()), to_value=str(uuid.uuid4())), "assigned")
        _refused(lambda: write(kind="TRANSITION", from_value="DONE", to_value="TODO", reason=" \n"), "needs a reason")
        _refused(lambda: write(kind="TRANSITION", from_value="TODO", to_value="DONE"), "step by step")
        reopened: dict[str, Any] = {"kind": "TRANSITION", "from_value": "DONE", "to_value": "TODO", "reason": REASON}
        _refused(lambda: write(**reopened, by=team.admin), "person who made it")
        _refused(lambda: write(**reopened, occurred_at=timezone.now() + timedelta(days=1)), "with the change")


@pytest.mark.usefixtures("one_transaction_for_several")
def test_the_people_on_a_task(team: Team) -> None:
    owner, helper = team.member(), team.member()
    task = team.task(owner, collaborator_ids=(helper.pk,))
    ended = team.member(active_until=rules.organization_date(timezone.now()) - timedelta(days=1))
    closed = team.move(team.task(owner), TaskCommand.COMPLETE)
    with _signed_in(team.manager, system=True):

        def join(to: m.Task, member: m.TeamMember) -> None:
            m.TaskCollaborator.objects.create(task=to, member=member)

        _refused(lambda: join(task, owner), "not also a collaborator")
        _refused(lambda: join(task, ended), "only a current member")
        _refused(lambda: join(closed, helper), "closed task")
        _refused(lambda: _step(task, "TODO", owner=helper), "not also a collaborator")
        _refused(lambda: _step(task, "TODO", owner=team.archived()), "archived member")


@pytest.mark.parametrize("model", [m.TaskChange, m.DutyAssignment, m.Task], ids=lambda model: model.__name__)
def test_records_of_work_are_never_deleted_even_by_the_system(scene: dict[str, Any], model: type[models.Model]) -> None:
    table = model._meta.db_table
    with rls_transaction(_context(scene["team"].admin).as_system()), connection.cursor() as cursor:
        # Checks still waiting on the rows made above would keep the table from being altered.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        _refused(lambda: _delete(model), "append-only")
        trigger = dict(no_truncate_triggers(cursor)).get(table)
        if trigger:
            cursor.execute(f'ALTER TABLE "{table}" ENABLE TRIGGER "{trigger}"')
            _refused(lambda: cursor.execute(f'TRUNCATE "{table}" CASCADE'), "append-only")
    assert model is m.Task or trigger


def test_history_is_only_ever_blanked_and_only_by_the_system(team: Team) -> None:
    team.move(team.task(), TaskCommand.BLOCK)
    explained = m.TaskChange.objects.filter(kind="TRANSITION")
    silent = m.TaskChange.objects.filter(kind="CREATED")
    with _signed_in(team.admin, system=True):
        for changes in ({"reason": "Rewritten"}, {"reason": ""}, {"to_value": "DONE"}):
            _refused(lambda changes=changes: explained.update(**changes), "append-only")  # type: ignore[misc]
        _refused(lambda: explained.update(reason="[erased]", to_value="DONE"), "append-only")
        _refused(lambda: silent.update(reason="[erased]"), "append-only")
        assert explained.update(reason="[erased]") == 1
        _refused(lambda: explained.update(reason=REASON), "append-only")


def test_an_erasure_only_ever_clears_the_graduate_of_a_task(team: Team) -> None:
    task = team.move(team.task(graduate_id=uuid.uuid4(), description="Visit"), TaskCommand.COMPLETE)
    row = m.Task.objects.filter(pk=task.pk)
    blank = {"title": "[erased]", "description": "[erased]"}
    with _signed_in(team.admin, system=True):
        _refused(lambda: row.update(**blank, graduate_id=uuid.uuid4()), "counts its version up")
        _refused(lambda: row.update(graduate_id=None), "counts its version up")
        assert row.update(**blank, graduate_id=None) == 1
        _refused(lambda: row.update(graduate_id=uuid.uuid4()), "counts its version up")


def test_two_current_members_cannot_share_a_name(team: Team) -> None:
    member = team.member("Amina Otieno")
    with _signed_in(team.manager, system=True):
        with pytest.raises(IntegrityError), transaction.atomic():
            m.TeamMember.objects.create(name="Amina Otieno", name_key="amina otieno")
        with pytest.raises(IntegrityError), transaction.atomic():
            m.TeamMember.objects.filter(pk=member.pk).update(name=" Amina Otieno")


def test_the_database_and_the_policy_name_the_same_roles() -> None:
    assert set(migration.TEAM_ROLES) == {role.value for role in context.TEAM_ROLES}
    assert set(migration.TASK_STAFF_ROLES) == {role.value for role in context.TASK_STAFF_ROLES}


def test_the_constraints_the_services_read_exist() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'teams_teammember'")
        names = {name for (name,) in cursor.fetchall()}
    assert {members.ONE_CURRENT_NAME, members.ONE_GRADUATE, members.ONE_ACCOUNT} <= names


def test_the_policies_look_grants_up_once_for_each_statement(scene: dict[str, Any]) -> None:
    """A per-row lookup would make a long list slow for everybody."""
    with _signed_in(scene["team"].manager), connection.cursor() as cursor:
        for model in (m.TeamMember, m.DutyAssignment, m.Task):
            cursor.execute(f"EXPLAIN (VERBOSE, COSTS OFF) SELECT id FROM {model._meta.db_table}")  # noqa: S608
            plan = [line for (line,) in cursor.fetchall()]
            filters = " ".join(line for line in plan if "Filter:" in line)
            assert "InitPlan" in " ".join(plan), model
            assert "app_" not in filters, filters
            assert "teams_actor" not in filters, filters


def _own_everything_as_the_probe() -> None:
    """Hand the tables and functions to the ordinary role, as when it also ran the migrations."""
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT CREATE ON SCHEMA public TO {PROBE_ROLE}")
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            """
            SELECT format('ALTER TABLE %%I OWNER TO %%I', tablename, %s::text) FROM pg_tables
            WHERE schemaname = 'public'
            UNION ALL
            SELECT format('ALTER FUNCTION %%s OWNER TO %%I', p.oid::regprocedure, %s::text) FROM pg_proc p
            WHERE p.pronamespace = 'public'::regnamespace
              AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
            """,
            [PROBE_ROLE, PROBE_ROLE],
        )
        for (statement,) in cursor.fetchall():
            cursor.execute(statement)
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


@pytest.mark.parametrize("owns_the_tables", [False, True], ids=["application role", "owner role"])
@pytest.mark.usefixtures("one_transaction_for_several")
def test_the_whole_flow_works_without_rights_beyond_the_policies(team: Team, owns_the_tables: bool) -> None:
    accounts = person(Role.CONTENT_EDITOR), person(Role.CONTENT_EDITOR)
    if owns_the_tables:
        _own_everything_as_the_probe()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL ROLE {PROBE_ROLE}")
        now = timezone.now()
        owner, helper = (team.member_with_account(account) for account in accounts)
        task = team.task(owner, collaborator_ids=(helper.pk,), event_id=team.event.pk, session_id=team.session.pk)
        started = team.move(task, TaskCommand.START, by=accounts[1])
        team.move(started, TaskCommand.COMPLETE, by=accounts[0])
        assert len(queries.list_task_history(accounts[0], task.pk, cursor=None, limit=10, now=now).items) == 3
        assert queries.get_my_member(accounts[0], now=now) is not None
        duty = team.duty(owner, scope_type=DutyScopeType.EVENT, scope_id=team.event.pk)
        assert queries.get_duty(accounts[0], duty.pk, now=now).member_name == owner.name
        assert queries.summary(team.manager, now=now).tasks.total == 1
        gone = team.archived()
        members.delete_member(team.admin, gone.pk, expected=match(gone.version), now=now)
        cursor.execute("RESET ROLE")
