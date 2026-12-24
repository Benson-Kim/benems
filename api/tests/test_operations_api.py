"""Imports, erasures, legal holds and account releases over HTTP."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.imports.api.urls import ROUTES as IMPORT_ROUTES
from apps.imports.domain import targets
from apps.imports.domain.rows import SchoolRow
from apps.imports.models import ImportBatch
from apps.platform.models import AuditEvent, IdempotencyRecord
from apps.retention.api.urls import ROUTES as RETENTION_ROUTES
from apps.retention.models import ErasureRequest
from tests.conftest import change_account, post, sign_in
from tests.import_targets import MemoryTarget

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz]
MakeUser = Callable[..., AppUser]
SCHOOL = {"source_key": "S-1", "name": "=Example School", "county": "Nairobi", "category": "National"}


@pytest.fixture
def schools(settings: Any, monkeypatch: pytest.MonkeyPatch) -> MemoryTarget:
    settings.IMPORT_SOURCES = ["register"]
    monkeypatch.setattr(targets, "_TARGETS", {})
    target = MemoryTarget("school", SchoolRow, {}, "name")
    targets.register_import_target(target)
    return target


def _started(client: Client, *rows: dict[str, Any]) -> str:
    created = post(client, "/api/v1/imports", {"kind": "school", "source": "register"})
    assert created.status_code == 201, created.content
    path = f"/api/v1/imports/{created.json()['id']}"
    assert post(client, f"{path}/rows", {"rows": list(rows)}).status_code == 200
    return path


def test_an_import_from_upload_to_commit(make_user: MakeUser, schools: MemoryTarget) -> None:
    steward, admin = sign_in(make_user(Role.RECORDS_STEWARD)), sign_in(make_user(Role.SYSTEM_ADMIN))
    path = _started(steward, SCHOOL, {**SCHOOL, "source_key": "S-2", "name": "Second", "category": "Village"})
    preview = post(steward, f"{path}/preview").json()
    assert preview["counts"] == {"create": 1, "invalid": 1}
    rows = steward.get(f"{path}/rows", {"action": "invalid"}).json()["items"]
    assert [(row["row_number"], row["errors"][0]["field"]) for row in rows] == [(2, "category")]
    assert post(admin, f"{path}/commit", {"preview_digest": preview["preview_digest"]}).status_code == 409
    assert post(steward, f"{path}/discard").json()["status"] == "discarded"

    path = _started(steward, SCHOOL)
    digest = {"preview_digest": post(steward, f"{path}/preview").json()["preview_digest"]}
    (row,) = admin.get(f"{path}/rows").json()["items"]
    assert (row["values"]["name"], row["cleaned_fields"]) == ("Example School", ["name"])
    assert post(steward, f"{path}/commit", digest).status_code == 403
    first = post(admin, f"{path}/commit", digest, key="commit-1")
    assert (first.status_code, first.json()["status"]) == (200, "committed")
    assert post(admin, f"{path}/commit", digest, key="commit-1").json() == first.json()
    assert len(schools.records) == 1
    assert [item["status"] for item in admin.get("/api/v1/imports").json()["items"]] == ["committed", "discarded"]


def test_uploaded_values_are_not_kept_with_the_stored_response(make_user: MakeUser, schools: MemoryTarget) -> None:
    _started(sign_in(make_user(Role.RECORDS_STEWARD)), SCHOOL)
    assert IdempotencyRecord.objects.count() == 2
    assert not any("Example School" in json.dumps(item.response_body) for item in IdempotencyRecord.objects.all())


def test_reading_import_rows_uses_the_read_budget(make_user: MakeUser, schools: MemoryTarget, settings: Any) -> None:
    settings.SENSITIVE_READ_LIMITS = {"default": {"hour": 2, "day": 2}}
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    path = _started(client, *({**SCHOOL, "source_key": f"S-{number}"} for number in range(3)))
    assert client.get(f"{path}/rows", {"limit": 2}).status_code == 200
    read = AuditEvent.objects.get(action="import.read_rows")
    assert (read.resource_id, read.metadata) == (path.rsplit("/", 1)[1], {"offset": 0, "rows": 2})
    refused = client.get(f"{path}/rows", {"offset": 2})
    assert (refused.status_code, refused.json()["error"]["code"]) == (428, "access_budget_exceeded")


@pytest.mark.parametrize(
    "rows", [[], [{"name": {"nested": 1}}], [{"name": "x" * 1001}], [{"name": "a\x00b"}], [{"a": 1}] * 201]
)
def test_malformed_rows_are_refused(make_user: MakeUser, schools: MemoryTarget, rows: list[Any]) -> None:
    client = sign_in(make_user(Role.RECORDS_STEWARD))
    path = _started(client, SCHOOL)
    assert post(client, f"{path}/rows", {"rows": rows}).status_code == 400
    assert ImportBatch.objects.get().row_count == 1


def _calls() -> list[tuple[str, str]]:
    routes = (*IMPORT_ROUTES, *RETENTION_ROUTES)
    return [(method, route.openapi_path) for route in routes for method in sorted(route.methods)]


@pytest.mark.parametrize(("method", "path"), _calls())
def test_every_endpoint_refuses_visitors_and_people_without_the_role(
    make_user: MakeUser, method: str, path: str
) -> None:
    concrete = re.sub(r"\{\w+\}", str(uuid.uuid4()), path)
    headers = {"Idempotency-Key": "k"}
    call: Any = {"path": concrete, "content_type": "application/json", "headers": headers}
    assert Client().generic(method, **call).status_code == 401
    assert sign_in(make_user(Role.SCHOOL_LIAISON)).generic(method, **call).status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/imports/{id}/commit",
        "/api/v1/erasures",
        "/api/v1/erasures/{id}/approve",
        "/api/v1/erasures/{id}/reject",
        "/api/v1/legal-holds",
        "/api/v1/legal-holds/{id}/release",
        "/api/v1/account-releases",
        "/api/v1/account-releases/{id}/approve",
        "/api/v1/account-releases/{id}/reject",
    ],
)
def test_consequential_actions_need_a_recent_check(make_user: MakeUser, path: str) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN), step_up=False)
    refused = post(client, path.format(id=uuid.uuid4()))
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "step_up_required")


def test_an_erasure_is_only_approved_here_and_a_hold_stops_it(make_user: MakeUser) -> None:
    steward, admin = sign_in(make_user(Role.RECORDS_STEWARD)), sign_in(make_user(Role.SYSTEM_ADMIN))
    person = make_user()
    change_account(person, is_active=False)
    subject = {"subject_kind": "user", "subject_id": str(person.pk), "reason": "Asked in writing"}
    erasure = post(steward, "/api/v1/erasures", subject)
    assert (erasure.status_code, erasure.json()["status"]) == (201, "requested")
    assert post(steward, "/api/v1/erasures", subject).status_code == 409
    approve = f"/api/v1/erasures/{erasure.json()['id']}/approve"
    assert post(steward, approve).status_code == 403
    hold = post(steward, "/api/v1/legal-holds", subject).json()
    assert post(admin, approve).status_code == 409
    assert post(admin, f"/api/v1/legal-holds/{hold['id']}/release").json()["released_at"]
    assert post(admin, approve).json()["status"] == "approved"
    assert ErasureRequest.objects.get().control_id is None
    assert [item["status"] for item in steward.get("/api/v1/erasures").json()["items"]] == ["approved"]
    assert len(steward.get("/api/v1/legal-holds").json()["items"]) == 1


def test_two_custodians_reopen_an_account(make_user: MakeUser) -> None:
    first, second = (sign_in(make_user(Role.SYSTEM_ADMIN)) for _ in range(2))
    person = make_user()
    body = {"user_id": str(person.pk), "reason": "Checked by phone"}
    assert post(first, "/api/v1/account-releases", body).status_code == 409
    change_account(person, recovery_pending=True)
    release = post(first, "/api/v1/account-releases", body).json()
    approve = f"/api/v1/account-releases/{release['id']}/approve"
    assert post(first, approve).status_code == 403
    assert post(second, approve).json()["status"] == "approved"
    person.refresh_from_db()
    assert not person.recovery_pending
    assert [item["status"] for item in first.get("/api/v1/account-releases").json()["items"]] == ["approved"]


def test_unknown_records_are_not_found(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN))
    missing = uuid.uuid4()
    person = {"subject_kind": "user", "subject_id": str(missing), "reason": "Asked"}
    assert client.get(f"/api/v1/imports/{missing}").status_code == 404
    assert post(client, "/api/v1/erasures", person).status_code == 404
    assert post(client, "/api/v1/legal-holds", person).status_code == 404
    assert post(client, f"/api/v1/legal-holds/{missing}/release").status_code == 404
    assert post(client, f"/api/v1/erasures/{missing}/approve").status_code == 404
    assert post(client, f"/api/v1/account-releases/{missing}/approve").status_code == 404
