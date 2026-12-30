"""The rules of the programme on their own, without a database."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date, time, timedelta

import pytest

from apps.missions.domain import enums as e
from apps.missions.domain import rules
from apps.missions.domain.digest import (
    PlannedActivity,
    PlannedCount,
    PlannedDay,
    PlannedItem,
    PlannedSession,
    Programme,
    programme_digest,
)
from apps.missions.domain.errors import PhaseChangeError, ProgrammeFixedError
from apps.missions.domain.pack import PackRow, to_csv
from apps.platform.domain.errors import ValidationError

DAY = date(2027, 6, 10)


def test_each_phase_allows_only_its_own_steps() -> None:
    assert rules.allowed_commands(e.EventPhase.COMPLETED) == []
    assert rules.allowed_commands(e.EventPhase.CANCELLED) == [e.PhaseCommand.REOPEN]
    # Under a trip that is over, a part still goes to its own end; under one called off, it waits.
    finish = [e.PhaseCommand.COMPLETE, e.PhaseCommand.CANCEL]
    assert rules.allowed_commands(e.EventPhase.IN_PROGRESS, e.EventPhase.COMPLETED) == finish
    assert rules.allowed_commands(e.EventPhase.CANCELLED, e.EventPhase.COMPLETED) == []
    assert rules.allowed_commands(e.EventPhase.IN_PROGRESS, e.EventPhase.CANCELLED) == []
    assert rules.move_phase(e.EventPhase.PLANNED, e.PhaseCommand.CONFIRM) == e.EventPhase.CONFIRMED
    for phase, command in [("DRAFT", "START"), ("PLANNED", "COMPLETE"), ("COMPLETED", "REOPEN")]:
        with pytest.raises(PhaseChangeError):
            rules.move_phase(e.EventPhase(phase), e.PhaseCommand(command))


def test_a_trip_is_over_from_its_last_day_on() -> None:
    trip, day_before = e.EventType.MISSION_TRIP, DAY - timedelta(1)
    assert [rules.is_over(trip, DAY, today) for today in (day_before, DAY, DAY + timedelta(1))] == [False, True, True]
    assert rules.is_over(trip, None, DAY)
    assert rules.is_over(e.EventType.SCHOOL_VISIT, DAY, day_before)


def test_dates_move_only_before_the_event_starts() -> None:
    rules.check_movable(e.EventPhase.CONFIRMED, e.EventPhase.DRAFT)
    with pytest.raises(ProgrammeFixedError):
        rules.check_movable(e.EventPhase.IN_PROGRESS)


@pytest.mark.parametrize(
    ("days", "fine"),
    [
        ([DAY, DAY + timedelta(1), DAY + timedelta(2)], True),
        ([None, None, None], True),
        ([DAY, DAY + timedelta(1), None], False),
        ([DAY, DAY + timedelta(1), DAY + timedelta(3)], False),
        ([DAY + timedelta(2), DAY + timedelta(1), DAY], False),
    ],
)
def test_the_days_of_a_retreat_follow_each_other(days: list[date | None], fine: bool) -> None:
    if fine:
        rules.check_consecutive(days)
    else:
        with pytest.raises(ValidationError):
            rules.check_consecutive(days)


@pytest.mark.parametrize(
    ("days", "total"),
    [
        (["ABSENT", "ATTENDED"], "ATTENDED"),
        (["EXCUSED", "ABSENT"], "ABSENT"),
        (["EXCUSED", "NOT_RECORDED"], "EXCUSED"),
        ([], "NOT_RECORDED"),
    ],
)
def test_attendance_at_a_retreat_follows_from_its_days(days: list[str], total: str) -> None:
    assert rules.roll_up([e.Attendance(day) for day in days]) == total


@pytest.mark.parametrize("reference", ["", "RST-27-KB", "RST-2027-A1"])
def test_a_roster_reference_names_a_list(reference: str) -> None:
    rules.check_roster_reference(reference)


@pytest.mark.parametrize("reference", ["Asha Example", "RST-27-asha", "RST-27-ASHAEXAMPLE", "27-KB"])
def test_a_roster_reference_never_names_a_pupil(reference: str) -> None:
    with pytest.raises(ValidationError):
        rules.check_roster_reference(reference)


def _trip(**changes: object) -> rules.TripPlan:
    days = tuple(rules.DayPlan(n + 1, DAY + timedelta(n), False, 1) for n in range(3))
    plan = rules.TripPlan(
        phase=e.EventPhase.PLANNED,
        starts_on=DAY - timedelta(5),
        ends_on=DAY + timedelta(5),
        has_retreat=True,
        days=days,
        visits=(rules.VisitPlan(DAY, False, True),),
        approvals=dict.fromkeys(e.ApprovalCategory, e.ApprovalOutcome.APPROVED),
    )
    return replace(plan, **changes)  # type: ignore[arg-type]


def test_a_complete_plan_is_ready() -> None:
    assert rules.trip_gates(_trip()) == []
    assert rules.trip_readiness(_trip()) == e.Readiness.READY


@pytest.mark.parametrize(
    ("changes", "gate"),
    [
        ({"starts_on": None}, e.Gate.DATES_MISSING),
        ({"has_retreat": False, "days": ()}, e.Gate.RETREAT_MISSING),
        (
            {"days": tuple(rules.DayPlan(n + 1, DAY + timedelta(n), False, 0) for n in range(3))},
            e.Gate.SESSIONS_MISSING,
        ),
        ({"visits": (rules.VisitPlan(DAY, False, False),)}, e.Gate.VISIT_NOT_CONFIRMED),
        ({"visits": (rules.VisitPlan(DAY + timedelta(9), False, True),)}, e.Gate.OUTSIDE_TRIP),
        ({"approvals": {}}, e.Gate.SAFEGUARDING_APPROVAL),
    ],
)
def test_each_gap_in_the_plan_is_named(changes: dict[str, object], gate: e.Gate) -> None:
    assert gate in rules.trip_gates(_trip(**changes))
    assert rules.trip_readiness(_trip(**changes)) == e.Readiness.REVIEW_REQUIRED


def test_a_rejected_plan_is_blocked_and_a_cancelled_visit_is_no_gap() -> None:
    rejected = {**_trip().approvals, e.ApprovalCategory.SAFEGUARDING: e.ApprovalOutcome.REJECTED}
    assert rules.trip_readiness(_trip(approvals=rejected)) == e.Readiness.BLOCKED
    assert rules.trip_gates(_trip(visits=(rules.VisitPlan(None, True, False),))) == []


def _programme() -> Programme:
    one, two, school = (uuid.UUID(int=n) for n in (1, 2, 3))
    session = PlannedSession(one, "Opening", time(9), time(10), False)
    return Programme(
        starts_on=DAY,
        ends_on=DAY,
        venue="Hall",
        activities=(
            PlannedActivity(one, "RETREAT", DAY, DAY, "", False),
            PlannedActivity(two, "SCHOOL_VISIT", DAY, DAY, "", False, school, 30),
        ),
        days=(PlannedDay(1, DAY, "", False, (session, replace(session, session_id=two)), (PlannedCount(school, 40),)),),
        logistics=(PlannedItem(one, "MEALS", "Lunch", 10, "plates", False),),
    )


def test_the_fingerprint_ignores_the_order_the_plan_is_read_in() -> None:
    plan = _programme()
    day = plan.days[0]
    shuffled = replace(plan, activities=plan.activities[::-1], days=(replace(day, sessions=day.sessions[::-1]),))
    assert programme_digest(shuffled) == programme_digest(plan)


def test_the_fingerprint_follows_everything_that_is_planned() -> None:
    plan = _programme()
    day, item = plan.days[0], plan.logistics[0]
    changed = [
        replace(plan, starts_on=DAY + timedelta(1)),
        replace(plan, venue="Field"),
        replace(plan, activities=(plan.activities[0], replace(plan.activities[1], planned_count=31))),
        replace(plan, days=(replace(day, sessions=(replace(day.sessions[0], end=time(11)), day.sessions[1])),)),
        replace(plan, days=(replace(day, counts=(replace(day.counts[0], planned=41),)),)),
        replace(plan, logistics=(replace(item, required=11),)),
    ]
    digests = {programme_digest(one) for one in (plan, *changed)}
    assert len(digests) == len(changed) + 1


def test_a_pack_is_written_through_the_cell_it_is_given() -> None:
    written = to_csv([PackRow("Volunteer", "=1+1")], lambda value: value.replace("=", "'=")).decode("utf-8-sig")
    assert written.splitlines()[0] == "Section,Item,Date,Start,End,Place,Person,Quantity,State"
    assert "'=1+1" in written
