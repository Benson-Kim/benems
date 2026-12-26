"""Operations packs, what a retry returns, and what is left of a person after erasure."""

from __future__ import annotations

import csv
import io
from datetime import time, timedelta
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command

from apps.identity.api.decorators import IDEMPOTENT, RECALLS
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import AppUser
from apps.identity.services.grants import disable_user, revoke_role_grant
from apps.missions import models as m
from apps.missions.domain.enums import RetreatDayState
from apps.missions.services.packs import empty_expired_packs
from apps.missions.services.retreats import update_day
from apps.platform.models import AuditEvent, IdempotencyRecord
from apps.platform.services.personal_data import ERASED_TEXT, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import SensitiveRead, register_sensitive_read_guard
from apps.retention.services.erasure import decide_erasure, request_erasure
from apps.teams.domain.errors import AccountLinkError
from apps.teams.models import TeamMember
from apps.teams.services.members import link_account, unlink_account
from config.routes import api_routes
from tests.missions.support import (
    ARRIVAL,
    DEPARTURE,
    REASON,
    YEAR,
    Programme,
    api,
    at,
    cleared,
    error_of,
    fresh,
    holding,
    now,
    person,
    proved,
    seen,
    send,
)
from tests.people import new_school, signed_in
from tests.teams.support import match

pytestmark = pytest.mark.django_db
PACK = {"purpose": "Printed copy for the drivers"}


@pytest.fixture
def holder(programme: Programme) -> AppUser:
    return cleared()


def _prepare(client: Any, programme: Programme) -> Any:
    return send(client, "post", f"mission-trips/{programme.trip.pk}/operations-pack", PACK)


def _path(programme: Programme, pack: dict[str, Any], step: str) -> str:
    return f"mission-trips/{programme.trip.pk}/operations-pack/{pack['id']}/{step}"


def test_a_pack_holds_the_plan_and_nothing_private(programme: Programme, holder: AppUser) -> None:
    programme.count()
    account, driver = person(), programme.member()
    link_account(person(Role.SYSTEM_ADMIN), driver.pk, account.pk, expected=match(driver.version), now=now())
    programme.book(driver, programme.trip, starts_at=at(ARRIVAL, 8), ends_at=at(ARRIVAL, 9))
    programme.item(label="=HYPERLINK(1)", responsible_id=driver.pk)
    client = signed_in(holder)
    pack = _prepare(client, programme)
    assert pack.status_code == 201, pack.json()
    assert "snapshot" not in pack.content.decode()
    answer = client.get(api(_path(programme, pack.json(), "download")))
    assert answer.status_code == 200
    assert answer["Content-Type"].startswith("text/csv")
    assert answer["Content-Disposition"].startswith("attachment; filename=")
    assert answer["Content-Security-Policy"] == "sandbox; default-src 'none'"
    assert answer["X-Content-Type-Options"] == "nosniff"
    assert set(answer["Cache-Control"].split(", ")) == {"private", "no-store"}
    text = answer.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert len({len(row) for row in rows}) == 1
    assert not [cell for row in rows for cell in row if cell.startswith(("=", "+", "-", "@"))]
    assert driver.name in text
    assert "Printed copy" not in text
    for private in (account.email, str(account.pk), programme.coordinator.email, str(driver.pk), "RST-"):
        assert private not in text, private
    with rls_transaction(SYSTEM_CONTEXT):
        assert AuditEvent.objects.filter(action="mission.pack.download").count() == 1


def test_a_pack_leaves_out_what_was_planned_for_a_cancelled_day(programme: Programme, holder: AppUser) -> None:
    cancelled, going = programme.days[0], programme.days[1]
    for day, session in ((cancelled, "Called off"), (going, "Still on")):
        programme.count(day)
        programme.session(day, session, time(15), time(16))
    update_day(programme.coordinator, cancelled.pk, seen(cancelled), state=RetreatDayState.CANCELLED, now=now())
    client = signed_in(holder)
    pack = _prepare(client, programme).json()
    text = client.get(api(_path(programme, pack, "download"))).content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    dates = [row[2] for row in rows if row[0] == "Expected pupils"]
    assert dates == [str(fresh(going).local_date)]
    assert "Still on" in text
    assert "Called off" not in text
    [listed] = [row for row in rows if row[0] == "Retreat day" and row[2] == str(cancelled.local_date)]
    assert "CANCELLED" in listed


def test_a_pack_opens_only_for_the_person_who_asked_for_it(programme: Programme, holder: AppUser) -> None:
    pack = _prepare(signed_in(holder), programme).json()
    other = signed_in(cleared())
    assert other.get(api(_path(programme, pack, "download"))).status_code == 404
    assert send(other, "post", _path(programme, pack, "withdraw")).status_code == 404
    assert other.get(api(f"mission-trips/{programme.trip.pk}/operations-pack")).json()["items"] == []


def test_a_pack_needs_clearance_for_the_whole_trip_and_a_fresh_proof(programme: Programme, holder: AppUser) -> None:
    trip = programme.trip.pk
    restricted = {"sensitivity_tier": SensitivityTier.RESTRICTED.value}
    refused = {
        "no clearance": programme.coordinator,
        "the trip alone": holding(
            Role.MISSION_COORDINATOR, ScopeType.EVENT, trip, include_descendants=False, **restricted
        ),
        "a day": holding(Role.RETREAT_COORDINATOR, ScopeType.RETREAT_DAY, programme.days[0].pk, **restricted),
        "a viewer": cleared(Role.MISSION_TEAM_MEMBER),
    }
    for why, user in refused.items():
        assert _prepare(signed_in(user), programme).status_code in {403, 404}, why
    whole = holding(Role.MISSION_COORDINATOR, ScopeType.EVENT, trip, include_descendants=True, **restricted)
    assert _prepare(signed_in(whole), programme).status_code == 201
    client = signed_in(holder)
    pack = _prepare(client, programme).json()
    proved(holder, seconds_ago=301)
    assert error_of(_prepare(client, programme))["code"] == "step_up_required"
    assert error_of(client.get(api(_path(programme, pack, "download"))))["code"] == "step_up_required"


def test_a_pack_closes_after_a_day_or_when_it_is_withdrawn(programme: Programme, holder: AppUser) -> None:
    client = signed_in(holder)
    first, second = (_prepare(client, programme).json() for _ in range(2))
    withdrawn = send(client, "post", _path(programme, first, "withdraw"))
    assert withdrawn.status_code == 200, withdrawn.json()
    refused = client.get(api(_path(programme, first, "download")))
    assert error_of(refused)["code"] == "operations_pack_unavailable"
    assert empty_expired_packs(now=now() + timedelta(hours=23)) == 0
    assert empty_expired_packs(now=now() + timedelta(hours=24, minutes=1)) == 1
    with rls_transaction(SYSTEM_CONTEXT):
        assert [one.snapshot_json for one in m.OperationsPackTicket.objects.all()] == [{}, {}]
    assert client.get(api(_path(programme, second, "download"))).status_code == 409


def test_losing_access_closes_a_pack(programme: Programme, holder: AppUser) -> None:
    client = signed_in(holder)
    pack = _prepare(client, programme).json()
    with rls_transaction(SYSTEM_CONTEXT):
        held = holder.role_grants.get()
    revoke_role_grant(cleared(Role.SYSTEM_ADMIN), held.pk, REASON, now=now())
    assert client.get(api(_path(programme, pack, "download"))).status_code in {401, 403}


# --- Retries --------------------------------------------------------------------------------------


def _mission_routes() -> dict[str, Any]:
    return {
        f"{route.name}:{method}": view
        for route in api_routes()
        for method, view in route.methods.items()
        if view.__module__.startswith("apps.missions.")
    }


@pytest.fixture
def twice(holder: AppUser) -> Any:
    client = signed_in(holder)
    used: set[str] = set()

    def write(method: str, path: str, body: object | None = None, version: int | None = None) -> Any:
        first, again = (send(client, method, path, body, version=version, key=f"{method}-{path}") for _ in range(2))
        assert first.status_code in {200, 201}, (path, first.content)
        assert (again.status_code, again.json()) == (first.status_code, first.json()), path
        assert again.get("ETag") == first.get("ETag"), path
        assert again["Idempotent-Replayed"] == "true"
        used.add(f"{first.resolver_match.url_name}:{method.upper()}")
        return first.json()

    write.used = used  # type: ignore[attr-defined]
    return write


@pytest.mark.usefixtures("application_role")
def test_every_write_answers_a_retry_the_same_and_stores_only_an_id(programme: Programme, twice: Any) -> None:
    trip = twice(
        "post",
        "mission-trips",
        {"title": "Next trip", "occurrence_code": f"MT-{YEAR + 3}", "cycle_label": "Next", "cycle_year": YEAR + 3},
    )
    path, one_day = f"mission-trips/{trip['id']}", {"starts_on": str(ARRIVAL), "ends_on": str(DEPARTURE)}
    twice("patch", path, {"title": "Later trip"}, 1)
    event = twice("post", "events", {"type": "HARAMBEE", "title": "Fund day", **one_day})
    twice("patch", f"events/{event['id']}", {"venue": "Hall"}, 1)
    twice("post", f"events/{event['id']}/transition", {"command": "CANCEL"}, 2)
    twice("post", f"events/{event['id']}/archive", {"reason": REASON}, 3)
    twice("post", f"events/{event['id']}/restore", None, 4)

    trip_path, retreat = f"mission-trips/{programme.trip.pk}", f"events/{programme.retreat.pk}"
    visit = twice(
        "post", f"{trip_path}/school-visits", {"school_id": str(new_school("Second School").pk)}, _version(programme)
    )
    twice("patch", f"school-visits/{visit['id']}", {"planned_count": 5}, 1)
    twice("post", f"{path}/retreat", {}, 2)
    member, other = programme.member(), programme.member()
    guest = twice("post", f"{retreat}/participants", {"member_id": str(member.pk), "group": "US_BOARD"})
    twice("patch", f"{retreat}/participants/{guest['id']}", {"rsvp": "CONFIRMED"}, 1)
    item = twice(
        "post", f"{retreat}/logistics", {"category": "MEALS", "label": "Lunch for 80", "required_quantity": 80}
    )
    twice("patch", f"{retreat}/logistics/{item['id']}", {"state": "REQUESTED"}, 1)
    day = f"retreat-days/{programme.days[0].pk}"
    twice("patch", day, {"venue": "Field"}, 1)
    session = twice("post", f"{day}/sessions", {"title": "Closing", "start_time": "15:00", "end_time": "16:00"})
    twice("patch", f"retreat-sessions/{session['id']}", {"objective": "Say goodbye"}, 1)
    twice("post", f"{day}/attendance", {"entries": [{"participation_id": guest["id"], "attendance": "ATTENDED"}]})
    count = twice("post", f"{day}/school-counts", {"school_id": str(programme.school.pk), "planned_count": 4})
    twice("patch", f"{day}/school-counts/{count['id']}", {"actual_count": 3}, 1)
    where = {"day_id": str(programme.days[0].pk), "session_id": session["id"]}
    booking = twice("post", f"{retreat}/volunteer-assignments", {"member_id": str(other.pk), **where})
    twice("post", f"volunteer-assignments/{booking['id']}/confirm", None, 1)
    twice("post", f"volunteer-assignments/{booking['id']}/release", None, 2)
    twice("post", f"{trip_path}/reschedule", {"shift_days": 1}, _version(programme))
    twice("post", f"{trip_path}/approvals", {"category": "OPERATIONS", "outcome": "APPROVED"}, _version(programme))
    pack = twice("post", f"{trip_path}/operations-pack", PACK)
    twice("post", f"{trip_path}/operations-pack/{pack['id']}/withdraw")

    writes = {name for name in _mission_routes() if not name.endswith(":GET")}
    assert twice.used == writes
    with rls_transaction(SYSTEM_CONTEXT):
        kept = str(list(IdempotencyRecord.objects.values_list("response_body", flat=True)))
    for said in ("Later trip", "Fund day", "Lunch for 80", "Say goodbye", member.name, other.name, "drivers"):
        assert said not in kept, said


def _version(programme: Programme) -> int:
    return int(fresh(programme.trip).version)


def test_every_write_reads_its_answer_again_for_a_retry() -> None:
    for name, view in _mission_routes().items():
        if not name.endswith(":GET"):
            assert getattr(view, IDEMPOTENT, False), name
            assert getattr(view, RECALLS, False), name


def test_a_retry_after_access_ended_returns_nothing(programme: Programme) -> None:
    day = programme.days[0].pk
    user = holding(Role.RETREAT_COORDINATOR, ScopeType.RETREAT_DAY, day)
    client = signed_in(user)

    def write() -> Any:
        return send(client, "patch", f"retreat-days/{day}", {"venue": "Hall"}, version=1, key="one")

    assert write().status_code == 200
    with rls_transaction(SYSTEM_CONTEXT):
        held = user.role_grants.get()
    revoke_role_grant(person(Role.SYSTEM_ADMIN), held.pk, REASON, now=now())
    ended = write()
    assert ended.status_code in {401, 403}
    assert "Hall" not in ended.content.decode()


def test_a_retry_counts_as_a_read(programme: Programme) -> None:
    client, reads = signed_in(programme.coordinator), []
    body = {"venue": "Hall"}
    path, version = f"events/{programme.trip.pk}", fresh(programme.trip).version
    send(client, "patch", path, body, version=version, key="one")

    def note(read: SensitiveRead) -> None:
        reads.append(read.record_ids)

    previous = register_sensitive_read_guard(note)
    try:
        send(client, "patch", path, body, version=version, key="one")
    finally:
        register_sensitive_read_guard(previous)
    assert reads == [(str(programme.trip.pk),)]


# --- Erasure --------------------------------------------------------------------------------------


def _erase(kind: str, subject_id: Any) -> None:
    asked = request_erasure(person(Role.SYSTEM_ADMIN), kind, subject_id, REASON, now=now())
    decide_erasure(person(Role.SYSTEM_ADMIN), asked.pk, approve=True, now=now())
    call_command("kh_run_erasures")
    with rls_transaction(SYSTEM_CONTEXT):
        asked.refresh_from_db()
    assert asked.status == "completed"


@pytest.fixture
def controls(tmp_path: Path, settings: Any) -> None:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")


def test_every_stored_field_is_classified() -> None:
    assert registry.unclassified() == []


@pytest.mark.usefixtures("controls")
def test_erasing_an_account_empties_its_packs_and_keeps_its_decisions(programme: Programme) -> None:
    holder = cleared()
    client = signed_in(holder)
    pack = _prepare(client, programme).json()
    decision = {"category": "OPERATIONS", "outcome": "APPROVED"}
    path = f"mission-trips/{programme.trip.pk}/approvals"
    assert send(client, "post", path, decision, version=_version(programme)).status_code == 201
    disable_user(person(Role.SYSTEM_ADMIN), holder.pk, REASON, now=now())
    _erase("user", holder.pk)
    with rls_transaction(SYSTEM_CONTEXT):
        emptied = m.OperationsPackTicket.objects.get(pk=pack["id"])
        assert m.PlanApproval.objects.get(event=programme.trip).decided_by_id == holder.pk
    assert (emptied.purpose, emptied.snapshot_json) == (ERASED_TEXT, {})
    assert emptied.revoked_at is not None


@pytest.mark.usefixtures("controls")
def test_erasing_a_member_withdraws_the_packs_that_name_them(programme: Programme, holder: AppUser) -> None:
    member = programme.member()
    booking = programme.book(member, programme.trip, starts_at=at(ARRIVAL, 8), ends_at=at(ARRIVAL, 9))
    client = signed_in(holder)
    naming = _prepare(client, programme).json()
    _erase("team_member", member.pk)
    with rls_transaction(SYSTEM_CONTEXT):
        assert m.OperationsPackTicket.objects.get(pk=naming["id"]).snapshot_json == {}
        assert TeamMember.objects.get(pk=member.pk).name == ERASED_TEXT
    assert fresh(booking).member_id == member.pk
    fine = _prepare(client, programme).json()
    text = client.get(api(_path(programme, fine, "download"))).content.decode()
    assert member.name not in text


def test_a_member_named_only_by_a_programme_keeps_the_account_they_had(programme: Programme) -> None:
    admin, account, member = person(Role.SYSTEM_ADMIN), person(), programme.member()
    linked = link_account(admin, member.pk, account.pk, expected=match(member.version), now=now()).member
    programme.item(responsible_id=member.pk)
    unlinked = unlink_account(admin, member.pk, expected=match(linked.version), now=now()).member
    assert (unlinked.user_id, unlinked.last_user_id) == (None, account.pk)
    with pytest.raises(AccountLinkError):
        link_account(admin, member.pk, person().pk, expected=match(unlinked.version), now=now())
