"""What each person can reach in the database itself, connected the way the application is in production."""

from __future__ import annotations

import importlib
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from django.db import DatabaseError, ProgrammingError, connection, models, transaction
from django.db.models import F
from django.utils import timezone

from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.missions import models as m
from apps.missions.domain import rules
from apps.missions.domain.enums import Attendance, EventPhase, PhaseCommand
from apps.missions.selectors import queries, visibility
from apps.missions.selectors.queries import PageAsk
from apps.missions.services.context import Caller
from apps.missions.services.packs import prepare_pack
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.rls import ActorContext, rls_transaction
from apps.teams.models import TeamMember
from tests.conftest import PROBE_ROLE, as_probe, change_account, context_of, no_truncate_triggers
from tests.missions.support import (
    ARRIVAL,
    FIRST_RETREAT_DAY,
    Programme,
    at,
    cleared,
    fresh,
    holding,
    now,
    open_trip,
    person,
)

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database", "probe_role"),
]
migration = importlib.import_module("apps.missions.migrations.0002_mission_rules")
TABLES: tuple[type[models.Model], ...] = (
    m.ProgrammeEvent,
    m.MissionTripProfile,
    m.SchoolVisitProfile,
    m.RetreatDay,
    m.RetreatSession,
    m.EventParticipation,
    m.VolunteerAssignment,
    m.RetreatDayAttendance,
    m.SchoolCohortDayCount,
    m.LogisticsItem,
    m.PlanApproval,
    m.ScheduleChange,
    m.ProgrammeReminderIntent,
    m.OperationsPackTicket,
)


def _context(user: AppUser) -> ActorContext:
    return context_of(user)


@contextmanager
def _signed_in(user: AppUser, *, system: bool = False) -> Iterator[None]:
    with as_probe(_context(user).as_system() if system else _context(user)), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        yield


def _refused(work: Callable[[], object], says: str = "", state: str = "42501") -> None:
    with pytest.raises(DatabaseError) as refusal, transaction.atomic():
        work()
    assert getattr(refusal.value.__cause__, "sqlstate", "") == state, refusal.value
    assert says in str(refusal.value)


@pytest.fixture
def scene(programme: Programme) -> dict[str, Any]:
    """Something in every table, and people whose access starts at each level."""
    day, session = programme.days[0], programme.sessions[0]
    guest = programme.participant()
    programme.participant(programme.visit)
    programme.item()
    programme.item(programme.retreat, label="Tents")
    programme.count()
    programme.count(programme.days[1])
    programme.propose(programme.member(), programme.trip, starts_at=at(ARRIVAL, 8), ends_at=at(ARRIVAL, 9))
    programme.propose(programme.member(), day_id=day.pk, session_id=session.pk)
    programme.propose(programme.member(), day_id=programme.days[1].pk, session_id=programme.sessions[1].pk)
    retreats = importlib.import_module("apps.missions.services.retreats")
    entry = retreats.AttendanceEntry(guest.pk, Attendance.ATTENDED)
    retreats.record_day_attendance(programme.coordinator, day.pk, [entry], now=now())
    programme.shift(1)
    programme.approve_all()
    office = cleared()
    prepare_pack(office, programme.trip.pk, "Field copy", now=now())
    closed = holding(Role.MISSION_COORDINATOR, ScopeType.EVENT, programme.trip.pk, include_descendants=True)
    change_account(closed, recovery_pending=True)
    coordinator, retreat = Role.MISSION_COORDINATOR, Role.RETREAT_COORDINATOR
    people = {
        "everything": programme.coordinator,
        "pack holder": office,
        "trip": holding(coordinator, ScopeType.EVENT, programme.trip.pk, include_descendants=False),
        "trip and parts": holding(coordinator, ScopeType.EVENT, programme.trip.pk, include_descendants=True),
        "visit": holding(coordinator, ScopeType.EVENT, programme.visit.pk),
        "retreat": holding(retreat, ScopeType.EVENT, programme.retreat.pk, include_descendants=False),
        "retreat and days": holding(retreat, ScopeType.EVENT, programme.retreat.pk, include_descendants=True),
        "day": holding(retreat, ScopeType.RETREAT_DAY, day.pk),
        "session": holding(Role.GRADUATE_FACILITATOR, ScopeType.RETREAT_SESSION, session.pk),
        "another trip": holding(
            coordinator,
            ScopeType.EVENT,
            open_trip(programme.coordinator, starts_on=None, ends_on=None, year=ARRIVAL.year + 1).pk,
            include_descendants=True,
        ),
        "other work": person(Role.SCHOLARSHIP_COORDINATOR),
        "closed": closed,
    }
    return {"programme": programme, "people": people}


def _held(user: AppUser | None) -> dict[str, int]:
    with _signed_in(user) if user else as_probe(None):
        return {model.__name__: model._default_manager.count() for model in TABLES}


def test_a_trip_alone_opens_nothing_below_it(scene: dict[str, Any]) -> None:
    plan, people = scene["programme"], scene["people"]
    with _signed_in(people["trip"]):
        assert [one.pk for one in m.ProgrammeEvent.objects.all()] == [plan.trip.pk]
        assert {one.subject_id for one in m.ScheduleChange.objects.all()} == {plan.trip.pk}
        assert {one.subject_id for one in m.ProgrammeReminderIntent.objects.all()} == {plan.trip.pk}
        for model in (m.SchoolVisitProfile, m.RetreatDay, m.RetreatSession, m.EventParticipation):
            assert not model._default_manager.exists(), model


def test_a_day_opens_itself_and_its_sessions_only(scene: dict[str, Any]) -> None:
    plan, people = scene["programme"], scene["people"]
    with _signed_in(people["day"]):
        assert [one.pk for one in m.RetreatDay.objects.all()] == [plan.days[0].pk]
        assert [one.pk for one in m.RetreatSession.objects.all()] == [plan.sessions[0].pk]
        assert {one.day_id for one in m.VolunteerAssignment.objects.all()} == {plan.days[0].pk}
        assert {one.day_id for one in m.SchoolCohortDayCount.objects.all()} == {plan.days[0].pk}
    with _signed_in(people["session"]):
        assert [one.pk for one in m.RetreatSession.objects.all()] == [plan.sessions[0].pk]
        assert m.VolunteerAssignment.objects.count() == 1
        assert not m.RetreatDay.objects.exists()
        assert not m.SchoolCohortDayCount.objects.exists()
    closed_to_both = {
        "ProgrammeEvent",
        "MissionTripProfile",
        "SchoolVisitProfile",
        "LogisticsItem",
        "PlanApproval",
        "ScheduleChange",
        "ProgrammeReminderIntent",
        "OperationsPackTicket",
    }
    for name in ("day", "session"):
        assert {table for table, count in _held(people[name]).items() if count} & closed_to_both == set()


def test_who_opens_nothing_at_all(scene: dict[str, Any]) -> None:
    everything = _held(scene["people"]["pack holder"])
    assert all(everything.values()), everything
    for user in (scene["people"]["other work"], scene["people"]["closed"], None):
        assert not any(_held(user).values())
    assert _held(scene["people"]["everything"])["OperationsPackTicket"] == 0


def test_the_services_and_the_database_agree(scene: dict[str, Any]) -> None:
    """The two are written separately, so each would show a mistake in the other."""
    filters = {
        m.ProgrammeEvent: visibility.visible_events,
        m.RetreatDay: visibility.visible_days,
        m.RetreatSession: visibility.visible_sessions,
        m.EventParticipation: visibility.visible_participations,
        m.VolunteerAssignment: visibility.visible_assignments,
        m.RetreatDayAttendance: visibility.visible_day_attendance,
        m.SchoolCohortDayCount: visibility.visible_school_counts,
        m.LogisticsItem: visibility.visible_logistics,
        m.PlanApproval: visibility.visible_approvals,
        m.ScheduleChange: visibility.visible_schedule_changes,
        m.OperationsPackTicket: visibility.own_packs,
    }
    for name, user in scene["people"].items():
        if name == "closed":
            continue
        bound = _context(user)
        caller = Caller(user, now(), bound, load_actor(user, active_grant_id=bound.active_grant_id))
        for model, visible in filters.items():
            with caller.elevated():
                by_service = set(visible(caller).values_list("pk", flat=True))
            with _signed_in(user):
                by_database = set(model._default_manager.values_list("pk", flat=True))
            assert by_service == by_database, (name, model.__name__)


@pytest.mark.parametrize("name", ["day", "session"])
def test_someone_with_one_part_of_a_retreat_reads_it_through_the_services(scene: dict[str, Any], name: str) -> None:
    """The database hides the retreat and the trip from them, so no query may depend on reading those."""
    plan, user = scene["programme"], scene["people"][name]
    bound = _context(user)
    caller = Caller(user, now(), bound, load_actor(user, active_grant_id=bound.active_grant_id))
    with _signed_in(user):
        assert [one.pk for one in visibility.visible_sessions(caller)] == [plan.sessions[0].pk]
        days = [plan.days[0].pk] if name == "day" else []
        assert [one.pk for one in visibility.visible_days(caller)] == days
        for model, visible in (
            (m.VolunteerAssignment, visibility.visible_assignments),
            (m.SchoolCohortDayCount, visibility.visible_school_counts),
            (m.RetreatDayAttendance, visibility.visible_day_attendance),
        ):
            assert set(visible(caller)) == set(model._default_manager.all()), model
        listed = queries.list_assignments(user, plan.retreat.pk, queries.AssignmentFilters(), PageAsk(), now=now())
        assert len(listed.items) == 1
        assert queries.get_session(user, plan.sessions[0].pk, now=now()).session.pk == plan.sessions[0].pk
        if name == "day":
            assert queries.get_day(user, plan.days[0].pk, now=now()).day.pk == plan.days[0].pk
            assert len(queries.list_sessions(user, plan.days[0].pk, now=now())) == 1
        for elsewhere in (plan.days[1].pk, plan.days[2].pk):
            with pytest.raises(NotFoundError):
                queries.get_day(user, elsewhere, now=now())


def _touched(statement: str) -> int:
    """Rows changed; a refusal changes none."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement)
            return int(cursor.rowcount)
    except ProgrammingError:
        return 0


def test_owning_the_tables_opens_nothing_more(scene: dict[str, Any]) -> None:
    before = {name: _held(user) for name, user in scene["people"].items()}
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        # Taken together and first, so the database's own cleanup is never waiting halfway through the change.
        cursor.execute("SELECT string_agg(format('%I', tablename), ', ') FROM pg_tables WHERE schemaname = 'public'")
        cursor.execute(f"LOCK TABLE {cursor.fetchone()[0]} IN ACCESS EXCLUSIVE MODE")
        for model in TABLES:
            cursor.execute(f"ALTER TABLE {model._meta.db_table} OWNER TO {PROBE_ROLE}")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
    assert {name: _held(user) for name, user in scene["people"].items()} == before


def test_nobody_writes_with_their_own_rights(scene: dict[str, Any]) -> None:
    trip = scene["programme"].trip
    for name in ("everything", "pack holder", "trip and parts"):
        with _signed_in(scene["people"][name]):
            for model in TABLES:
                table, key = model._meta.db_table, model._meta.pk.column
                assert _touched(f"UPDATE {table} SET {key} = {key}") == 0, (name, table)  # noqa: S608
                assert _touched(f"DELETE FROM {table}") == 0, (name, table)  # noqa: S608
            item = m.LogisticsItem(event=trip, category="MEALS", label="Tea", updated_at=now())
            _refused(lambda item=item: item.save(force_insert=True))  # type: ignore[misc]


@pytest.mark.parametrize("model", [m.PlanApproval, m.ScheduleChange], ids=lambda model: model.__name__)
def test_decisions_and_moves_stay_on_record(scene: dict[str, Any], model: type[models.Model]) -> None:
    table = model._meta.db_table
    with rls_transaction(_context(scene["people"]["everything"]).as_system()), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        for statement in (f"UPDATE {table} SET id = id", f"DELETE FROM {table}"):  # noqa: S608
            _refused(lambda statement=statement: cursor.execute(statement), "append-only")  # type: ignore[misc]
        trigger = dict(no_truncate_triggers(cursor))[table]
        cursor.execute(f'ALTER TABLE "{table}" ENABLE TRIGGER "{trigger}"')
        _refused(lambda: cursor.execute(f"TRUNCATE {table} CASCADE"), "append-only")


def _event(**fields: Any) -> m.ProgrammeEvent:
    scopes = importlib.import_module("apps.identity.models").ScopeNode
    node = scopes.objects.create(kind="EVENT", name=uuid.uuid4().hex)
    return m.ProgrammeEvent(id=node.pk, title="Sideways", created_at=now(), updated_at=now(), **fields)


def test_the_programme_keeps_its_shape(programme: Programme) -> None:
    trip, visit, retreat = programme.trip, programme.visit, programme.retreat
    other = open_trip(programme.coordinator, starts_on=None, ends_on=None, year=ARRIVAL.year + 1)
    by = programme.coordinator.pk
    with _signed_in(programme.coordinator, system=True), connection.cursor() as cursor:
        moved = m.ProgrammeEvent.objects.filter(pk=visit.pk)
        for change in ({"parent_event": other}, {"parent_event": None}, {"type": "OTHER"}):
            _refused(lambda change=change: moved.update(version=F("version") + 1, **change))  # type: ignore[misc]
        for parent in (visit, retreat):
            _refused(
                lambda parent=parent: _event(  # type: ignore[misc]
                    parent_event_id=parent.pk, type="OTHER", created_by_id=by
                ).save(force_insert=True),
                "only a current mission trip",
            )
        _refused(
            lambda: _event(parent_event_id=trip.pk, type="RETREAT", created_by_id=by).save(force_insert=True),
            state="23505",
        )
        for row in (trip, visit, programme.days[0], programme.sessions[0]):
            statement = f"DELETE FROM {row._meta.db_table} WHERE id = %s"  # noqa: S608
            _refused(lambda statement=statement, row=row: cursor.execute(statement, [row.pk]))  # type: ignore[misc]


def test_a_retreat_keeps_three_days_in_a_row(programme: Programme) -> None:
    with _signed_in(programme.coordinator, system=True), connection.cursor() as cursor:

        def move(to: Any) -> None:
            m.RetreatDay.objects.filter(pk=programme.days[2].pk).update(local_date=to)
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

        for wrong in (FIRST_RETREAT_DAY + timedelta(days=9), None, FIRST_RETREAT_DAY):
            _refused(lambda wrong=wrong: move(wrong), "follow each other")  # type: ignore[misc]

        def without_days() -> None:
            trip = open_trip_row(programme)
            _event(parent_event_id=trip.pk, type="RETREAT", created_by_id=programme.coordinator.pk).save(
                force_insert=True
            )
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

        _refused(without_days, "exactly three days")


def open_trip_row(programme: Programme) -> m.ProgrammeEvent:
    trip = _event(type="MISSION_TRIP", created_by_id=programme.coordinator.pk)
    trip.save(force_insert=True)
    return trip


def test_two_confirmed_bookings_never_overlap(programme: Programme) -> None:
    member = programme.member()
    first = programme.book(member, programme.trip, starts_at=at(ARRIVAL, 8), ends_at=at(ARRIVAL, 9))
    second = programme.propose(member, programme.visit, starts_at=at(ARRIVAL, 9, 20), ends_at=at(ARRIVAL, 10))
    with _signed_in(programme.coordinator, system=True), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        booking = m.VolunteerAssignment.objects.filter(pk=second.pk)
        _refused(
            lambda: booking.update(status="CONFIRMED"),
            migration.FREE,
            state="23P01",
        )
        assert booking.update(starts_at=at(ARRIVAL, 10), ends_at=at(ARRIVAL, 11)) == 1
        booking.update(status="CONFIRMED")
    assert fresh(first).status == fresh(second).status == "CONFIRMED"


def test_a_decision_is_about_the_plan_as_it_stands_and_names_who_made_it(programme: Programme) -> None:
    def decide(**changes: Any) -> None:
        values = {
            "event": programme.trip,
            "category": "OPERATIONS",
            "outcome": "APPROVED",
            "programme_revision": revision,
            "programme_digest": "0" * 64,
            "decided_by": programme.coordinator,
            "decided_at": now(),
        }
        m.PlanApproval.objects.create(**(values | changes))

    revision = programme.revision
    with _signed_in(programme.coordinator, system=True):
        _refused(lambda: decide(programme_revision=revision - 1), "as it stands")
        _refused(lambda: decide(decided_by=programme.focal_point), "person who made it")
        _refused(lambda: decide(outcome="WITHDRAWN"), "only an approval")
        _refused(lambda: decide(event=programme.visit, programme_revision=1), "mission trip")
        decide()


def test_an_unapproved_trip_never_runs(programme: Programme) -> None:
    programme.move(PhaseCommand.PLAN)
    with _signed_in(programme.coordinator, system=True):
        trip = m.ProgrammeEvent.objects.filter(pk=programme.trip.pk)
        _refused(lambda: trip.update(phase="CONFIRMED", version=F("version") + 1), "approved plan")
        _refused(lambda: trip.update(phase="COMPLETED", version=F("version") + 1), "cannot take that step")
        _refused(lambda: trip.update(venue="Hall"), "counts its version up")
        _refused(lambda: trip.update(programme_revision=1, version=F("version") + 1), "never goes back")


def test_a_pack_lasts_a_day_at_most_and_stays_withdrawn(programme: Programme) -> None:
    holder = cleared()
    pack = prepare_pack(holder, programme.trip.pk, "Field copy", now=now())
    with _signed_in(holder, system=True):
        found = m.OperationsPackTicket.objects.filter(pk=pack.pk)
        _refused(lambda: found.update(expires_at=now() + timedelta(days=3)))
        _refused(lambda: found.update(snapshot_json={"rows": []}), "keeps what it was made with")
        _refused(
            lambda: m.OperationsPackTicket.objects.create(
                event=programme.trip,
                requested_by=holder,
                purpose="Longer",
                programme_revision=1,
                snapshot_json={},
                created_at=now(),
                expires_at=now() + timedelta(hours=25),
            ),
            state="23514",
        )
        found.update(revoked_at=now(), snapshot_json={})
        _refused(lambda: found.update(revoked_at=None), "stays withdrawn")


def test_the_migration_repeats_the_domain() -> None:
    assert set(migration.VIEWERS) == {role.value for role in RULES[Action.EVENT_VIEW].roles}
    domain = {
        (phase.value, rules.move_phase(phase, command).value)
        for phase in EventPhase
        for command in rules.allowed_commands(phase)
    }
    assert set(migration.PHASE_MOVES) == domain


def test_every_column_that_names_a_member_holds_them() -> None:
    naming = {
        model._meta.db_table: {
            field.column
            for field in model._meta.get_fields()
            if isinstance(field, models.ForeignKey) and field.related_model is TeamMember
        }
        for model in TABLES
    }
    assert {table: set(columns) for table, columns in migration.NAMES_MEMBERS.items()} == {
        table: columns for table, columns in naming.items() if columns
    }


def test_every_table_is_closed_until_a_policy_opens_it() -> None:
    names = [model._meta.db_table for model in TABLES]
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relname FROM pg_class WHERE relname = ANY (%s) AND relrowsecurity AND relforcerowsecurity", [names]
        )
        assert {name for (name,) in cursor.fetchall()} == set(names)
        cursor.execute("SELECT relname FROM pg_class WHERE relname LIKE 'missions\\_%%' AND relkind = 'r'")
        assert {name for (name,) in cursor.fetchall()} == set(names)


def test_grants_are_looked_up_once_for_each_statement(scene: dict[str, Any]) -> None:
    """A lookup for every row would make a long list slow for everybody."""
    with _signed_in(scene["people"]["trip and parts"]), connection.cursor() as cursor:
        for model in TABLES:
            cursor.execute(f"EXPLAIN (VERBOSE, COSTS OFF) SELECT 1 FROM {model._meta.db_table}")  # noqa: S608
            plan = [line for (line,) in cursor.fetchall()]
            filters = " ".join(line for line in plan if "Filter:" in line)
            assert "InitPlan" in " ".join(plan), model
            assert "missions_visible" not in filters, filters
            assert "app_" not in filters, filters


def test_reading_who_sees_what_leaves_the_caller_with_their_own_rights(scene: dict[str, Any]) -> None:
    with _signed_in(scene["people"]["day"]), connection.cursor() as cursor:
        for name in migration.HELPERS:
            cursor.execute(f"SELECT {name}(), current_setting('app.is_system', true)")
            assert cursor.fetchone()[1] in {"", "false", "off", None}, name


@pytest.mark.usefixtures("one_transaction_for_several")
def test_the_whole_flow_works_without_rights_beyond_the_policies(db: None) -> None:
    support = importlib.import_module("tests.missions.support")
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO CURRENT_USER")
        # The people and the school are set up by other parts of the server.
        programme = support.new_programme()
        cursor.execute(f"SET LOCAL ROLE {importlib.import_module('tests.conftest').PROBE_ROLE}")
        programme.count()
        booked = programme.book(programme.member(), day_id=programme.days[0].pk, session_id=programme.sessions[0].pk)
        programme.shift(1)
        programme.confirm_trip()
        programme.move(PhaseCommand.CANCEL)
        assert fresh(booked).status == "RELEASED"
        cursor.execute("RESET ROLE")
    assert timezone.now() > programme.trip.created_at
