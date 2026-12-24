"""Rules that must hold when requests arrive together. Every worker has its own connection and starts at the
same barrier."""

from __future__ import annotations

import uuid
from datetime import timedelta
from functools import partial

import pytest

from apps.identity.domain.roles import Role
from apps.missions.domain.programme import EventPhase
from apps.missions.models import FacilitatorAssignment, RetreatSession
from apps.missions.services import events, retreats
from apps.missions.services.access import lock_day, lock_session
from apps.teams.models import TeamMember
from tests.programme import (
    as_person,
    make_day,
    make_event,
    make_session,
    match,
    member,
    new_user,
    run_together,
    scoped_user,
    soon,
    while_held,
)

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]


@pytest.mark.parametrize("checked_first", [True, False])
def test_of_two_overlapping_assignments_exactly_one_succeeds(
    monkeypatch: pytest.MonkeyPatch, checked_first: bool
) -> None:
    """Without the service's own check, the database constraint alone gives the same answer."""
    if not checked_first:
        monkeypatch.setattr(retreats, "_assert_free", lambda *args: None)
    admin = new_user(Role.SYSTEM_ADMIN)
    held = [make_event(admin) for _ in range(4)]
    leads = [scoped_user(Role.RETREAT_COORDINATOR, event.pk, include_descendants=True) for event in held]
    days = [make_day(admin, event) for event in held]
    for round_number in range(3):
        facilitator = member()
        sessions = [make_session(admin, day, soon(24 * (round_number + 1))) for day in days]

        def assign(index: int, sessions: list[RetreatSession] = sessions, person: TeamMember = facilitator) -> None:
            with as_person(leads[index]):
                retreats.assign_facilitator(leads[index], sessions[index].pk, person.pk)

        outcomes = run_together([partial(assign, index) for index in range(4)])
        assert sorted(outcomes) == ["ResourceConflictError"] * 3 + ["ok"]
        assert FacilitatorAssignment.objects.filter(facilitator=facilitator, status="ACTIVE").count() == 1


def test_cancelling_an_event_while_someone_is_assigned_leaves_nobody_blocked() -> None:
    admin = new_user(Role.SYSTEM_ADMIN)
    for _ in range(4):
        event = make_event(admin)
        session = make_session(admin, make_day(admin, event), soon())
        person = member()

        def assign(session_id: uuid.UUID = session.pk, person_id: uuid.UUID = person.pk) -> None:
            with as_person(admin):
                retreats.assign_facilitator(admin, session_id, person_id)

        def cancel(event_id: uuid.UUID = event.pk) -> None:
            with as_person(admin):
                events.update_event(admin, event_id, {"phase": EventPhase.CANCELLED}, match(1))

        outcomes = run_together([assign, cancel])
        assert outcomes[1] == "ok"
        assert outcomes[0] in {"ok", "ConflictError"}
        assert not FacilitatorAssignment.objects.filter(event=event, status="ACTIVE").exists()


def test_moving_a_session_while_its_facilitator_is_booked_elsewhere_never_overlaps() -> None:
    admin = new_user(Role.SYSTEM_ADMIN)
    day = make_day(admin, make_event(admin))
    other_day = make_day(admin, make_event(admin))
    for hours in (24, 72, 120):
        person = member()
        early, late = make_session(admin, day, soon(hours)), make_session(admin, other_day, soon(hours + 24))
        with as_person(admin):
            retreats.assign_facilitator(admin, early.pk, person.pk)

        def move(session: RetreatSession = early, ahead: int = hours + 24) -> None:
            with as_person(admin):
                to = soon(ahead)
                times = {"starts_at": to, "ends_at": to + timedelta(hours=1)}
                retreats.update_session(admin, session.pk, times, match(1))

        def assign(session: RetreatSession = late, person: TeamMember = person) -> None:
            with as_person(admin):
                retreats.assign_facilitator(admin, session.pk, person.pk)

        assert sorted(run_together([move, assign])) == ["ResourceConflictError", "ok"]


def test_assigning_and_editing_take_their_locks_in_the_same_order() -> None:
    """A direct insert reaches the day before the session, as an edit does, so neither waits for the other."""
    admin = new_user(Role.SYSTEM_ADMIN)
    event = make_event(admin)
    day = make_day(admin, event)
    session = make_session(admin, day, soon())
    person = member()

    def assign() -> None:
        with as_person(admin):
            FacilitatorAssignment.objects.create(session=session, event=event, facilitator=person, assigned_by=admin)

    held = while_held(partial(lock_day, admin, day.pk), assign, then=partial(lock_session, admin, session.pk))
    assert held == "ok"


def test_assignments_and_edits_of_one_day_never_deadlock() -> None:
    admin = new_user(Role.SYSTEM_ADMIN)
    day = make_day(admin, make_event(admin))
    sessions = [make_session(admin, day, soon(24 * number)) for number in range(1, 4)]
    people = [member() for _ in range(3)]

    def assign(index: int) -> None:
        with as_person(admin):
            retreats.assign_facilitator(admin, sessions[index].pk, people[index].pk)

    def rename(index: int) -> None:
        with as_person(admin):
            retreats.update_session(admin, sessions[index].pk, {"objective": "Welcome"}, match(1))

    def move_venue() -> None:
        with as_person(admin):
            retreats.update_day(admin, day.pk, {"venue": "Hall"}, match(1))

    works = [partial(work, index) for index in range(3) for work in (assign, rename)]
    assert run_together([*works, move_venue]) == ["ok"] * 7
