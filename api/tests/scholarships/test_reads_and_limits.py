"""Lists, counts, isolation between people, request limits, and what is left behind in the audit trail."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from django.db import connection
from django.db.models import F
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from pytest_django import Settings

from apps.identity.api import decorators
from apps.identity.api.openapi import build_openapi_spec
from apps.identity.api.routing import ENDPOINT_SPEC
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.platform.models import AuditEvent, OutboxMessage, RateLimitBucket
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.api.urls import ROUTES
from apps.scholarships.domain.enums import CycleState
from apps.scholarships.domain.rules import programme_date
from apps.scholarships.models import ScholarshipApplication, ScholarshipCycle
from apps.scholarships.services import queries
from tests.conftest import context_of, grant, register_scope, sign_in
from tests.scholarships.support import (
    REASON,
    Office,
    assignment_of,
    award_of,
    fresh,
    full_terms,
    link_graduate,
    new_graduate,
    person,
    send,
)

pytestmark = pytest.mark.django_db
STAFF_LIST = "/api/v1/scholarship-applications"
MY_LIST = "/api/v1/me/scholarship-applications"


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _keys(item)}
    return set()


# --- Lists ----------------------------------------------------------------------------------------


def test_a_list_pages_without_gaps_and_its_cursor_fits_only_itself(office: Office) -> None:
    made = [str(office.submitted(new_graduate()).pk) for _ in range(5)]
    client = sign_in(office.coordinator)
    seen, cursor = [], ""
    while True:
        page = client.get(STAFF_LIST, {"limit": "2", "cursor": cursor} if cursor else {"limit": "2"}).json()
        seen += [row["id"] for row in page["items"]]
        if not page["next_cursor"]:
            break
        cursor = page["next_cursor"]
    assert seen == made[::-1]
    for other, extra in (
        (client, {"state": "SUBMITTED"}),
        (client, {"sort": "created_at"}),
        (sign_in(office.approver), {}),
    ):
        assert other.get(STAFF_LIST, {"limit": "2", "cursor": cursor, **extra}).status_code == 400


def test_a_list_is_searched_and_filtered(office: Office) -> None:
    amina = new_graduate("Amina Wanjiru")
    app = office.submitted(amina)
    office.submitted()
    client = sign_in(office.coordinator)

    def found(**query: str) -> list[str]:
        response = client.get(STAFF_LIST, query)
        assert response.status_code == 200, response.content
        return [row["id"] for row in response.json()["items"]]

    assert found(search="wanjiru") == found(search=app.reference_code.lower()) == [str(app.pk)]
    assert found(graduate_id=str(amina.id)) == [str(app.pk)]
    assert found(search="%") == []
    assert len(found(cycle_id=str(office.cycle.pk))) == 2
    assert found(state="APPROVED") == found(cycle_id=str(uuid.uuid4())) == []
    assert client.get(STAFF_LIST, {"sort": "graduate_id"}).status_code == 400
    office.assign(app)
    assert [
        row["id"] for row in sign_in(office.reviewer).get(STAFF_LIST, {"assigned_to_me": "true"}).json()["items"]
    ] == [str(app.pk)]


def test_reading_more_rows_takes_no_more_queries(office: Office) -> None:
    def cost(client: Any, path: str) -> int:
        with CaptureQueriesContext(connection) as counter:
            assert client.get(path).status_code == 200
        return len(counter)

    staff = sign_in(office.coordinator)
    office.under_review()
    detail = f"{STAFF_LIST}/{office.under_review(new_graduate()).pk}"
    paths = (STAFF_LIST, "/api/v1/scholarship-summary", "/api/v1/scholarship-awards")
    cost(staff, STAFF_LIST)
    few = [cost(staff, path) for path in paths]
    one = cost(staff, detail)
    app = office.under_review(new_graduate())
    for _ in range(4):
        office.under_review(new_graduate())
        office.assign(app, person(Role.SCHOLARSHIP_REVIEWER))
    assert [cost(staff, path) for path in paths] == few
    assert cost(staff, f"{STAFF_LIST}/{app.pk}") == one


def test_cycles_outside_their_dates_never_crowd_out_one_that_takes_applications(office: Office) -> None:
    now = timezone.now()
    today = programme_date(now)
    day = timedelta(days=1)
    stale = [(None, today - day)] * 20 + [(today + day, today + day)] * 20
    taking = [(None, today), (today, None), (today, today)]
    coordinator = context_of(office.coordinator)
    assert coordinator is not None
    with rls_transaction(coordinator.as_system()), connection.cursor() as cursor:
        drafts = ScholarshipCycle.objects.bulk_create(
            ScholarshipCycle(
                label=f"Dated {number}",
                normalized_label=f"dated {number}",
                opens_on=opens_on,
                closes_on=closes_on,
                created_by=office.coordinator,
            )
            for number, (opens_on, closes_on) in enumerate(stale + taking)
        )
        # Only their dates are under test, so the guard that asks each for rules of its own stands aside.
        cursor.execute("SET LOCAL session_replication_role = replica")
        ScholarshipCycle.objects.filter(pk__in=[cycle.pk for cycle in drafts]).update(
            state=CycleState.OPEN.value, version=F("version") + 1
        )
        cursor.execute("SET LOCAL session_replication_role = origin")
        cycles = list(ScholarshipCycle.objects.filter(state=CycleState.OPEN.value))
    page = queries.list_portal_applications(office.graduate.user, graduate_id=None, cursor=None, limit=5, now=now)
    offered = {cycle.id for cycle in page.open_cycles}
    assert offered == {office.cycle.pk} | {cycle.pk for cycle in drafts[len(stale) :]}
    assert offered == {cycle.pk for cycle in cycles if cycle.facts.takes_applications(now)}


@pytest.mark.usefixtures("decisions_open")
def test_the_totals_count_by_the_programmes_own_calendar(office: Office) -> None:
    app = office.approved()
    terms = full_terms()
    award = office.award(app, type(terms)(date(2027, 3, 1), date(2027, 3, 31), None, "", "Stay enrolled."))
    client = sign_in(office.coordinator)
    path = f"scholarship-awards/{award.pk}/transition"
    assert send(client, "POST", path, {"action": "ACTIVATE", "reason": REASON}, version=1).status_code == 200

    def holders(moment: datetime) -> tuple[date, int]:
        summary = queries.summary(office.coordinator, now=moment)
        return summary.as_of, summary.active_holders

    assert holders(datetime(2027, 2, 28, 20, 59, 59, tzinfo=UTC)) == (date(2027, 2, 28), 0)
    assert holders(datetime(2027, 2, 28, 21, 0, tzinfo=UTC)) == (date(2027, 3, 1), 1)
    assert holders(datetime(2027, 3, 31, 21, 0, tzinfo=UTC)) == (date(2027, 4, 1), 0)
    office.submitted(new_graduate())
    office.ready(new_graduate())
    totals = client.get("/api/v1/scholarship-summary").json()
    assert (totals["in_review"], totals["decision_ready"], totals["active_incomplete_dates"]) == (1, 1, 0)
    assert totals["open_cycle"]["id"] == str(office.cycle.pk)
    assert [row["open_assignments"] for row in totals["workload"]] == [1]


# --- Who may reach what ---------------------------------------------------------------------------


def _requests(app: Any, assignment_id: uuid.UUID, award_id: uuid.UUID, office: Office) -> list[tuple[str, str, object]]:
    case, mine = f"scholarship-applications/{app.pk}", f"me/scholarship-applications/{app.pk}"
    review = {
        "recommendation": "AWARD",
        "rationale": REASON,
        "case_revision": 1,
        "expected_application_version": app.version,
    }
    decision = {
        "outcome": "APPROVED",
        "reason": REASON,
        "case_revision": 1,
        "supporting_review_id": uuid.uuid4(),
    }
    return [
        ("GET", case, None),
        ("PATCH", case, {"course_label": "BSc Law", "summary": REASON}),
        ("POST", f"{case}/transition", {"action": "WITHDRAW", "reason": REASON}),
        ("GET", f"{case}/review-assignments", None),
        ("POST", f"{case}/review-assignments", {"action": "ASSIGN", "reviewer_id": office.reviewer.pk}),
        (
            "POST",
            f"{case}/review-assignments/{assignment_id}/conflict",
            {"reason": REASON, "expected_application_version": app.version},
        ),
        ("POST", f"review-assignments/{assignment_id}/reviews", review),
        ("GET", f"{case}/decisions", None),
        ("POST", f"{case}/decisions", decision),
        ("POST", f"{case}/reconsider", {"reason": REASON, "award_action": "HOLD"}),
        ("GET", f"scholarship-awards/{award_id}", None),
        ("PATCH", f"scholarship-awards/{award_id}", {"conditions": "Other"}),
        ("POST", f"scholarship-awards/{award_id}/transition", {"action": "HOLD", "reason": REASON}),
        ("POST", "scholarship-awards", {"application_id": app.pk, "reason": REASON}),
        ("GET", mine, None),
        ("PATCH", mine, {"course_label": "BSc Law", "summary": REASON}),
        ("POST", f"{mine}/transition", {"action": "WITHDRAW", "reason": REASON}),
        ("GET", f"{mine}/award-history", None),
    ]


@pytest.mark.security_authz
@pytest.mark.usefixtures("decisions_open")
@pytest.mark.parametrize(
    "build",
    [
        lambda: person(),
        lambda: person(Role.EVENT_COORDINATOR),
        lambda: person(Role.SCHOLARSHIP_REVIEWER),
        lambda: new_graduate().user,
    ],
    ids=["no role", "another role", "unassigned reviewer", "another graduate"],
)
def test_a_stranger_reaches_nothing_of_a_case(office: Office, build: Callable[[], Any]) -> None:
    app = office.approved()
    award = office.award(app)
    app = fresh(app)
    client = sign_in(build())
    for method, path, body in _requests(app, assignment_of(app, office.reviewer).pk, award.pk, office):
        response = (
            client.get(f"/api/v1/{path}") if method == "GET" else send(client, method, path, body, version=app.version)
        )
        refusal = (response.status_code, response.json()["error"]["code"])
        assert refusal[0] in (403, 404) or refusal == (400, "active_compartment_required"), (
            method,
            path,
            response.content,
        )
        assert office.graduate.name not in response.content.decode()
    assert fresh(app).version == app.version
    assert award_of(app).version == award.version
    listed = client.get(STAFF_LIST)
    assert listed.status_code in (400, 403) or listed.json()["items"] == []


@pytest.mark.security_authz
def test_a_role_held_for_one_area_does_not_open_the_programme(office: Office) -> None:
    app = office.submitted()
    school = register_scope(ScopeType.SCHOOL, "Hilltop")
    local = person()
    grant(local, Role.SCHOLARSHIP_COORDINATOR, ScopeType.SCHOOL, scope_id=school.pk)
    client = sign_in(local)
    assert client.get(STAFF_LIST).status_code == 403
    assert client.get(f"{STAFF_LIST}/{app.pk}").status_code == 403
    assert client.get(f"{MY_LIST}?graduate_id={office.graduate.id}").status_code == 403


def test_a_graduate_page_says_nothing_about_staff_or_judgement(office: Office) -> None:
    app = office.ready()
    client = sign_in(office.graduate.user)
    page = client.get(MY_LIST).json()
    one = client.get(f"{MY_LIST}/{app.pk}").json()
    text = json.dumps([page, one])
    assert "DECISION_READY" not in text
    assert not {"reviews", "assignments", "decisions", "viewer", "updated_at", "created_by"} & (
        _keys(page) | _keys(one)
    )
    for insider in (office.coordinator, office.reviewer):
        assert str(insider.pk) not in text
        assert insider.email not in text


def test_a_preview_reads_and_never_writes(office: Office) -> None:
    app = office.apply()
    client = sign_in(office.coordinator)
    assert client.get(MY_LIST, {"graduate_id": str(office.graduate.id)}).json()["is_preview"] is True
    assert client.get(MY_LIST).json()["items"] == []
    mine = f"me/scholarship-applications/{app.pk}"
    body = {"cycle_id": office.cycle.pk, "graduate_id": office.graduate.id, "course_label": "BSc Law"}
    for method, path, payload in (
        ("POST", "me/scholarship-applications", body),
        ("PATCH", mine, {"course_label": "BSc Law", "summary": REASON}),
        ("POST", f"{mine}/transition", {"action": "SUBMIT"}),
    ):
        assert send(client, method, path, payload, version=1).status_code == 403
    assert fresh(app).version == 1


def test_only_case_staff_read_decisions(office: Office) -> None:
    app = office.under_review()
    path = f"{STAFF_LIST}/{app.pk}/decisions"
    assert sign_in(office.reviewer).get(path).status_code == 403
    assert sign_in(office.coordinator).get(path).json() == {"items": []}


# --- Limits and traces ----------------------------------------------------------------------------


def test_refused_requests_still_count_towards_the_limit(office: Office, monkeypatch: pytest.MonkeyPatch) -> None:
    client = sign_in(office.coordinator)
    monkeypatch.setattr(decorators, "check_rate_limit", _limit_of(3))
    path = f"scholarship-cycles/{uuid.uuid4()}"
    statuses = [send(client, "PATCH", path, {"label": "New"}, version=1).status_code for _ in range(4)]
    assert statuses == [404, 404, 404, 429]
    with rls_transaction(SYSTEM_CONTEXT):
        assert sorted(RateLimitBucket.objects.values_list("count", flat=True))[-1] == 3


def test_reading_award_history_counts_towards_the_graduates_limit(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = office.apply()
    client = sign_in(office.graduate.user)
    monkeypatch.setattr(decorators, "check_rate_limit", _limit_of(2))
    path = f"/api/v1/me/scholarship-applications/{app.pk}/award-history"
    assert [client.get(path).status_code for _ in range(3)] == [200, 200, 429]


def test_opening_many_cases_stops_until_a_fresh_identity_check(office: Office, settings: Settings) -> None:
    settings.SENSITIVE_READ_LIMITS = {"default": {"hour": 2, "day": 9}}
    paths = [f"{STAFF_LIST}/{office.submitted(new_graduate()).pk}" for _ in range(3)]
    client = sign_in(office.approver)
    assert [client.get(path).status_code for path in (*paths[:2], paths[0])] == [200, 200, 200]
    refused = [client.get(path) for path in (paths[2], paths[0], STAFF_LIST)]
    assert [(r.status_code, r.json()["error"]["code"]) for r in refused] == [(428, "access_budget_exceeded")] * 3


def _told_when_asked_for_more(office: Office, app: ScholarshipApplication) -> list[str]:
    body = {"action": "REQUEST_INFORMATION", "reason": REASON}
    path = f"scholarship-applications/{app.pk}/transition"
    assert send(sign_in(office.coordinator), "POST", path, body, version=app.version).status_code == 200
    with rls_transaction(SYSTEM_CONTEXT):
        waiting = OutboxMessage.objects.filter(event_type="scholarship.information_requested")
        return [row.payload["recipient_id"] for row in waiting]


def test_only_the_linked_account_hears_about_the_case(office: Office) -> None:
    app = office.submitted()
    link_graduate(person(), office.graduate.id)
    assert _told_when_asked_for_more(office, app) == [str(office.graduate.user.pk)]


@pytest.mark.parametrize(
    "closed", [{"is_active": False}, {"deactivated_at": timezone.now()}, {"recovery_pending": True}], ids=str
)
def test_no_notice_is_queued_for_a_closed_account(office: Office, closed: dict[str, Any]) -> None:
    app = office.submitted()
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=office.graduate.user.pk).update(**closed)
    assert _told_when_asked_for_more(office, app) == []


def _limit_of(limit: int) -> Callable[[str, int, int], bool]:
    return lambda key, _, window: check_rate_limit(key, limit, window)


@pytest.mark.usefixtures("decisions_open")
def test_the_audit_trail_and_notices_hold_ids_only(office: Office) -> None:
    app = office.approved()
    office.award(app)
    with rls_transaction(SYSTEM_CONTEXT):
        events = [json.dumps(event.metadata) for event in AuditEvent.objects.filter(action__startswith="scholarship.")]
        messages = list(OutboxMessage.objects.filter(event_type__startswith="scholarship."))
    assert len(events) >= 7
    private = (REASON, "BSc Nursing", office.graduate.name, "example.invalid", "passing grade")
    for text in [*events, *(json.dumps(message.payload) for message in messages)]:
        assert not any(word in text for word in private), text
    assert {frozenset(message.payload) for message in messages} == {frozenset({"application_id", "recipient_id"})}


def test_a_waiting_notice_is_not_queued_twice(office: Office) -> None:
    app = office.submitted()
    client = sign_in(office.coordinator)
    path = f"scholarship-applications/{app.pk}/transition"
    for _ in range(2):
        asked = {"action": "REQUEST_INFORMATION", "reason": REASON}
        assert send(client, "POST", path, asked, version=fresh(app).version).status_code == 200
        recorded = {"action": "RECORD_INFORMATION", "reason": REASON}
        assert send(client, "POST", path, recorded, version=fresh(app).version).status_code == 200
    with rls_transaction(SYSTEM_CONTEXT):
        assert OutboxMessage.objects.filter(event_type="scholarship.information_requested").count() == 1


# --- The document ---------------------------------------------------------------------------------


def test_every_operation_is_documented_with_what_it_needs() -> None:
    paths = build_openapi_spec()["paths"]
    operations = {
        (method.upper(), route.openapi_path): paths[route.openapi_path][method.lower()]
        for route in ROUTES
        for method in route.methods
    }
    assert (len(ROUTES), len(operations)) == (31, 44)
    cycle = "scholarship-cycles/{cycle_id}"
    first_writes = {
        "scholarship-cycles",
        "scholarship-applications",
        "me/scholarship-applications",
        "beneficiaries/{beneficiary_id}/fact-attestations",
        "portal/scholarship-applications/{application_id}/contest",
        f"{cycle}/rubrics",
    }
    without_cases = {
        "scholarship-cycles",
        cycle,
        "scholarship-summary",
        f"{cycle}/rubrics",
        f"{cycle}/rubric-amendments",
    }
    for (method, full_path), operation in operations.items():
        path = full_path.removeprefix("/api/v1/")
        headers = {item["name"] for item in operation.get("parameters", []) if item["in"] == "header"}
        if method == "GET":
            assert headers == {"X-Active-Grant-Id"}, path
            assert ("428" in operation["responses"]) is (path not in without_cases), path
            continue
        if path == f"{cycle}/rubric-preview":
            assert headers == {"X-CSRFToken", "X-Active-Grant-Id"}
        else:
            assert {"Idempotency-Key", "X-CSRFToken", "X-Active-Grant-Id"} <= headers, path
            assert ("If-Match" in headers) is (method != "POST" or path not in first_writes), path
        assert "429" in operation["responses"], path


def test_every_schema_is_named_after_the_module() -> None:
    for route in ROUTES:
        for view in route.methods.values():
            spec = getattr(view, ENDPOINT_SPEC)
            for model in filter(None, (spec.request, spec.response)):
                assert model.__name__.startswith(("Scholarship", "PortalScholarship"))
