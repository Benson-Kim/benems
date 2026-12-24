from __future__ import annotations

import importlib
from datetime import date, time, timedelta
from types import SimpleNamespace

import pytest
from django.db import IntegrityError, connection

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.identity.services import scopes
from apps.missions.domain.errors import ResourceConflictError
from apps.missions.domain.programme import FACILITATOR_BUFFER, EventPhase, EventType, RetreatDayState
from apps.missions.models import FacilitatorAssignment, ProgrammeEvent, RetreatDay, RetreatSession
from apps.missions.selectors import events as event_reads
from apps.missions.selectors import retreats as retreat_reads
from apps.missions.services import events, retreats
from apps.platform.domain.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from tests.conftest import as_probe, register_scope
from tests.programme import (
    Acting,
    as_person,
    make_day,
    make_event,
    make_session,
    match,
    member,
    new_user,
    refused,
    scoped_user,
    soon,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin() -> AppUser:
    return new_user(Role.SYSTEM_ADMIN)


def _active() -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return FacilitatorAssignment.objects.filter(status="ACTIVE").count()


def test_events_days_and_sessions_are_registered_as_scopes_with_the_same_id(admin: AppUser, acting: Acting) -> None:
    leader = new_user(Role.LEADERSHIP_COORDINATOR)
    with acting(leader):
        event = events.create_event(leader, events.EventDraft(EventType.RETREAT, "Youth retreat", edition="2027"))
        day = retreats.create_day(leader, event.pk, day_number=2, local_date=date(2027, 4, 3))
        session = retreats.create_session(leader, day.pk, retreats.SessionDraft(title="Opening"))
        events.update_event(leader, event.pk, {"title": "Student retreat"}, match(1))
        retreats.update_session(leader, session.pk, {"title": "Welcome"}, match(1))
    with rls_transaction(SYSTEM_CONTEXT):
        named = {
            node.pk: (node.kind, node.name, node.parent_id)
            for node in ScopeNode.objects.filter(pk__in=[event.pk, day.pk, session.pk])
        }
    assert named == {
        event.pk: ("EVENT", "Student retreat (2027)", None),
        day.pk: ("RETREAT_DAY", "Day 2", event.pk),
        session.pk: ("RETREAT_SESSION", "Day 2: Welcome", event.pk),
    }


def test_a_scope_and_its_event_are_created_together_or_not_at_all(
    admin: AppUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("interrupted")

    monkeypatch.setattr(ProgrammeEvent.objects, "create", fail)
    with pytest.raises(RuntimeError), as_person(admin):
        events.create_event(admin, events.EventDraft(EventType.RETREAT, "Lost retreat"))
    assert not ScopeNode.objects.filter(name="Lost retreat").exists()


def test_a_second_event_of_the_same_name_needs_another_edition(admin: AppUser, acting: Acting) -> None:
    with acting(admin):
        events.create_event(admin, events.EventDraft(EventType.HARAMBEE, "Harambee", edition="2026"))
        with pytest.raises(ConflictError):
            events.create_event(admin, events.EventDraft(EventType.HARAMBEE, "harambee", edition="2026"))
        events.create_event(admin, events.EventDraft(EventType.HARAMBEE, "Harambee", edition="2027"))


@pytest.mark.security_authz
def test_an_event_role_sees_and_edits_only_its_event(admin: AppUser, acting: Acting) -> None:
    mine, other = make_event(admin), make_event(admin)
    coordinator = scoped_user(Role.EVENT_COORDINATOR, mine.pk)
    with acting(coordinator):
        assert [e.pk for e in event_reads.list_events(coordinator, cursor=None, limit=50).items] == [mine.pk]
        events.update_event(coordinator, mine.pk, {"venue": "Hall"}, match(1))
        with pytest.raises(NotFoundError):
            event_reads.get_event(coordinator, other.pk)
        with pytest.raises(NotFoundError):
            events.update_event(coordinator, other.pk, {"venue": "Hall"}, match(1))
        with pytest.raises(NotFoundError):
            retreats.create_day(coordinator, other.pk, day_number=1)
        with pytest.raises(PermissionDeniedError):
            events.create_event(coordinator, events.EventDraft(EventType.OTHER, "New"))
        with pytest.raises(PermissionDeniedError):
            retreats.create_day(coordinator, mine.pk, day_number=1)


@pytest.mark.security_authz
def test_a_session_role_sees_its_session_with_the_day_and_event_around_it(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    first, second = make_day(admin, event), make_day(admin, event, 2)
    mine, other = make_session(admin, first, soon()), make_session(admin, first, soon(30))
    lead = scoped_user(Role.RETREAT_COORDINATOR, mine.pk, ScopeType.RETREAT_SESSION)
    facilitator = member()
    with acting(lead):
        assert event_reads.get_event(lead, event.pk).pk == event.pk
        assert [day.pk for day in retreat_reads.list_days(lead, event.pk)] == [first.pk]
        assert [s.pk for s in retreat_reads.list_sessions(lead, first.pk)] == [mine.pk]
        for hidden in (
            lambda: retreat_reads.get_day(lead, second.pk),
            lambda: retreat_reads.get_session(lead, other.pk),
        ):
            with pytest.raises(NotFoundError):
                hidden()
        with pytest.raises(PermissionDeniedError):
            events.update_event(lead, event.pk, {"venue": "Hall"}, match(1))
        with pytest.raises(PermissionDeniedError):
            retreats.update_day(lead, first.pk, {"venue": "Hall"}, match(1))
        assignment = retreats.assign_facilitator(lead, mine.pk, facilitator.pk)
        assert [a.pk for a in retreat_reads.list_facilitators(lead, mine.pk)] == [assignment.pk]
        assert retreats.release_facilitator(lead, assignment.pk, match(1)).status == "RELEASED"


@pytest.mark.security_authz
def test_an_event_grant_that_includes_children_reaches_its_retreats(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    lead = scoped_user(Role.RETREAT_COORDINATOR, event.pk, include_descendants=True)
    with acting(lead):
        day = retreats.create_day(lead, event.pk, day_number=1)
        session = retreats.create_session(lead, day.pk, retreats.SessionDraft(title="Opening"))
        assert [s.pk for s in retreat_reads.list_sessions(lead, day.pk)] == [session.pk]


def test_the_free_time_between_sessions_equals_the_buffer_exactly(admin: AppUser, acting: Acting) -> None:
    first_day, second_day = make_day(admin, make_event(admin)), make_day(admin, make_event(admin))
    start = soon()
    end = start + timedelta(hours=1)
    facilitator = member()
    before = start - FACILITATOR_BUFFER - timedelta(hours=1)
    booked = make_session(admin, first_day, start)
    too_early = make_session(admin, second_day, before + timedelta(microseconds=1))
    too_late = make_session(admin, second_day, end + FACILITATOR_BUFFER - timedelta(microseconds=1))
    just_before = make_session(admin, second_day, before)
    just_after = make_session(admin, second_day, end + FACILITATOR_BUFFER)
    with acting(admin):
        retreats.assign_facilitator(admin, booked.pk, facilitator.pk)
        for clash in (too_early, too_late):
            with pytest.raises(ResourceConflictError):
                retreats.assign_facilitator(admin, clash.pk, facilitator.pk)
        for free in (just_before, just_after):
            retreats.assign_facilitator(admin, free.pk, facilitator.pk)
        with pytest.raises(ConflictError) as again:
            retreats.assign_facilitator(admin, booked.pk, facilitator.pk)
        assert not isinstance(again.value, ResourceConflictError)
    assert _active() == 3


@pytest.mark.security_authz
def test_a_clash_with_another_event_says_nothing_about_it(admin: AppUser, acting: Acting) -> None:
    mine, other = make_event(admin), make_event(admin, title="Confidential retreat")
    session = make_session(admin, make_day(admin, mine), soon())
    hidden = make_session(admin, make_day(admin, other), soon())
    facilitator = member()
    with as_person(admin):
        retreats.assign_facilitator(admin, hidden.pk, facilitator.pk)
    lead = scoped_user(Role.RETREAT_COORDINATOR, mine.pk, include_descendants=True)
    with acting(lead), pytest.raises(ResourceConflictError) as clash:
        retreats.assign_facilitator(lead, session.pk, facilitator.pk)
    assert (clash.value.code, clash.value.status_code) == ("RESOURCE_CONFLICT", 409)
    assert clash.value.details == {}
    assert clash.value.message == ResourceConflictError.default_message


def test_moving_a_session_moves_the_time_its_facilitators_are_blocked(admin: AppUser, acting: Acting) -> None:
    day = make_day(admin, make_event(admin))
    first, second = make_session(admin, day, soon(24)), make_session(admin, day, soon(48))
    facilitator = member()
    hour = timedelta(hours=1)
    with acting(admin):
        for session in (first, second):
            retreats.assign_facilitator(admin, session.pk, facilitator.pk)
        with pytest.raises(ResourceConflictError):
            retreats.update_session(admin, second.pk, {"starts_at": soon(24), "ends_at": soon(24) + hour}, match(1))
        with pytest.raises(ConflictError, match="Release"):
            retreats.update_session(admin, second.pk, {"starts_at": None, "ends_at": None}, match(1))
        retreats.update_session(admin, first.pk, {"starts_at": soon(72), "ends_at": soon(72) + hour}, match(1))
        retreats.update_session(admin, second.pk, {"starts_at": soon(24), "ends_at": soon(24) + hour}, match(1))
    assert _active() == 2


def test_cancelling_or_archiving_frees_the_facilitators(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    days = [make_day(admin, event, number) for number in (1, 2)]
    sessions = [make_session(admin, day, soon(24 * index)) for index, day in enumerate(days, 1)]
    elsewhere = make_session(admin, make_day(admin, make_event(admin)), soon(48))
    facilitator = member()
    with acting(admin):
        for session in sessions:
            retreats.assign_facilitator(admin, session.pk, facilitator.pk)
        retreats.update_day(admin, days[0].pk, {"state": RetreatDayState.CANCELLED}, match(1))
        assert _active() == 1
        with pytest.raises(ConflictError):
            retreats.assign_facilitator(admin, sessions[0].pk, facilitator.pk)
        events.update_event(admin, event.pk, {"phase": EventPhase.CANCELLED}, match(1))
        assert _active() == 0
        with pytest.raises(ConflictError):
            retreats.assign_facilitator(admin, sessions[1].pk, facilitator.pk)
        retreats.assign_facilitator(admin, elsewhere.pk, facilitator.pk)
        events.archive_event(admin, elsewhere.event_id, "Not going ahead", match(1))
        assert _active() == 0
        with pytest.raises(ConflictError):
            events.update_event(admin, elsewhere.event_id, {"venue": "Hall"}, match(2))
        assert events.restore_event(admin, elsewhere.event_id, match(2)).archived_at is None


def test_a_finished_event_keeps_its_phase(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    with acting(admin):
        events.update_event(admin, event.pk, {"phase": EventPhase.COMPLETED}, match(1))
        with pytest.raises(ConflictError):
            events.update_event(admin, event.pk, {"phase": EventPhase.PLANNED}, match(2))
        with pytest.raises(ConflictError):
            retreats.create_day(admin, event.pk, day_number=1)


def test_a_mission_trip_is_its_event_and_counts_date_changes(admin: AppUser, acting: Acting) -> None:
    with acting(admin):
        with pytest.raises(ValidationError):
            events.create_event(admin, events.EventDraft(EventType.MISSION_TRIP, "Trip"))
        mission = events.create_mission(
            admin, events.EventDraft(EventType.MISSION_TRIP, "Trip"), events.TripDraft(occurrence_code="KH-2027")
        )
        with pytest.raises(ConflictError):
            events.create_mission(
                admin, events.EventDraft(EventType.MISSION_TRIP, "Trip two"), events.TripDraft("KH-2027")
            )
        assert event_reads.get_event(admin, mission.pk).type == "MISSION_TRIP"
        dated = events.update_mission(admin, mission.pk, {"planned_arrival": date(2027, 6, 1)}, match(1))
        assert dated.programme_revision == 2
        assert events.update_mission(admin, mission.pk, {"cycle_label": "Winter"}, match(2)).programme_revision == 2
        with pytest.raises(ValidationError):
            events.update_mission(admin, mission.pk, {"planned_departure": date(2027, 5, 1)}, match(3))


def test_a_stale_version_is_refused(admin: AppUser, acting: Acting) -> None:
    event = make_event(admin)
    with acting(admin):
        events.update_event(admin, event.pk, {"venue": "Hall"}, match(1))
        with pytest.raises(PreconditionFailedError):
            events.archive_event(admin, event.pk, "Late", match(1))


def test_access_given_by_label_covers_the_event_once_it_exists(admin: AppUser, acting: Acting) -> None:
    helper = new_user()
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.create(
            user=helper, role=Role.EVENT_COORDINATOR.value, scope_type="EVENT", scope_ref="Youth camp"
        )
    event = make_event(admin, title="Youth camp")
    with acting(helper):
        assert event_reads.get_event(helper, event.pk).pk == event.pk


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_buffer_is_the_same_in_the_database() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT missions_facilitator_buffer()")
        assert cursor.fetchone() == (FACILITATOR_BUFFER,)


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_itself_refuses_an_overlap_and_a_foreign_scope(admin: AppUser) -> None:
    event, other = make_event(admin), make_event(admin)
    day, foreign_day = make_day(admin, event), make_day(admin, other)
    session = make_session(admin, day, soon())
    overlap = make_session(admin, foreign_day, soon())
    facilitator, someone_free = member(), member()

    def assign(target: RetreatSession) -> FacilitatorAssignment:
        return FacilitatorAssignment.objects.create(
            session=target, event_id=target.event_id, facilitator=facilitator, assigned_by=admin
        )

    with as_person(admin):
        assign(session)
        refused("23P01", lambda: assign(overlap))
        refused(
            "23503",
            lambda: FacilitatorAssignment.objects.create(
                session=overlap, event=event, facilitator=someone_free, assigned_by=admin
            ),
        )
        refused("42501", lambda: RetreatDay.objects.filter(pk=day.pk).update(event=other))
        school = register_scope(ScopeType.SCHOOL, "Hilltop School")
        refused(
            "23503",
            lambda: ProgrammeEvent.objects.create(id=school.pk, type="OTHER", title="Not an event", created_by=admin),
        )
        stray = scopes.register_record_scope(
            ScopeType.RETREAT_DAY, "Day 3", parent_id=other.pk, created_by=admin, now=soon()
        )
        refused("23514", lambda: RetreatDay.objects.create(id=stray.pk, event=event, day_number=3))
        FacilitatorAssignment.objects.filter(session=session).update(status="RELEASED")
        assign(overlap)


@pytest.mark.security_authz
def test_only_whoever_creates_events_and_sessions_renames_them(admin: AppUser, acting: Acting) -> None:
    mine, other = make_event(admin), make_event(admin, title="Confidential retreat")
    day = make_day(admin, mine)
    session, hidden = make_session(admin, day, soon()), make_session(admin, day, soon(30))
    coordinator = scoped_user(Role.EVENT_COORDINATOR, mine.pk)
    lead = scoped_user(Role.RETREAT_COORDINATOR, session.pk, ScopeType.RETREAT_SESSION)
    # The same answer whether or not the name is taken.
    for title in (other.title, "A free name"):
        with acting(coordinator), pytest.raises(PermissionDeniedError):
            events.update_event(coordinator, mine.pk, {"title": title}, match(1))
    for title in (hidden.title, "A free name"):
        with acting(lead), pytest.raises(PermissionDeniedError):
            retreats.update_session(lead, session.pk, {"title": title}, match(1))
    with acting(lead):
        same = {"title": session.title, "objective": "Welcome everyone"}
        assert retreats.update_session(lead, session.pk, same, match(1)).objective == "Welcome everyone"


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
@pytest.mark.parametrize(("spare", "free"), [(timedelta(0), True), (timedelta(microseconds=-1), False)])
def test_the_database_draws_the_buffer_at_the_same_moment(admin: AppUser, spare: timedelta, free: bool) -> None:
    first = make_session(admin, make_day(admin, make_event(admin)), soon())
    assert first.ends_at is not None
    second = make_session(admin, make_day(admin, make_event(admin)), first.ends_at + FACILITATOR_BUFFER + spare)
    facilitator = member()

    def assign(session: RetreatSession) -> FacilitatorAssignment:
        return FacilitatorAssignment.objects.create(
            session=session, event_id=session.event_id, facilitator=facilitator, assigned_by=admin
        )

    with as_person(admin):
        assign(first)
        if free:
            assert assign(second).pk
        else:
            refused("23P01", assign, second)


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_blocked_period_is_rebuilt_when_its_migration_runs_over_records(admin: AppUser) -> None:
    session = make_session(admin, make_day(admin, make_event(admin)), soon())
    with as_person(admin):
        retreats.assign_facilitator(admin, session.pk, member().pk)
    connection.check_constraints()
    rules = importlib.import_module("apps.missions.migrations.0002_mission_rules")
    query = "SELECT id, blocked FROM missions_facilitatorassignment"
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute(query)
        before = cursor.fetchall()
        # The record is from this same transaction, so its reference checks would hold up the table changes.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        for statement in [*rules.REVERSE_SQL, *rules.FORWARD_SQL]:
            cursor.execute(statement)
        cursor.execute(query)
        assert cursor.fetchall() == before
    assert len(before) == 1


@pytest.mark.parametrize("phase", [EventPhase.COMPLETED, EventPhase.CANCELLED])
def test_the_schedule_of_a_closed_event_is_final(admin: AppUser, acting: Acting, phase: EventPhase) -> None:
    event = make_event(admin)
    day = make_day(admin, event)
    session = make_session(admin, day, soon())
    with as_person(admin):
        events.update_event(admin, event.pk, {"phase": phase}, match(1))
    later = {"starts_at": soon(48), "ends_at": soon(49)}
    with acting(admin):
        for attempt in (
            lambda: retreats.update_day(admin, day.pk, {"venue": "Hall"}, match(1)),
            lambda: retreats.update_day(admin, day.pk, {"state": RetreatDayState.CANCELLED}, match(1)),
            lambda: retreats.update_session(admin, session.pk, later, match(1)),
            lambda: retreats.update_session(admin, session.pk, {"objective": "Rewritten"}, match(1)),
        ):
            with pytest.raises(ConflictError, match=phase.value.lower()):
                attempt()


@pytest.mark.parametrize("state", [RetreatDayState.COMPLETED, RetreatDayState.CANCELLED])
def test_the_schedule_of_a_closed_day_is_final(admin: AppUser, acting: Acting, state: RetreatDayState) -> None:
    day = make_day(admin, make_event(admin))
    session = make_session(admin, day, soon())
    with acting(admin):
        retreats.update_day(admin, day.pk, {"state": state, "venue": "Main hall"}, match(1))
        for attempt in (
            lambda: retreats.update_session(admin, session.pk, {"objective": "Rewritten"}, match(1)),
            lambda: retreats.update_day(admin, day.pk, {"local_date": date(2027, 4, 3)}, match(2)),
        ):
            with pytest.raises(ConflictError, match=state.value.lower()):
                attempt()
        if state == RetreatDayState.CANCELLED:
            reopened = {"state": RetreatDayState.PLANNED, "local_date": date(2027, 4, 3)}
            assert retreats.update_day(admin, day.pk, reopened, match(2)).state == "PLANNED"


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_blocks_nobody_for_a_closed_event_or_day(admin: AppUser, probe_role: str) -> None:
    facilitator = member()
    context = actor_context_for_user(admin)
    for close in ("completed event", "cancelled event", "completed day", "cancelled day"):
        event = make_event(admin)
        day = make_day(admin, event)
        session = make_session(admin, day, soon())
        value, _, what = close.partition(" ")
        with as_person(admin):
            if what == "event":
                ProgrammeEvent.objects.filter(pk=event.pk).update(phase=value.upper())
            else:
                RetreatDay.objects.filter(pk=day.pk).update(state=value.upper())
        with as_probe(context):
            refused(
                "23514",
                FacilitatorAssignment.objects.create,
                session=session,
                event=event,
                facilitator=facilitator,
                assigned_by=admin,
            )


def _refusal(constraint: str) -> IntegrityError:
    class Cause(Exception):
        diag = SimpleNamespace(constraint_name=constraint)

    error = IntegrityError("refused")
    error.__cause__ = Cause()
    return error


@pytest.mark.parametrize(
    ("constraint", "answer"),
    [
        ("missions_facilitator_free", ResourceConflictError),
        ("missions_assignment_once_per_session", ConflictError),
        ("missions_assignment_session_same_event", IntegrityError),
        ("", IntegrityError),
    ],
)
def test_only_a_clash_is_reported_as_one(
    admin: AppUser, monkeypatch: pytest.MonkeyPatch, constraint: str, answer: type[Exception]
) -> None:
    session = make_session(admin, make_day(admin, make_event(admin)), soon())
    person = member()

    def fail(*args: object, **kwargs: object) -> None:
        raise _refusal(constraint)

    monkeypatch.setattr(FacilitatorAssignment.objects, "create", fail)
    with pytest.raises(answer) as raised, as_person(admin):
        retreats.assign_facilitator(admin, session.pk, person.pk)
    assert type(raised.value) is answer


def test_the_database_names_both_facilitator_constraints(admin: AppUser, production_database: None) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT conname FROM pg_constraint UNION SELECT indexname FROM pg_indexes")
        names = {name for (name,) in cursor.fetchall()}
    assert {retreats.OVERLAP_CONSTRAINT, retreats.DUPLICATE_CONSTRAINT} <= names


def test_a_local_time_comes_with_its_zone(admin: AppUser, acting: Acting) -> None:
    timed = events.EventDraft(EventType.RETREAT, "Timed", local_time=time(9, 0), timezone="Africa/Nairobi")
    with acting(admin):
        event = events.create_event(admin, timed)
        with pytest.raises(ValidationError, match="time zone"):
            events.create_event(admin, events.EventDraft(EventType.RETREAT, "Unzoned", local_time=time(9, 0)))
        with pytest.raises(ValidationError, match="time zone"):
            events.update_event(admin, event.pk, {"timezone": ""}, match(1))
        untimed = events.update_event(admin, event.pk, {"timezone": "", "local_time": None}, match(1))
        assert (untimed.local_time, untimed.timezone) == (None, "")
        with pytest.raises(ValidationError, match="time zone"):
            events.update_event(admin, event.pk, {"local_time": time(9, 0)}, match(2))


def test_the_database_wants_a_zone_with_a_local_time(admin: AppUser, production_database: None) -> None:
    event = make_event(admin)
    with as_person(admin):
        refused("23514", ProgrammeEvent.objects.filter(pk=event.pk).update, local_time=time(9, 0))
