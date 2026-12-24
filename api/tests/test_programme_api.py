"""The team, mission and finance endpoints over HTTP."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable, Iterator
from datetime import timedelta
from typing import Any

import pytest
from django.test import Client
from django.urls import resolve
from django.utils import timezone

from apps.beneficiaries.api import urls as beneficiary_urls
from apps.documents.api import urls as document_urls
from apps.education.api import urls as education_urls
from apps.exports.api import urls as export_urls
from apps.finance.models import MissionAllocation
from apps.identity.api import decorators
from apps.identity.api import urls as identity_urls
from apps.identity.api.openapi import build_openapi_spec
from apps.identity.api.routing import ENDPOINT_SPEC, EndpointSpec, Route
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, UserSession
from apps.imports.api import urls as imports_urls
from apps.messaging.api import urls as messaging_urls
from apps.platform.domain.errors import AuthRequiredError, RateLimitError
from apps.platform.models import IdempotencyRecord
from apps.platform.services.personal_data import ERASED_TEXT, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import SensitiveRead, register_sensitive_read_guard
from apps.publications.api import urls as publication_urls
from apps.retention.api import urls as retention_urls
from apps.schools.api import urls as school_urls
from apps.teams.models import TeamMember
from config.routes import api_routes
from tests.conftest import grant, sign_in
from tests.programme import (
    as_person,
    funded_mission,
    make_draft,
    make_event,
    member,
    new_user,
    scoped_user,
    soon,
    without_triggers,
)

pytestmark = pytest.mark.django_db

API = "/api/v1"
TAGS = {"team", "tasks", "events", "missions", "retreats", "finance"}


def _endpoints(routes: Iterable[Route]) -> Iterator[tuple[Route, str, EndpointSpec]]:
    for route in routes:
        for method, view in route.methods.items():
            yield route, method, getattr(view, ENDPOINT_SPEC)


ENDPOINTS = [item for item in _endpoints(api_routes()) if item[2].tag in TAGS]
# Another test repeats every change to these.
RECORD_ROUTES = (
    *school_urls.ROUTES,
    *beneficiary_urls.ROUTES,
    *education_urls.ROUTES,
    *messaging_urls.ROUTES,
)
RECORD_ENDPOINTS = list(_endpoints(RECORD_ROUTES))
CHANGES = [item for item in ENDPOINTS if item[1] != "GET"]


def _name(item: object) -> str:
    return item.operation_id if isinstance(item, EndpointSpec) else ""


def _url(route: Route) -> str:
    return re.sub(r"\{[a-z_]+\}", str(uuid.uuid4()), route.openapi_path)


def send(
    client: Client, method: str, path: str, body: object | None = None, *, version: int | None = None, key: str = ""
) -> Any:
    headers = {"Idempotency-Key": key or uuid.uuid4().hex}
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    url = path if path.startswith("/") else f"{API}/{path}"
    return client.generic(
        method, url, data=json.dumps(body or {}, default=str), content_type="application/json", headers=headers
    )


def test_every_domain_has_endpoints() -> None:
    assert {spec.tag for _, _, spec in ENDPOINTS} == TAGS


def test_no_endpoint_escapes_the_shared_checks() -> None:
    """Accounts, imports, retention and files name each check on every endpoint; a new domain has to join these."""
    files = (*document_urls.ROUTES, *export_urls.ROUTES, *publication_urls.ROUTES)
    own_checks = (*identity_urls.ROUTES, *imports_urls.ROUTES, *retention_urls.ROUTES, *files, *RECORD_ROUTES)
    elsewhere = {getattr(view, ENDPOINT_SPEC).tag for route in own_checks for view in route.methods.values()}
    every = {getattr(view, ENDPOINT_SPEC).tag for route in api_routes() for view in route.methods.values()}
    assert every - elsewhere == TAGS
    assert sum(spec.tag in {"events", "retreats"} for _, _, spec in ENDPOINTS) == 17


@pytest.mark.security_authz
@pytest.mark.parametrize(("route", "method", "spec"), [*ENDPOINTS, *RECORD_ENDPOINTS], ids=_name)
def test_nothing_answers_without_an_account_or_a_role(route: Route, method: str, spec: EndpointSpec) -> None:
    assert send(Client(), method, _url(route), version=1).status_code == 401
    # Anyone may be on a task, so its endpoints read the request before the task decides.
    body = {"command": "START"} if spec.operation_id == "moveTask" else {}
    response = send(sign_in(new_user()), method, _url(route), body, version=1)
    assert response.status_code == 403, response.content


@pytest.mark.parametrize(("route", "method", "spec"), CHANGES, ids=_name)
def test_every_change_wants_a_key_and_every_edit_a_version(route: Route, method: str, spec: EndpointSpec) -> None:
    admin = sign_in(new_user(Role.SYSTEM_ADMIN))
    creates = route.openapi_path.rsplit("/", 1)[-1] in {
        "team-members", "tasks", "events",
        "missions", "retreat-days", "sessions", "facilitators", "fund-pools", "budget-lines", "allocations",
    } and method == "POST"  # fmt: skip
    response = send(admin, method, _url(route))
    assert (response.status_code == 428) == (not creates), response.content
    if method != "DELETE":
        without_key = admin.generic(
            method, _url(route), data="{}", content_type="application/json", headers={"If-Match": '"1"'}
        )
        assert without_key.status_code == 400
        assert without_key.json()["error"]["details"] == {"header": "Idempotency-Key"}


STEP_UP = {
    "deleteTeamMember", "linkTeamMemberAccount", "createFundPool", "adjustFundPool", "fundBudgetLine",
    "approveAllocation", "payAllocation", "reverseAllocation",
}  # fmt: skip


@pytest.mark.security_authz
@pytest.mark.parametrize(("route", "method", "spec"), CHANGES, ids=_name)
def test_money_and_decisions_want_a_recent_check(route: Route, method: str, spec: EndpointSpec) -> None:
    admin = new_user(Role.SYSTEM_ADMIN)
    client = sign_in(admin)
    UserSession.objects.filter(user=admin).update(mfa_verified_at=timezone.now() - timedelta(days=1))
    response = send(client, method, _url(route), version=1)
    asked = response.status_code == 403 and "step" in response.json()["error"]["code"]
    assert asked == (spec.operation_id in STEP_UP), response.content


def test_a_team_member_and_a_task_over_http() -> None:
    client = sign_in(new_user(Role.SYSTEM_ADMIN))
    created = send(client, "POST", "team-members", {"name": "Achieng"})
    assert (created.status_code, created["ETag"]) == (201, '"1"')
    path = f"team-members/{created.json()['id']}"
    dated = send(client, "PATCH", path, {"active_until": "2030-01-31"}, version=1)
    assert (dated.json()["name"], dated.json()["active_until"], dated["ETag"]) == ("Achieng", "2030-01-31", '"2"')
    assert send(client, "PATCH", path, {"active_until": None}, version=2).json()["active_until"] is None
    for wrong in ({"name": None}, {}, {"archived_at": None}, {"name": ""}):
        assert send(client, "PATCH", path, wrong, version=3).status_code == 400
    assert send(client, "PATCH", path, {"name": "Late"}, version=1).status_code == 412

    task = send(client, "POST", "tasks", {"title": "Book the hall", "owner_id": created.json()["id"]}).json()
    moved = send(client, "POST", f"tasks/{task['id']}/transitions", {"command": "START"}, version=1)
    assert (moved.status_code, moved.json()["state"]) == (200, "IN_PROGRESS")
    history = client.get(f"{API}/tasks/{task['id']}/history", {"limit": 1}).json()
    assert len(history["items"]) == 1
    rest = client.get(f"{API}/tasks/{task['id']}/history", {"cursor": history["next_cursor"]}).json()
    assert ([item["kind"] for item in rest["items"]], rest["next_cursor"]) == (["TRANSITION"], None)
    assert client.get(f"{API}/tasks", {"state": "TODO"}).json()["items"] == []

    archived = send(client, "POST", f"{path}/archive", {"reason": "Left the team"}, version=3)
    assert archived.json()["archived_at"]
    assert client.get(f"{API}/team-members").json()["items"] == []
    assert send(client, "DELETE", path, version=4).status_code == 409


def test_a_retreat_and_an_opaque_clash_over_http() -> None:
    client = sign_in(new_user(Role.SYSTEM_ADMIN))
    person, start = member(), soon()
    sessions = []
    for title in ("Youth retreat", "Hidden retreat"):
        event = send(client, "POST", "events", {"type": "RETREAT", "title": title, "timezone": "Africa/Nairobi"})
        assert event.status_code == 201, event.content
        day = send(client, "POST", f"events/{event.json()['id']}/retreat-days", {"day_number": 1}).json()
        body = {"title": "Opening", "starts_at": start, "ends_at": start + timedelta(hours=1)}
        sessions.append(send(client, "POST", f"retreat-days/{day['id']}/sessions", body).json()["id"])
    body = {"facilitator_id": person.pk}
    first = send(client, "POST", f"retreat-sessions/{sessions[1]}/facilitators", body)
    assert first.status_code == 201
    clash = send(client, "POST", f"retreat-sessions/{sessions[0]}/facilitators", body)
    assert clash.status_code == 409
    error = clash.json()["error"]
    assert error["code"] == "RESOURCE_CONFLICT"
    for secret in ("Hidden", sessions[1], str(person.pk), first.json()["id"]):
        assert secret not in clash.content.decode()
    released = send(client, "POST", f"facilitator-assignments/{first.json()['id']}/release", version=1)
    assert released.json()["status"] == "RELEASED"
    assert send(client, "POST", f"retreat-sessions/{sessions[0]}/facilitators", body).status_code == 201
    far = {"title": "Far", "starts_at": "9999-12-31T22:00:00-12:00", "ends_at": "9999-12-31T23:59:59-12:00"}
    assert send(client, "PATCH", f"retreat-sessions/{sessions[0]}", far, version=1).status_code == 400
    bad = {"type": "RETREAT", "title": "X", "timezone": "Mars/Base"}
    assert send(client, "POST", "events", bad).status_code == 400


def test_money_over_http_and_a_retried_payment() -> None:
    m = funded_mission()
    author, approver, admin = sign_in(m.first), sign_in(m.second), sign_in(m.admin)
    body = {
        "budget_line_id": m.line.pk,
        "amount_minor": 25_000,
        "purpose": "Water tanks",
        "support_kind": "SUPPORT",
        "recipient_kind": "NEED",
        "need": "Clean water",
        "people_count": 40,
    }
    refusals: tuple[dict[str, object], ...] = (
        {"amount_minor": 250.5},
        {"amount_minor": "25000"},
        {"amount_minor": 0},
        {"contributor_user_ids": []},
        {"currency": "USD"},
    )
    for wrong in refusals:
        assert send(author, "POST", f"events/{m.mission.pk}/allocations", {**body, **wrong}).status_code == 400
    draft = send(author, "POST", f"events/{m.mission.pk}/allocations", body)
    assert draft.status_code == 201, draft.content
    assert draft.json()["contributor_user_ids"] == [str(m.first.pk)]
    path = f"allocations/{draft.json()['id']}"
    refused = send(author, "POST", f"{path}/approve", version=1)
    assert (refused.status_code, refused.json()["error"]["details"]["policy_id"].rsplit(":")[-1]) == (
        403,
        "separation-of-duties",
    )
    assert send(approver, "POST", f"{path}/approve", version=1).json()["status"] == "APPROVED"
    first = send(approver, "POST", f"{path}/pay", version=2, key="pay-once")
    again = send(approver, "POST", f"{path}/pay", version=2, key="pay-once")
    assert first.status_code == again.status_code == 200
    assert first.json() == again.json()
    assert send(approver, "POST", f"{path}/pay", version=2, key="another").status_code == 412
    assert send(approver, "POST", f"{path}/pay", version=3, key="a-third").status_code == 409
    pool = admin.get(f"{API}/fund-pools/{m.pool.pk}").json()
    assert (pool["spent_minor"], pool["reserved_minor"], pool["available_minor"]) == (25_000, 0, 75_000)
    assert pool["matches_ledger"] is True
    movements = admin.get(f"{API}/fund-pools/{m.pool.pk}/movements").json()["items"]
    assert [item["kind"] for item in movements] == ["SPEND", "RESERVE", "DEPOSIT"]
    assert approver.get(f"{API}/fund-pools").status_code == 403


def test_only_answers_that_carry_a_version_promise_an_etag() -> None:
    paths = build_openapi_spec()["paths"]
    for route, method, spec in ENDPOINTS:
        operation = paths[route.openapi_path][method.lower()]
        promised = "ETag" in operation["responses"][str(spec.status)].get("headers", {})
        fields = spec.response.model_fields if spec.response is not None else {}
        assert promised == ("version" in fields), spec.operation_id


@pytest.mark.parametrize("wrong", ["40", 40.0, True])
def test_counts_are_whole_numbers(wrong: object) -> None:
    m = funded_mission()
    client = sign_in(m.first)
    body = {
        "budget_line_id": m.line.pk,
        "amount_minor": 1,
        "purpose": "Water tanks",
        "support_kind": "SUPPORT",
        "recipient_kind": "NEED",
        "need": "Clean water",
        "people_count": wrong,
    }
    assert send(client, "POST", f"events/{m.mission.pk}/allocations", body).status_code == 400
    admin = sign_in(m.admin)
    day = {"day_number": "1" if wrong == "40" else 1.0 if wrong == 40.0 else True}
    assert send(admin, "POST", f"events/{m.mission.pk}/retreat-days", day).status_code == 400


def test_a_local_time_without_a_zone_is_refused() -> None:
    client = sign_in(new_user(Role.SYSTEM_ADMIN))
    body = {"type": "RETREAT", "title": "Unzoned", "local_time": "09:00:00"}
    assert send(client, "POST", "events", body).status_code == 400
    event = send(client, "POST", "events", {**body, "timezone": "Africa/Nairobi"}).json()
    assert send(client, "PATCH", f"events/{event['id']}", {"timezone": ""}, version=1).status_code == 400


def test_a_retry_repeats_the_answer_with_its_etag() -> None:
    client = sign_in(new_user(Role.SYSTEM_ADMIN))
    first = send(client, "POST", "team-members", {"name": "Achieng"}, key="add")
    again = send(client, "POST", "team-members", {"name": "Achieng"}, key="add")
    assert (again.status_code, again.json(), again["ETag"]) == (201, first.json(), first["ETag"])
    assert again["Idempotent-Replayed"] == "true"
    assert "Idempotent-Replayed" not in first


@pytest.mark.security_authz
def test_a_retry_after_an_erasure_shows_the_erased_record_and_changes_nothing() -> None:
    client, account = sign_in(new_user(Role.SYSTEM_ADMIN)), new_user()
    created = send(client, "POST", "team-members", {"name": "Achieng"}, key="create").json()
    profile = TeamMember.objects.get(pk=created["id"])
    path, body = f"team-members/{profile.pk}/account", {"user_id": str(account.pk)}
    assert send(client, "PUT", path, body, version=1, key="link").status_code == 200
    subject = registry.load_subject("user", account.pk)
    assert subject is not None
    with rls_transaction(SYSTEM_CONTEXT):
        registry.erase(subject)
    profile.refresh_from_db()
    for again, status in (
        (send(client, "POST", "team-members", {"name": "Achieng"}, key="create"), 201),
        (send(client, "PUT", path, body, version=1, key="link"), 200),
    ):
        assert (again.status_code, again.json()["name"]) == (status, ERASED_TEXT)
        assert "Achieng" not in again.content.decode()
    version = profile.version
    profile.refresh_from_db()
    assert (profile.version, profile.user_id) == (version, account.pk)


@pytest.mark.security_authz
def test_a_request_that_loses_to_its_twin_answers_like_a_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    client = sign_in(new_user(Role.SYSTEM_ADMIN))
    first = send(client, "POST", "team-members", {"name": "Achieng"}, key="add")
    monkeypatch.setattr(decorators, "lookup_idempotency", lambda **_: None)
    second = send(client, "POST", "team-members", {"name": "Achieng"}, key="add")
    assert (second.status_code, second.json(), second["ETag"]) == (201, first.json(), first["ETag"])
    with rls_transaction(SYSTEM_CONTEXT):
        assert TeamMember.objects.filter(name="Achieng").count() == 1

    # The account is closed after the change is undone and before the record is read again.
    checks = iter([None, AuthRequiredError()])

    def closed_on_the_second_check(_: AppUser) -> None:
        if error := next(checks):
            raise error

    monkeypatch.setattr(decorators, "confirm_actor", closed_on_the_second_check)
    refused = send(client, "POST", "team-members", {"name": "Achieng"}, key="add")
    assert refused.status_code == 401, refused.content
    assert first.json()["id"] not in refused.content.decode()


def test_every_change_can_be_retried() -> None:
    """Goes through every change that answers with a record, sends each one twice with the same key, and expects
    the same record both times. An endpoint added later has to join."""
    drafter, approver = new_user(Role.SYSTEM_ADMIN), new_user(Role.SYSTEM_ADMIN)
    first, second = sign_in(drafter), sign_in(approver)
    names = {(route.name, method): spec.operation_id for route, method, spec in CHANGES if spec.response is not None}
    done = set()

    def twice(method: str, path: str, body: object = None, version: int | None = None, client: Client = first) -> Any:
        key = uuid.uuid4().hex
        answers = [send(client, method, path, body, version=version, key=key) for _ in range(2)]
        assert answers[0].status_code in {200, 201}, (path, answers[0].content)
        original, repeat = ((answer.status_code, answer.json(), answer["ETag"]) for answer in answers)
        assert original == repeat, path
        assert answers[1].headers.get("Idempotent-Replayed") == "true", path
        done.add(names[resolve(f"{API}/{path}").url_name or "", method])
        return answers[0].json()

    person = f"team-members/{twice('POST', 'team-members', {'name': 'Achieng'})['id']}"
    twice("PATCH", person, {"name": "Atieno"}, 1)
    twice("PUT", f"{person}/account", {"user_id": new_user().pk}, 2)
    twice("POST", f"{person}/archive", {"reason": "Left the team"}, 3)
    owner = twice("POST", f"{person}/restore", None, 4)["id"]
    task = f"tasks/{twice('POST', 'tasks', {'title': 'Pack', 'owner_id': owner})['id']}"
    twice("PATCH", task, {"title": "Pack tents"}, 1)
    twice("POST", f"{task}/transitions", {"command": "START"}, 2)

    zone = {"timezone": "Africa/Nairobi"}
    event = f"events/{twice('POST', 'events', {'type': 'RETREAT', 'title': 'Youth retreat', **zone})['id']}"
    twice("PATCH", event, {"venue": "Hall"}, 1)
    twice("POST", f"{event}/archive", {"reason": "Postponed"}, 2)
    twice("POST", f"{event}/restore", None, 3)
    day = f"retreat-days/{twice('POST', f'{event}/retreat-days', {'day_number': 1})['id']}"
    twice("PATCH", day, {"venue": "Chapel"}, 1)
    times = {"starts_at": soon(), "ends_at": soon() + timedelta(hours=1)}
    session = f"retreat-sessions/{twice('POST', f'{day}/sessions', {'title': 'Opening', **times})['id']}"
    twice("PATCH", session, {"objective": "Welcome"}, 1)
    guide = twice("POST", f"{session}/facilitators", {"facilitator_id": owner})["id"]
    twice("POST", f"facilitator-assignments/{guide}/release", None, 1)

    trip = twice("POST", "missions", {"title": "Water mission", "occurrence_code": "W-2030", **zone})["id"]
    twice("PATCH", f"missions/{trip}", {"cycle_label": "Spring"}, 1)
    pool = twice("POST", "fund-pools", {"name": "General", "currency": "KES"})["id"]
    twice("PATCH", f"fund-pools/{pool}", {"name": "Main"}, 1)
    deposit = {"kind": "DEPOSIT", "amount_minor": 1000, "reason": "Donation"}
    assert twice("POST", f"fund-pools/{pool}/adjustments", deposit, 2)["pool_balance_minor"] == 1000
    plan = {"currency": "KES", "category": "OTHER", "description": "Tanks", "planned_minor": 500}
    line = twice("POST", f"events/{trip}/budget-lines", plan)["id"]
    twice("PATCH", f"budget-lines/{line}", {"planned_minor": 600}, 1)
    twice("POST", f"budget-lines/{line}/funding", {"fund_pool_id": pool}, 2)
    terms = {
        "budget_line_id": line, "amount_minor": 100, "purpose": "Water tanks", "support_kind": "SUPPORT",
        "recipient_kind": "NEED", "need": "Clean water", "people_count": 40,
    }  # fmt: skip
    paid = f"allocations/{twice('POST', f'events/{trip}/allocations', terms)['id']}"
    twice("PATCH", paid, {"amount_minor": 200}, 1)
    twice("POST", f"{paid}/approve", None, 2, second)
    twice("POST", f"{paid}/pay", None, 3, second)
    twice("POST", f"{paid}/reverse", {"reason": "Wrong supplier"}, 4, second)
    unused = send(first, "POST", f"events/{trip}/allocations", terms).json()["id"]
    twice("POST", f"allocations/{unused}/discard", {"reason": "Not needed"}, 1)
    assert done == set(names.values())
    with rls_transaction(SYSTEM_CONTEXT):
        kept = list(IdempotencyRecord.objects.values_list("response_body", flat=True))
    assert len(kept) > len(done)
    assert all(set(body) == {"id"} for body in kept), kept


@pytest.mark.security_authz
def test_a_retry_shows_nothing_the_person_may_no_longer_see() -> None:
    admin = new_user(Role.SYSTEM_ADMIN)
    here, there = make_event(admin), make_event(admin)
    helper = scoped_user(Role.MISSION_TEAM_MEMBER, here.pk)
    grant(helper, Role.MISSION_TEAM_MEMBER, ScopeType.EVENT, scope_id=there.pk)
    lead = scoped_user(Role.EVENT_COORDINATOR, here.pk)
    grant(lead, Role.EVENT_COORDINATOR, ScopeType.EVENT, scope_id=there.pk)
    task = send(
        sign_in(admin), "POST", "tasks", {"title": "Pack", "owner_id": member(user=helper).pk, "event_id": here.pk}
    ).json()
    moving, editing = sign_in(helper), sign_in(lead)
    move = f"tasks/{task['id']}/transitions"
    event = f"events/{here.pk}"
    assert send(moving, "POST", move, {"command": "START"}, version=1, key="move").status_code == 200
    assert send(editing, "PATCH", event, {"venue": "Hall"}, version=1, key="edit").status_code == 200
    # The grant on this event ends while the one on the other event keeps the role and the session alive.
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(scope_id=here.pk).update(revoked_at=timezone.now())
    for answer in (
        send(moving, "POST", move, {"command": "START"}, version=1, key="move"),
        send(editing, "PATCH", event, {"venue": "Hall"}, version=1, key="edit"),
    ):
        assert answer.status_code == 404, answer.content
        assert "Pack" not in answer.content.decode()


def test_reading_people_counts_as_a_sensitive_read() -> None:
    """Profiles always do; an allocation does when it names a student."""
    m = funded_mission()
    client, person = sign_in(m.admin), member()
    draft = make_draft(m.first, m.line)
    student = make_draft(m.first, m.line)
    with as_person(m.admin), without_triggers():
        MissionAllocation.objects.filter(pk=student.pk).update(
            recipient_kind="BENEFICIARY", beneficiary_id=uuid.uuid4(), need="", people_count=None
        )
    reads: list[SensitiveRead] = []
    previous = register_sensitive_read_guard(reads.append)
    try:
        for path in (
            f"team-members/{person.pk}",
            "team-members",
            f"allocations/{draft.pk}",
            f"allocations/{student.pk}",
            f"events/{m.mission.pk}/allocations",
        ):
            assert client.get(f"{API}/{path}").status_code == 200
    finally:
        register_sensitive_read_guard(previous)
    assert [(read.actor_id, read.resource_type, read.record_ids) for read in reads] == [
        (m.admin.pk, "team_member", (str(person.pk),)),
        (m.admin.pk, "team_member", (str(person.pk),)),
        (m.admin.pk, "allocation", (str(student.pk),)),
        (m.admin.pk, "allocation", (str(student.pk),)),
    ]


@pytest.mark.security_authz
def test_a_retry_counts_as_a_read_and_may_be_refused() -> None:
    m = funded_mission()
    client, person, draft = sign_in(m.admin), member(), make_draft(m.first, m.line)
    with as_person(m.admin), without_triggers():
        MissionAllocation.objects.filter(pk=draft.pk).update(
            recipient_kind="BENEFICIARY", beneficiary_id=uuid.uuid4(), need="", people_count=None
        )
    renamed = f"team-members/{person.pk}", {"name": "Atieno"}
    closed = f"allocations/{draft.pk}/discard", {"reason": "Not needed"}
    assert send(client, "PATCH", *renamed, version=1, key="once").status_code == 200
    assert send(client, "POST", *closed, version=1, key="once").status_code == 200
    reads: list[SensitiveRead] = []

    def refuse(read: SensitiveRead) -> None:
        reads.append(read)
        raise RateLimitError("Too many records.")

    previous = register_sensitive_read_guard(refuse)
    try:
        again = [
            send(client, "PATCH", *renamed, version=1, key="once"),
            send(client, "POST", *closed, version=1, key="once"),
        ]
    finally:
        register_sensitive_read_guard(previous)
    assert [answer.status_code for answer in again] == [429, 429]
    assert "Atieno" not in again[0].content.decode()
    assert [(read.resource_type, read.record_ids) for read in reads] == [
        ("team_member", (str(person.pk),)),
        ("allocation", (str(draft.pk),)),
    ]


@pytest.mark.security_authz
def test_a_change_that_shows_a_person_counts_as_a_read_and_may_be_refused() -> None:
    m = funded_mission()
    client, approver = sign_in(m.admin), sign_in(m.second)
    person, archived = member(), member()
    with as_person(m.admin):
        TeamMember.objects.filter(pk=archived.pk).update(
            archived_at=timezone.now(), archived_by=m.admin, archive_reason="Left"
        )
    draft, plain = make_draft(m.first, m.line), make_draft(m.first, m.line)
    with as_person(m.admin), without_triggers():
        MissionAllocation.objects.filter(pk=draft.pk).update(
            recipient_kind="BENEFICIARY", beneficiary_id=uuid.uuid4(), need="", people_count=None
        )
    profile, student = f"team-members/{person.pk}", f"allocations/{draft.pk}"
    changes: list[tuple[Client, str, str, object]] = [
        (client, "PATCH", profile, {"active_until": None}),
        (client, "PUT", f"{profile}/account", {"user_id": None}),
        (client, "POST", f"{profile}/archive", {"reason": "Left the team"}),
        (client, "POST", f"team-members/{archived.pk}/restore", None),
        (client, "PATCH", student, {"purpose": draft.purpose}),
        (approver, "POST", f"{student}/approve", None),
        (client, "POST", f"{student}/discard", {"reason": "Not needed"}),
    ]
    reads: list[tuple[str, str]] = []

    def refuse(read: SensitiveRead) -> None:
        reads.append((read.resource_type, read.record_ids[0]))
        raise RateLimitError("Too many records.")

    previous = register_sensitive_read_guard(refuse)
    try:
        for who, method, path, body in changes:
            assert send(who, method, path, body, version=1).status_code == 429, path
        reason = {"reason": "Not needed"}
        assert send(client, "POST", f"allocations/{plain.pk}/discard", reason, version=1).status_code == 200
    finally:
        register_sensitive_read_guard(previous)
    profiles = [("team_member", str(person.pk))] * 3 + [("team_member", str(archived.pk))]
    assert reads == profiles + [("allocation", str(draft.pk))] * 3
    for record in (person, archived, draft):
        record.refresh_from_db()
        assert record.version == 1


def test_an_account_is_linked_over_http() -> None:
    client, account, profile = sign_in(new_user(Role.SYSTEM_ADMIN)), new_user(), member()
    path = f"team-members/{profile.pk}"
    assert send(client, "PATCH", path, {"user_id": account.pk}, version=1).status_code == 400
    assert send(client, "PUT", f"{path}/account", {}, version=1).status_code == 400
    linked = send(client, "PUT", f"{path}/account", {"user_id": account.pk}, version=1)
    assert (linked.json()["user_id"], linked["ETag"]) == (str(account.pk), '"2"')


def test_lists_are_paged() -> None:
    client = sign_in(new_user(Role.SYSTEM_ADMIN))
    names = {member().name for _ in range(5)}
    seen: list[str] = []
    query = {"limit": "2"}
    while True:
        page = client.get(f"{API}/team-members", query).json()
        seen += [item["name"] for item in page["items"]]
        if not page["next_cursor"]:
            break
        query["cursor"] = page["next_cursor"]
    assert (len(seen), set(seen)) == (5, names)
