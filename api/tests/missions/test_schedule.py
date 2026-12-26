"""Booking volunteers and moving the programme."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

import pytest

from apps.identity.domain.roles import Role, ScopeType
from apps.missions import models as m
from apps.missions.domain.enums import LogisticsCategory, PhaseCommand, RetreatDayState, VolunteerRole
from apps.missions.domain.errors import ResourceConflictError
from apps.missions.services import events, logistics, retreats
from apps.missions.services.reminders import is_still_due, queue_due_reminders
from apps.missions.services.volunteers import NewAssignment, propose_volunteer
from apps.platform.domain.errors import PermissionDeniedError
from apps.platform.models import OutboxMessage
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.missions.support import (
    ARRIVAL,
    DEPARTURE,
    FIRST_RETREAT_DAY,
    REASON,
    Programme,
    api,
    at,
    error_of,
    fresh,
    holding,
    now,
    open_trip,
    seen,
    send,
)
from tests.people import signed_in

pytestmark = pytest.mark.django_db


def test_a_volunteer_is_never_in_two_places(programme: Programme) -> None:
    member = programme.member()
    first = programme.book(member, day_id=programme.days[0].pk, session_id=programme.sessions[0].pk)
    assert first.starts_at == at(FIRST_RETREAT_DAY, 9)
    # Half an hour is kept free on both sides, so ten minutes after the first session is still too soon.
    near = programme.session(programme.days[0], "Second", time(10, 10), time(11))
    with pytest.raises(ResourceConflictError):
        programme.book(member, day_id=programme.days[0].pk, session_id=near.pk)
    far = programme.session(programme.days[0], "Third", time(11), time(12))
    assert programme.book(member, day_id=programme.days[0].pk, session_id=far.pk).status == "CONFIRMED"


def test_being_on_the_trip_does_not_stop_someone_from_working_on_it(programme: Programme) -> None:
    member = programme.member()
    on_trip = programme.book(
        member, programme.trip, exclusive=False, starts_at=at(ARRIVAL, 0), ends_at=at(DEPARTURE, 23)
    )
    session = programme.book(member, day_id=programme.days[0].pk, session_id=programme.sessions[0].pk)
    assert {on_trip.status, session.status} == {"CONFIRMED"}


def test_a_refused_volunteer_says_nothing_about_the_other_event(programme: Programme) -> None:
    other = open_trip(programme.coordinator, starts_on=None, ends_on=None, year=ARRIVAL.year + 1)
    member = programme.member()
    programme.book(member, other, starts_at=at(FIRST_RETREAT_DAY, 8), ends_at=at(FIRST_RETREAT_DAY, 12))
    client = signed_in(holding(Role.RETREAT_COORDINATOR, ScopeType.RETREAT_DAY, programme.days[0].pk))
    body = {
        "member_id": str(member.pk),
        "day_id": str(programme.days[0].pk),
        "session_id": str(programme.sessions[0].pk),
    }
    proposed = send(client, "post", f"events/{programme.retreat.pk}/volunteer-assignments", body)
    assert proposed.status_code == 201, proposed.json()
    refused = send(client, "post", f"volunteer-assignments/{proposed.json()['id']}/confirm", version=1)
    assert refused.status_code == 409
    error = error_of(refused)
    assert error["code"] == "resource_conflict"
    assert not error.get("details")
    text = refused.content.decode()
    assert other.title not in text
    assert str(other.pk) not in text


def test_a_released_volunteer_is_free_again(programme: Programme) -> None:
    client, member = signed_in(programme.coordinator), programme.member()
    where = {"starts_at": at(ARRIVAL, 8), "ends_at": at(ARRIVAL, 12)}
    booked = programme.book(member, programme.trip, **where)
    released = send(client, "post", f"volunteer-assignments/{booked.pk}/release", version=booked.version)
    assert released.status_code == 200, released.json()
    assert programme.book(member, programme.visit, **where).status == "CONFIRMED"
    again = send(client, "post", f"volunteer-assignments/{booked.pk}/confirm", version=released.json()["version"])
    assert again.status_code == 409


def test_calling_an_event_off_frees_its_volunteers(programme: Programme) -> None:
    booked = programme.book(programme.member(), day_id=programme.days[0].pk, session_id=programme.sessions[0].pk)
    programme.move(PhaseCommand.CANCEL)
    assert fresh(booked).status == "RELEASED"


def _finish(programme: Programme, event: m.ProgrammeEvent) -> None:
    for command in (PhaseCommand.PLAN, PhaseCommand.CONFIRM, PhaseCommand.START, PhaseCommand.COMPLETE):
        programme.move(command, event)


def test_whoever_served_at_a_finished_part_stays_on_record(programme: Programme) -> None:
    served = programme.book(programme.member(), programme.visit, starts_at=at(ARRIVAL, 8), ends_at=at(ARRIVAL, 12))
    unneeded = programme.book(programme.member(), programme.trip, starts_at=at(ARRIVAL, 8), ends_at=at(ARRIVAL, 12))
    _finish(programme, programme.visit)
    programme.move(PhaseCommand.CANCEL)
    assert fresh(served).status == "CONFIRMED"
    assert fresh(unneeded).status == "RELEASED"
    events.archive_event(programme.coordinator, programme.trip.pk, REASON, seen(programme.trip), now=now())
    assert fresh(served).status == "CONFIRMED"


def test_a_finished_day_keeps_its_volunteers(programme: Programme) -> None:
    client, day = signed_in(programme.coordinator), programme.days[0]
    served = programme.book(programme.member(), day_id=day.pk, session_id=programme.sessions[0].pk)
    for state in (RetreatDayState.IN_PROGRESS, RetreatDayState.COMPLETED):
        retreats.update_day(programme.coordinator, day.pk, seen(day), state=state, now=now())
    refused = send(client, "post", f"volunteer-assignments/{served.pk}/release", version=served.version)
    assert refused.status_code == 409
    programme.move(PhaseCommand.CANCEL, programme.retreat)
    assert fresh(served).status == "CONFIRMED"


def test_ending_a_trip_needs_access_to_its_parts(programme: Programme) -> None:
    booked = programme.propose(programme.member(), programme.visit, starts_at=at(ARRIVAL, 8), ends_at=at(ARRIVAL, 12))
    limited = holding(Role.MISSION_COORDINATOR, ScopeType.EVENT, programme.trip.pk)
    with pytest.raises(PermissionDeniedError):
        events.archive_event(limited, programme.trip.pk, REASON, seen(programme.trip), now=now())
    assert fresh(booked).status == "PROPOSED"
    events.archive_event(programme.coordinator, programme.trip.pk, REASON, seen(programme.trip), now=now())
    assert fresh(booked).status == "RELEASED"


def test_the_whole_programme_moves_together(programme: Programme) -> None:
    booked = programme.book(programme.member(), day_id=programme.days[1].pk, session_id=programme.sessions[1].pk)
    visiting = programme.book(programme.member(), programme.visit, starts_at=at(ARRIVAL, 8), ends_at=at(ARRIVAL, 12))
    before = programme.revision
    programme.shift(7)
    week = timedelta(days=7)
    trip, visit, retreat = (fresh(one) for one in (programme.trip, programme.visit, programme.retreat))
    assert (trip.starts_on, trip.ends_on) == (ARRIVAL + week, DEPARTURE + week)
    assert visit.starts_on == ARRIVAL + timedelta(days=2) + week
    assert (retreat.starts_on, retreat.ends_on) == (FIRST_RETREAT_DAY + week, FIRST_RETREAT_DAY + timedelta(9))
    assert [fresh(day).local_date for day in programme.days] == [FIRST_RETREAT_DAY + timedelta(7 + n) for n in range(3)]
    assert fresh(booked).starts_at == booked.starts_at + week
    assert fresh(visiting).ends_at == visiting.ends_at + week
    assert trip.programme_revision == before + 1
    with rls_transaction(SYSTEM_CONTEXT):
        lines = m.ScheduleChange.objects.filter(event=trip, programme_revision=trip.programme_revision)
        assert {(one.subject_kind, one.field) for one in lines} == {
            ("EVENT", "STARTS_ON"),
            ("EVENT", "ENDS_ON"),
            ("RETREAT_DAY", "LOCAL_DATE"),
        }


def test_reminders_follow_the_plan(programme: Programme) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        first = m.ProgrammeReminderIntent.objects.filter(event=programme.trip, status="PENDING")
        assert {one.kind for one in first} == {"ARRIVAL", "SCHOOL_VISIT", "RETREAT"}
        assert {one.programme_revision for one in first} == {programme.revision}
    # The trip and the visit are reminded of by then; the retreat is due three days later.
    assert queue_due_reminders(now=at(ARRIVAL, 9)) == 2
    assert queue_due_reminders(now=at(ARRIVAL, 9)) == 0
    with rls_transaction(SYSTEM_CONTEXT):
        queued = list(m.ProgrammeReminderIntent.objects.filter(event=programme.trip, status="QUEUED"))
        assert OutboxMessage.objects.filter(event_type="mission.reminder.due").count() == len(queued)
    assert queued
    assert all(is_still_due(one.pk) for one in queued)
    programme.shift(1)
    assert not any(is_still_due(one.pk) for one in queued)
    with rls_transaction(SYSTEM_CONTEXT):
        current = m.ProgrammeReminderIntent.objects.filter(event=programme.trip, status="PENDING")
        assert {one.programme_revision for one in current} == {programme.revision}


def test_a_reminder_that_is_due_survives_a_change_that_keeps_its_date(programme: Programme) -> None:
    def reminders(status: str) -> dict[str, m.ProgrammeReminderIntent]:
        with rls_transaction(SYSTEM_CONTEXT):
            found = m.ProgrammeReminderIntent.objects.filter(event=programme.trip, status=status)
            return {one.kind: one for one in found}

    def change_the_plan(when: datetime) -> None:
        logistics.add_item(
            programme.coordinator, programme.trip.pk, logistics.NewItem(LogisticsCategory.MEALS, "Lunch"), now=when
        )

    due = reminders("PENDING")["ARRIVAL"].due_at
    change_the_plan(due + timedelta(minutes=5))
    kept = reminders("PENDING")["ARRIVAL"]
    assert (kept.due_at, kept.programme_revision) == (due, programme.revision)
    assert queue_due_reminders(now=due + timedelta(minutes=15)) == 1
    # Handed over once, it is neither taken back nor handed over again.
    change_the_plan(due + timedelta(minutes=20))
    assert is_still_due(kept.pk)
    assert "ARRIVAL" not in reminders("PENDING")
    programme.shift(1)
    assert not is_still_due(kept.pk)


def _snapshot(programme: Programme) -> dict[str, Any]:
    with rls_transaction(SYSTEM_CONTEXT):
        return {
            "events": list(m.ProgrammeEvent.objects.order_by("pk").values("pk", "version", "starts_on", "ends_on")),
            "revision": programme.revision,
            "days": list(m.RetreatDay.objects.order_by("pk").values("pk", "version", "local_date")),
            "sessions": list(m.RetreatSession.objects.order_by("pk").values("pk", "version", "start_time")),
            "bookings": list(m.VolunteerAssignment.objects.order_by("pk").values("pk", "version", "starts_at")),
            "lines": m.ScheduleChange.objects.count(),
            "reminders": list(m.ProgrammeReminderIntent.objects.order_by("pk").values("pk", "status")),
        }


def test_a_move_that_cannot_be_made_whole_is_not_made_at_all(programme: Programme) -> None:
    client = signed_in(programme.coordinator)
    other = open_trip(programme.coordinator, starts_on=None, ends_on=None, year=ARRIVAL.year + 1)
    member = programme.member()
    programme.book(member, day_id=programme.days[0].pk, session_id=programme.sessions[0].pk)
    later = FIRST_RETREAT_DAY + timedelta(days=5)
    programme.book(member, other, starts_at=at(later, 9), ends_at=at(later, 10))
    before = _snapshot(programme)
    days, visit = [fresh(day) for day in programme.days], fresh(programme.visit)

    def day_move(index: int, to: date, version: int | None = None) -> dict[str, Any]:
        return {
            "kind": "RETREAT_DAY",
            "id": str(days[index].pk),
            "version": version or days[index].version,
            "local_date": str(to),
        }

    def visit_move(**fields: Any) -> dict[str, Any]:
        return {"kind": "EVENT", "id": str(visit.pk), "version": visit.version, **fields}

    good = visit_move(starts_on=str(ARRIVAL), ends_on=str(ARRIVAL))
    next_day = FIRST_RETREAT_DAY + timedelta(days=1)
    refusals: list[tuple[str, dict[str, Any], set[int]]] = [
        ("a volunteer who is not free", {"shift_days": 5}, {409}),
        ("another year", {"shift_days": 365}, {400, 422}),
        ("no days at all", {"shift_days": 0}, {400, 422}),
        ("too many days", {"shift_days": 366}, {400, 422}),
        ("both ways at once", {"shift_days": 1, "changes": [good]}, {400, 422}),
        ("a stale part", {"changes": [good, day_move(0, FIRST_RETREAT_DAY, version=99)]}, {412}),
        ("a gap in the retreat", {"changes": [good, day_move(2, FIRST_RETREAT_DAY + timedelta(8))]}, {400, 422}),
        ("a day without a date", {"changes": [good, {**day_move(2, next_day), "local_date": None}]}, {400, 422}),
        ("a visit after the trip", {"changes": [visit_move(ends_on=str(DEPARTURE + timedelta(1)))]}, {400, 422}),
        ("another trip", {"changes": [good, {**good, "id": str(other.pk), "version": other.version}]}, {404}),
        ("the same part twice", {"changes": [good, good]}, {400, 422}),
        ("nothing to move", {"changes": [visit_move()]}, {400, 422}),
        (
            "the retreat itself",
            {"changes": [{**good, "id": str(programme.retreat.pk), "version": fresh(programme.retreat).version}]},
            {400, 422},
        ),
    ]
    version = fresh(programme.trip).version
    for why, body, statuses in refusals:
        refused = send(client, "post", f"mission-trips/{programme.trip.pk}/reschedule", body, version=version)
        assert refused.status_code in statuses, (why, refused.json())
        assert _snapshot(programme) == before, why
    stale = send(client, "post", f"mission-trips/{programme.trip.pk}/reschedule", {"shift_days": 1}, version=1)
    assert stale.status_code == 412


def test_named_parts_move_together(programme: Programme) -> None:
    client = signed_in(programme.coordinator)
    member = programme.member()
    # The two bookings swap places, so each is in the way of the other until both have moved.
    morning = programme.book(member, day_id=programme.days[0].pk, session_id=programme.sessions[0].pk)
    noon = programme.session(programme.days[0], "Noon", time(12), time(13))
    midday = programme.book(member, day_id=programme.days[0].pk, session_id=noon.pk)
    first = programme.sessions[0]
    body = {
        "changes": [
            {
                "kind": "RETREAT_SESSION",
                "id": str(first.pk),
                "version": fresh(first).version,
                "start_time": "12:00",
                "end_time": "13:00",
            },
            {
                "kind": "RETREAT_SESSION",
                "id": str(noon.pk),
                "version": noon.version,
                "start_time": "09:00",
                "end_time": "10:00",
            },
        ]
    }
    moved = send(
        client,
        "post",
        f"mission-trips/{programme.trip.pk}/reschedule",
        body,
        version=fresh(programme.trip).version,
    )
    assert moved.status_code == 200, moved.json()
    assert fresh(morning).starts_at == at(FIRST_RETREAT_DAY, 12)
    assert fresh(midday).starts_at == at(FIRST_RETREAT_DAY, 9)
    changes = client.get(api(f"mission-trips/{programme.trip.pk}/schedule-changes")).json()["items"]
    assert {one["field"] for one in changes[:4]} == {"START_TIME", "END_TIME"}


def test_a_programme_under_way_stays_where_it_is(programme: Programme) -> None:
    programme.confirm_trip()
    programme.move(PhaseCommand.START)
    client = signed_in(programme.coordinator)
    refused = send(
        client,
        "post",
        f"mission-trips/{programme.trip.pk}/reschedule",
        {"shift_days": 1},
        version=fresh(programme.trip).version,
    )
    assert error_of(refused)["code"] == "programme_fixed"


def test_a_booking_names_a_part_of_its_own_event(programme: Programme) -> None:
    member = programme.member()
    new = NewAssignment(member.pk, VolunteerRole.DRIVER, day_id=programme.days[0].pk)
    client = signed_in(programme.coordinator)
    body = {"member_id": str(member.pk), "day_id": str(programme.days[0].pk)}
    assert send(client, "post", f"events/{programme.trip.pk}/volunteer-assignments", body).status_code == 404
    with pytest.raises(Exception, match="when the volunteer is needed"):
        propose_volunteer(programme.coordinator, programme.retreat.pk, new, now=now())
