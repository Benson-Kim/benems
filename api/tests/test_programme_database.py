"""Row-level security on team, mission and finance tables, as a role that cannot bypass it."""

from __future__ import annotations

import importlib

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.db.models import Model

from apps.finance.domain.allocations import AllocationStep
from apps.finance.models import EventBudgetLine, FundMovement, FundPool, MissionAllocation
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role, ScopeType
from apps.missions.models import FacilitatorAssignment, MissionTrip, ProgrammeEvent, RetreatDay, RetreatSession
from apps.missions.services import retreats
from apps.platform.db.append_only import NO_TRUNCATE_SUFFIX
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.teams.models import Task, TaskChange, TaskCollaborator, TeamMember
from apps.teams.services import tasks
from tests.conftest import as_probe
from tests.programme import (
    Funded,
    as_person,
    funded_mission,
    make_day,
    make_draft,
    make_session,
    member,
    new_user,
    refused,
    scoped_user,
    soon,
    step,
)

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database"),
]

LABELS = ("teams", "missions", "finance")
MODELS = [model for label in LABELS for model in apps.get_app_config(label).get_models(include_auto_created=True)]


def test_every_table_enables_and_forces_row_level_security() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relkind = 'r' AND relname ~ '^(teams|missions|finance)_'"
        )
        found = dict(cursor.fetchall())
    assert set(found) == {model._meta.db_table for model in MODELS}
    assert [table for table, protected in found.items() if not protected] == []


@pytest.mark.parametrize("model", [FundMovement, TaskChange])
def test_the_ledger_and_the_task_history_cannot_be_emptied(model: type[Model]) -> None:
    table = model._meta.db_table
    with connection.cursor() as cursor:
        # The test database switches this trigger off; the rollback after the test does so again.
        cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER {table}{NO_TRUNCATE_SUFFIX}")
        with pytest.raises(DatabaseError, match=f"{table} is append-only"), transaction.atomic():
            cursor.execute(f"TRUNCATE {table}")


@pytest.mark.parametrize(
    ("module", "name", "action"),
    [
        ("teams.migrations.0002_team_rules", "MANAGERS", Action.TEAM_MANAGE),
        ("teams.migrations.0002_team_rules", "MEMBER_DELETERS", Action.TEAM_DELETE),
        ("teams.migrations.0002_team_rules", "ACCOUNT_LINKERS", Action.TEAM_LINK_ACCOUNT),
        ("missions.migrations.0002_mission_rules", "VIEWERS", Action.EVENT_VIEW),
        ("missions.migrations.0002_mission_rules", "EDITORS", Action.EVENT_EDIT),
        ("finance.migrations.0002_finance_rules", "VIEWERS", Action.BUDGET_VIEW),
        ("finance.migrations.0002_finance_rules", "BUDGET_EDITORS", Action.BUDGET_EDIT),
        ("finance.migrations.0002_finance_rules", "ALLOCATION_EDITORS", Action.ALLOCATION_EDIT),
        ("finance.migrations.0002_finance_rules", "ALLOCATION_EDITORS", Action.ALLOCATION_PAY),
        ("finance.migrations.0002_finance_rules", "POOL_MANAGERS", Action.FUND_POOL_MANAGE),
    ],
)
def test_the_database_names_the_roles_of_the_policy(module: str, name: str, action: Action) -> None:
    roles = getattr(importlib.import_module(f"apps.{module}"), name)
    assert set(roles) == {role.value for role in RULES[action].roles}


def test_the_task_policy_names_every_role() -> None:
    module = importlib.import_module("apps.teams.migrations.0002_team_rules")
    assert set(module.EVERY_ROLE) == {role.value for role in Role}


def _fill() -> tuple[Funded, Funded]:
    """Two missions, each with a row in every event-owned table."""
    missions = []
    for number in range(2):
        m = funded_mission()
        step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
        event = ProgrammeEvent.objects.get(pk=m.mission.pk)
        session = make_session(m.admin, make_day(m.admin, event), soon(24 * (number + 1)))
        with as_person(m.admin):
            retreats.assign_facilitator(m.admin, session.pk, member().pk)
            tasks.create_task(
                m.admin,
                tasks.TaskDraft(title="Pack", owner_id=member().pk, collaborator_ids=(member().pk,), event_id=event.pk),
            )
        missions.append(m)
    return missions[0], missions[1]


EVENT_TABLES: dict[type[Model], str] = {
    ProgrammeEvent: "id",
    MissionTrip: "event_id",
    RetreatDay: "event_id",
    RetreatSession: "event_id",
    FacilitatorAssignment: "event_id",
    EventBudgetLine: "event_id",
    MissionAllocation: "mission_id",
    Task: "event_id",
    TaskCollaborator: "task__event_id",
    TaskChange: "task__event_id",
    FundMovement: "budget_line__event_id",
}


def test_an_event_role_is_confined_to_its_event_in_every_table(probe_role: str) -> None:
    mine, other = _fill()
    event_id = mine.mission.pk
    lead = scoped_user(Role.MISSION_COORDINATOR, event_id, include_descendants=True)
    with as_probe(actor_context_for_user(lead)):
        for model, column in EVENT_TABLES.items():
            seen = set(model._default_manager.values_list(column, flat=True))
            assert seen == {event_id}, model.__name__
        assert FundPool.objects.count() == 0
        for model, column in EVENT_TABLES.items():
            if hasattr(model, "version"):
                foreign = model._default_manager.filter(**{column: other.mission.pk})
                assert foreign.update(version=99) == 0
    with rls_transaction(SYSTEM_CONTEXT):
        assert not EventBudgetLine.objects.filter(version=99).exists()


def test_without_an_actor_or_a_grant_every_table_is_empty(probe_role: str) -> None:
    _fill()
    for context in (None, actor_context_for_user(new_user())):
        with as_probe(context):
            for model in MODELS:
                assert model._default_manager.count() == 0, model.__name__


def test_an_event_role_cannot_write_into_another_event(probe_role: str) -> None:
    mine, other = _fill()
    lead = scoped_user(Role.MISSION_COORDINATOR, mine.mission.pk)
    foreign = other.mission.pk
    owner = member()
    with as_probe(actor_context_for_user(lead)):
        refused("42501", lambda: Task.objects.create(title="X", owner=owner, event_id=foreign, event_kind="EVENT"))
        refused("42501", lambda: Task.objects.create(title="X", owner=owner))
        refused(
            "42501",
            lambda: EventBudgetLine.objects.create(
                event_id=foreign, currency="KES", category="OTHER", description="X", planned_minor=1
            ),
        )
        refused("42501", lambda: TeamMember.objects.create(name="X"))
        refused("42501", lambda: FundPool.objects.create(name="X", currency="KES"))
        assert FundPool.objects.update(pool_balance_minor=1) == 0


def test_a_retreat_day_grant_opens_that_day_and_its_event(probe_role: str) -> None:
    _fill()
    day = RetreatDay.objects.order_by("created_at").first()
    assert day is not None
    lead = scoped_user(Role.RETREAT_COORDINATOR, day.pk, ScopeType.RETREAT_DAY)
    with as_probe(actor_context_for_user(lead)):
        assert set(RetreatDay.objects.values_list("pk", flat=True)) == {day.pk}
        assert set(ProgrammeEvent.objects.values_list("pk", flat=True)) == {day.event_id}
        assert RetreatSession.objects.count() == 0
        assert ProgrammeEvent.objects.update(venue="Hall") == 0
