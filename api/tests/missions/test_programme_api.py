"""Events, mission trips, visits and retreats as a page works with them."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import ScopeNode
from apps.missions import models as m
from apps.missions.domain.enums import PhaseCommand
from apps.missions.domain.errors import PhaseChangeError
from apps.missions.selectors import queries
from apps.missions.services import events
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.missions.support import (
    ARRIVAL,
    DEPARTURE,
    FIRST_RETREAT_DAY,
    REASON,
    YEAR,
    Programme,
    api,
    at,
    error_of,
    fresh,
    holding,
    person,
    seen,
    send,
)
from tests.people import new_school, signed_in

pytestmark = pytest.mark.django_db


@pytest.fixture
def client(programme: Programme) -> Any:
    return signed_in(programme.coordinator)


def test_a_trip_grows_from_a_draft_to_a_confirmed_plan() -> None:
    coordinator = person(Role.MISSION_COORDINATOR)
    client, school = signed_in(coordinator), new_school()
    body = {
        "title": "Summer trip",
        "occurrence_code": f"MT-{YEAR}",
        "cycle_label": "Summer",
        "cycle_year": YEAR,
        "starts_on": str(ARRIVAL),
        "ends_on": str(DEPARTURE),
    }
    created = send(client, "post", "mission-trips", body)
    assert created.status_code == 201, created.json()
    trip = created.json()
    path = f"mission-trips/{trip['id']}"
    assert trip["phase"] == "DRAFT"
    assert trip["programme_revision"] == 1
    assert created["ETag"] == '"1"'
    assert "RETREAT_MISSING" in trip["plan"]["unmet"]

    visit = send(
        client,
        "post",
        f"{path}/school-visits",
        {"school_id": str(school.pk), "visit_date": str(ARRIVAL), "planned_count": 30},
        version=1,
    )
    assert visit.status_code == 201, visit.json()
    assert visit.json()["title"] == school.name
    assert visit.json()["parent_event_id"] == trip["id"]

    trip = client.get(api(path)).json()
    assert trip["programme_revision"] == 2
    retreat = send(client, "post", f"{path}/retreat", {"first_date": str(FIRST_RETREAT_DAY)}, version=trip["version"])
    assert retreat.status_code == 201, retreat.json()
    days = client.get(api(f"retreats/{retreat.json()['id']}/days")).json()["items"]
    assert [day["local_date"] for day in days] == [str(FIRST_RETREAT_DAY + timedelta(days=n)) for n in range(3)]
    assert retreat.json()["ends_on"] == days[2]["local_date"]

    for day in days:
        session = send(
            client,
            "post",
            f"retreat-days/{day['id']}/sessions",
            {"title": "Opening", "start_time": "09:00", "end_time": "10:30"},
        )
        assert session.status_code == 201, session.json()
        assert session.json()["day"]["day_number"] == day["day_number"]
    trip = client.get(api(path)).json()
    assert trip["plan"]["unmet"] == [
        "VISIT_NOT_CONFIRMED",
        "OPERATIONS_APPROVAL",
        "SCHOOL_PERMISSION_APPROVAL",
        "SAFEGUARDING_APPROVAL",
    ]
    listed = client.get(api("mission-trips")).json()["items"]
    assert [one["id"] for one in listed] == [trip["id"]]


def test_an_event_of_its_own_is_changed_and_archived(client: Any) -> None:
    created = send(client, "post", "events", {"type": "HARAMBEE", "title": "Fund day", "starts_on": str(ARRIVAL)})
    assert created.status_code == 201, created.json()
    path = f"events/{created.json()['id']}"
    changed = send(client, "patch", path, {"title": "Fund evening", "local_time": "18:30"}, version=1)
    assert changed.status_code == 200, changed.json()
    assert changed.json()["title"] == "Fund evening"
    assert changed.json()["local_time"] == "18:30:00"
    with rls_transaction(SYSTEM_CONTEXT):
        assert ScopeNode.objects.get(pk=created.json()["id"]).name == "Fund evening"
    archived = send(client, "post", f"{path}/archive", {"reason": "Called off early"}, version=2)
    assert archived.status_code == 200
    assert archived.json()["allowed_commands"] == []
    refused = send(client, "patch", path, {"venue": "Hall"}, version=3)
    assert refused.status_code == 409
    restored = send(client, "post", f"{path}/restore", version=3)
    assert restored.status_code == 200
    assert restored.json()["archived_at"] is None


@pytest.mark.parametrize("field", ["phase", "programme_revision", "parent_event_id", "type", "created_by_id"])
def test_a_change_never_names_what_the_server_decides(client: Any, programme: Programme, field: str) -> None:
    refused = send(client, "patch", f"events/{programme.trip.pk}", {field: "CONFIRMED"}, version=1)
    assert refused.status_code in {400, 422}
    assert fresh(programme.trip).phase == "DRAFT"


def test_a_stale_version_is_refused(client: Any, programme: Programme) -> None:
    path = f"events/{programme.trip.pk}"
    assert send(client, "patch", path, {"venue": "Hall"}, version=1).status_code == 412
    assert send(client, "patch", path, {"venue": "Hall"}).status_code == 428


def test_a_trip_has_one_retreat_and_a_year_one_trip(client: Any, programme: Programme) -> None:
    version = fresh(programme.trip).version
    second = send(client, "post", f"mission-trips/{programme.trip.pk}/retreat", {}, version=version)
    assert second.status_code == 409
    assert error_of(second)["code"] == "retreat_exists"
    body = {"title": "Another", "occurrence_code": f"MT-{YEAR}-B", "cycle_label": "B", "cycle_year": YEAR}
    again = send(client, "post", "mission-trips", body)
    assert again.status_code == 409
    assert error_of(again)["code"] == "mission_cycle_taken"


@pytest.mark.parametrize("kind", ["MISSION_TRIP", "SCHOOL_VISIT", "RETREAT"])
def test_parts_of_a_trip_are_not_created_as_events(client: Any, kind: str) -> None:
    assert send(client, "post", "events", {"type": kind, "title": "Sideways"}).status_code in {400, 422}


def test_nothing_is_part_of_a_part(client: Any, programme: Programme) -> None:
    body = {"type": "OTHER", "title": "Nested", "parent_event_id": str(programme.retreat.pk)}
    assert send(client, "post", "events", body).status_code == 404
    body["parent_event_id"] = str(programme.trip.pk)
    created = send(client, "post", "events", body)
    assert created.status_code == 201, created.json()
    parts = client.get(api(f"events?parent_event_id={programme.trip.pk}")).json()["items"]
    assert {one["id"] for one in parts} == {
        created.json()["id"],
        str(programme.visit.pk),
        str(programme.retreat.pk),
    }


def test_a_visit_outside_the_trip_is_refused(client: Any, programme: Programme) -> None:
    late = str(DEPARTURE + timedelta(days=1))
    refused = send(
        client, "patch", f"school-visits/{programme.visit.pk}", {"starts_on": late, "ends_on": late}, version=2
    )
    assert refused.status_code in {400, 422}, refused.json()
    assert fresh(programme.visit).starts_on == ARRIVAL + timedelta(days=2)


def test_an_incomplete_plan_is_not_confirmed(programme: Programme, client: Any) -> None:
    programme.move(PhaseCommand.PLAN)
    version = fresh(programme.trip).version
    path = f"events/{programme.trip.pk}/transition"
    refused = send(client, "post", path, {"command": "CONFIRM"}, version=version)
    assert refused.status_code == 409
    assert error_of(refused)["code"] == "event_not_ready"
    assert error_of(refused)["details"]["unmet"] == [
        "OPERATIONS_APPROVAL",
        "SCHOOL_PERMISSION_APPROVAL",
        "SAFEGUARDING_APPROVAL",
    ]
    assert send(client, "post", path, {"command": "START"}, version=version).status_code == 409
    programme.approve_all()
    confirmed = send(client, "post", path, {"command": "CONFIRM"}, version=version)
    assert confirmed.status_code == 200
    assert confirmed.json()["phase"] == "CONFIRMED"


def test_a_trip_is_not_completed_before_its_last_day_in_nairobi(programme: Programme, client: Any) -> None:
    programme.confirm_trip()
    programme.move(PhaseCommand.START)
    path = f"events/{programme.trip.pk}"
    assert client.get(api(path)).json()["allowed_commands"] == ["CANCEL"]
    version = fresh(programme.trip).version
    refused = send(client, "post", f"{path}/transition", {"command": "COMPLETE"}, version=version)
    assert refused.status_code == 409
    assert error_of(refused)["code"] == "event_phase_change"
    assert f"{DEPARTURE:%d %b %Y}" in error_of(refused)["message"]
    # The day begins in Nairobi while it is still the evening before in UTC.
    with pytest.raises(PhaseChangeError):
        programme.move(PhaseCommand.COMPLETE, when=at(DEPARTURE, 0) - timedelta(minutes=1))
    assert fresh(programme.trip).phase == "IN_PROGRESS"
    programme.move(PhaseCommand.COMPLETE, when=at(DEPARTURE, 0))
    assert fresh(programme.trip).phase == "COMPLETED"


ENDS_TRIPS = [Role.MISSION_COORDINATOR, Role.LEADERSHIP_COORDINATOR, Role.SYSTEM_ADMIN]
PLANS_TRIPS_ONLY = [Role.EVENT_COORDINATOR, Role.RETREAT_COORDINATOR]
SEES_TRIPS_ONLY = [
    Role.US_BOARD_LIAISON,
    Role.MISSION_TEAM_MEMBER,
    Role.SAFEGUARDING_FOCAL_POINT,
]


def _offered(user: Any, event: m.ProgrammeEvent, when: datetime) -> set[str]:
    return set(queries.get_event(user, event.pk, now=when).allowed_commands)


@pytest.mark.parametrize("command", [PhaseCommand.COMPLETE, PhaseCommand.CANCEL])
@pytest.mark.parametrize("role", ENDS_TRIPS)
def test_the_mission_coordinator_and_leaders_end_a_trip(
    programme: Programme, role: Role, command: PhaseCommand
) -> None:
    programme.confirm_trip()
    programme.move(PhaseCommand.START)
    user, last_day = person(role), at(DEPARTURE, 9)
    assert _offered(user, programme.trip, last_day) == {PhaseCommand.COMPLETE, PhaseCommand.CANCEL}
    ended = events.transition_event(user, programme.trip.pk, command, seen(programme.trip), now=last_day)
    assert ended.phase in {"COMPLETED", "CANCELLED"}


@pytest.mark.parametrize("role", PLANS_TRIPS_ONLY + SEES_TRIPS_ONLY)
def test_nobody_else_ends_a_trip(programme: Programme, role: Role) -> None:
    programme.confirm_trip()
    programme.move(PhaseCommand.START)
    user, last_day = person(role), at(DEPARTURE, 9)
    assert _offered(user, programme.trip, last_day) == set()
    for command in (PhaseCommand.COMPLETE, PhaseCommand.CANCEL):
        with pytest.raises(PermissionDeniedError):
            events.transition_event(user, programme.trip.pk, command, seen(programme.trip), now=last_day)
    assert fresh(programme.trip).phase == "IN_PROGRESS"


def test_a_graduate_facilitator_finds_no_trip_to_end(programme: Programme) -> None:
    programme.confirm_trip()
    programme.move(PhaseCommand.START)
    user, last_day = person(Role.GRADUATE_FACILITATOR), at(DEPARTURE, 9)
    for command in (PhaseCommand.COMPLETE, PhaseCommand.CANCEL):
        with pytest.raises(NotFoundError):
            events.transition_event(user, programme.trip.pk, command, seen(programme.trip), now=last_day)
    assert fresh(programme.trip).phase == "IN_PROGRESS"


def test_the_day_a_trip_can_be_completed_is_named_to_whoever_can_complete_it(programme: Programme) -> None:
    programme.confirm_trip()
    programme.move(PhaseCommand.START)
    trip_only = holding(Role.MISSION_COORDINATOR, ScopeType.EVENT, programme.trip.pk)
    day_before, last_day = at(DEPARTURE, 0) - timedelta(minutes=1), at(DEPARTURE, 0)

    def named_to(user: Any, when: datetime) -> date | None:
        return queries.get_event(user, programme.trip.pk, now=when).completable_from

    assert _offered(trip_only, programme.trip, day_before) == set()
    assert named_to(trip_only, day_before) == DEPARTURE
    assert _offered(trip_only, programme.trip, last_day) == {PhaseCommand.COMPLETE}
    assert named_to(trip_only, last_day) is None
    for role in PLANS_TRIPS_ONLY + SEES_TRIPS_ONLY:
        assert named_to(person(role), day_before) is None


@pytest.mark.parametrize("role", PLANS_TRIPS_ONLY)
def test_event_and_retreat_coordinators_keep_every_other_step(programme: Programme, role: Role) -> None:
    user = person(role)

    def move(command: PhaseCommand, event: m.ProgrammeEvent) -> None:
        assert command in _offered(user, event, timezone.now())
        events.transition_event(user, event.pk, command, seen(event), now=timezone.now())

    assert _offered(user, programme.trip, timezone.now()) == {PhaseCommand.PLAN}
    move(PhaseCommand.PLAN, programme.trip)
    programme.approve_all()
    move(PhaseCommand.CONFIRM, programme.trip)
    move(PhaseCommand.START, programme.trip)
    for command in (PhaseCommand.PLAN, PhaseCommand.CONFIRM, PhaseCommand.START, PhaseCommand.COMPLETE):
        move(command, programme.visit)
    move(PhaseCommand.CANCEL, programme.retreat)
    programme.move(PhaseCommand.CANCEL)
    move(PhaseCommand.REOPEN, programme.trip)
    archived = events.archive_event(user, programme.trip.pk, REASON, seen(programme.trip), now=timezone.now())
    assert archived.archived_at is not None


def test_cancelling_a_trip_is_offered_only_to_someone_who_reaches_its_parts(programme: Programme) -> None:
    trip_only = holding(Role.MISSION_COORDINATOR, ScopeType.EVENT, programme.trip.pk)
    with_parts = holding(Role.MISSION_COORDINATOR, ScopeType.EVENT, programme.trip.pk, include_descendants=True)
    assert PhaseCommand.CANCEL not in _offered(trip_only, programme.trip, timezone.now())
    assert PhaseCommand.CANCEL in _offered(with_parts, programme.trip, timezone.now())


def test_completing_a_trip_leaves_its_parts_as_they_are(programme: Programme) -> None:
    programme.confirm_trip()
    programme.move(PhaseCommand.CANCEL, programme.visit)
    # Calling a visit off changes the plan, so it is approved again before the trip starts.
    programme.approve_all()
    programme.move(PhaseCommand.START)
    programme.move(PhaseCommand.COMPLETE, when=at(DEPARTURE, 0))
    assert fresh(programme.trip).phase == "COMPLETED"
    assert fresh(programme.visit).phase == "CANCELLED"
    assert fresh(programme.retreat).phase == "DRAFT"


def test_the_parts_of_a_finished_trip_are_finished_one_by_one(programme: Programme, client: Any) -> None:
    programme.confirm_trip()
    programme.move(PhaseCommand.START)
    programme.move(PhaseCommand.COMPLETE, when=at(DEPARTURE, 0))

    def commands(event: m.ProgrammeEvent) -> list[str]:
        return list(client.get(api(f"events/{event.pk}")).json()["allowed_commands"])

    for command in (PhaseCommand.PLAN, PhaseCommand.CONFIRM, PhaseCommand.START, PhaseCommand.COMPLETE):
        assert command in commands(programme.visit)
        programme.move(command, programme.visit)
    assert fresh(programme.visit).phase == "COMPLETED"
    programme.move(PhaseCommand.CANCEL, programme.retreat)
    # Nothing is planned again under a trip that is over.
    assert commands(programme.retreat) == []
    with pytest.raises(PhaseChangeError):
        programme.move(PhaseCommand.REOPEN, programme.retreat)


def test_the_parts_of_a_cancelled_trip_keep_their_phase(programme: Programme, client: Any) -> None:
    programme.move(PhaseCommand.CANCEL)
    assert client.get(api(f"events/{programme.visit.pk}")).json()["allowed_commands"] == []
    with pytest.raises(PhaseChangeError):
        programme.move(PhaseCommand.CANCEL, programme.visit)


def test_a_reopened_trip_needs_new_approvals(programme: Programme) -> None:
    programme.confirm_trip()
    before = programme.revision
    programme.move(PhaseCommand.CANCEL)
    programme.move(PhaseCommand.REOPEN)
    assert programme.revision == before + 2
    with rls_transaction(SYSTEM_CONTEXT):
        assert not m.PlanApproval.objects.filter(event=programme.trip, programme_revision=programme.revision).exists()


def test_a_day_holder_works_on_that_day_only(programme: Programme) -> None:
    day, other = programme.days[0], programme.days[1]
    client = signed_in(holding(Role.RETREAT_COORDINATOR, ScopeType.RETREAT_DAY, day.pk))
    shown = client.get(api(f"retreat-days/{day.pk}"))
    assert shown.status_code == 200
    assert set(shown.json()["retreat"]) == {"id", "title", "phase", "starts_on", "ends_on"}
    listed = client.get(api(f"retreats/{programme.retreat.pk}/days")).json()["items"]
    assert [one["id"] for one in listed] == [str(day.pk)]
    assert send(client, "patch", f"retreat-days/{day.pk}", {"venue": "Hall"}, version=1).status_code == 200
    created = send(client, "post", f"retreat-days/{day.pk}/sessions", {"title": "Closing"})
    assert created.status_code == 201, created.json()
    for path in (
        f"retreat-days/{other.pk}",
        f"retreat-days/{other.pk}/sessions",
        f"retreat-sessions/{programme.sessions[1].pk}",
        f"events/{programme.retreat.pk}",
        f"events/{programme.trip.pk}",
        f"events/{programme.trip.pk}/logistics",
        f"mission-trips/{programme.trip.pk}",
        f"mission-trips/{programme.trip.pk}/approvals",
        f"school-visits/{programme.visit.pk}",
    ):
        assert client.get(api(path)).status_code == 404, path
    assert send(client, "patch", f"retreat-days/{other.pk}", {"venue": "X"}, version=1).status_code == 404


def test_a_session_holder_is_told_that_its_day_is_cancelled(programme: Programme) -> None:
    day, session = programme.days[0], programme.sessions[0]
    path = api(f"retreat-sessions/{session.pk}")
    client = signed_in(holding(Role.RETREAT_COORDINATOR, ScopeType.RETREAT_SESSION, session.pk))
    assert client.get(api(f"retreat-days/{day.pk}")).status_code == 404
    assert client.get(path).json()["day"]["state"] == "PLANNED"
    cancelled = send(
        signed_in(programme.coordinator), "patch", f"retreat-days/{day.pk}", {"state": "CANCELLED"}, version=1
    )
    assert cancelled.status_code == 200, cancelled.json()
    shown = client.get(path).json()
    assert (shown["day"]["state"], shown["state"]) == ("CANCELLED", "PLANNED")


def test_a_trip_holder_without_its_activities_sees_the_trip_alone(programme: Programme) -> None:
    client = signed_in(holding(Role.MISSION_COORDINATOR, ScopeType.EVENT, programme.trip.pk, include_descendants=False))
    trip = client.get(api(f"mission-trips/{programme.trip.pk}"))
    assert trip.status_code == 200
    assert trip.json()["plan"] is None
    assert trip.json()["can_reschedule"] is False
    assert client.get(api(f"mission-trips/{programme.trip.pk}/school-visits")).json()["items"] == []
    for path in (
        f"events/{programme.retreat.pk}",
        f"school-visits/{programme.visit.pk}",
        f"retreats/{programme.retreat.pk}/days",
        f"retreat-days/{programme.days[0].pk}",
    ):
        assert client.get(api(path)).status_code == 404, path
    version = trip.json()["version"]
    moved = send(client, "post", f"mission-trips/{programme.trip.pk}/reschedule", {"shift_days": 1}, version=version)
    assert moved.status_code == 403


def test_someone_without_a_part_in_events_is_turned_away(programme: Programme) -> None:
    client = signed_in(person(Role.SCHOLARSHIP_COORDINATOR))
    for path in ("events", "mission-trips", f"events/{programme.trip.pk}"):
        assert client.get(api(path)).status_code == 403


def test_a_viewer_changes_nothing(programme: Programme) -> None:
    client = signed_in(person(Role.MISSION_TEAM_MEMBER))
    shown = client.get(api(f"events/{programme.trip.pk}")).json()
    assert shown["can_edit"] is False
    assert shown["allowed_commands"] == []
    refused = send(client, "patch", f"events/{programme.trip.pk}", {"venue": "X"}, version=shown["version"])
    assert refused.status_code == 403
