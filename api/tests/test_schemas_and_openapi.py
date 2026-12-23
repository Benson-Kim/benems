from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.test import Client
from openapi_spec_validator import validate
from pydantic import BaseModel, ValidationError

from apps.identity.api import schemas
from apps.identity.api.openapi import build_openapi_spec
from apps.identity.management.commands.export_openapi import render_openapi
from config.routes import api_routes

COMMITTED = Path(settings.BASE_DIR) / "openapi" / "benems.openapi.json"
FORBIDDEN_FIELDS = ("is_superuser", "is_staff", "role", "authorization_revision", "approved_by", "id")

VALID_BODIES: dict[type[BaseModel], dict[str, Any]] = {
    schemas.InvitationCreate: {
        "email": "new@example.invalid",
        "intended_role": "Records steward",
        "scope_type": "ORGANIZATION",
        "reason": "Joining the records team",
    },
    schemas.InvitationAccept: {"token": "t" * 43, "password": "long enough password"},
    schemas.GrantCreate: {
        "user_id": str(uuid.uuid4()),
        "role": "Records steward",
        "scope_type": "ORGANIZATION",
        "reason": "Covering for leave",
    },
    schemas.RevokeRequest: {"reason": "Left the team"},
    schemas.RecoveryCreate: {"user_id": str(uuid.uuid4()), "reason": "Lost phone"},
    schemas.EmptyRequest: {},
}


@pytest.mark.parametrize("model", list(VALID_BODIES))
def test_valid_bodies_parse(model: type[BaseModel]) -> None:
    model.model_validate(VALID_BODIES[model])


@pytest.mark.parametrize(
    ("model", "field"),
    [(model, field) for model in VALID_BODIES for field in FORBIDDEN_FIELDS if field not in model.model_fields],
)
def test_unknown_and_server_owned_fields_are_refused(model: type[BaseModel], field: str) -> None:
    with pytest.raises(ValidationError) as raised:
        model.model_validate({**VALID_BODIES[model], field: True})
    assert raised.value.errors()[0]["type"] == "extra_forbidden"


def test_invitation_role_must_be_a_known_role() -> None:
    with pytest.raises(ValidationError):
        schemas.InvitationCreate.model_validate({**VALID_BODIES[schemas.InvitationCreate], "intended_role": "Owner"})


def test_grant_valid_until_must_carry_a_timezone() -> None:
    with pytest.raises(ValidationError):
        schemas.GrantCreate.model_validate({**VALID_BODIES[schemas.GrantCreate], "valid_until": "2030-01-01T00:00:00"})


def test_page_size_is_capped() -> None:
    with pytest.raises(ValidationError):
        schemas.PageQuery.model_validate({"limit": 101})


def test_page_offset_is_bounded() -> None:
    with pytest.raises(ValidationError):
        schemas.PageQuery.model_validate({"offset": "9223372036854775808"})


def test_text_with_a_nul_character_is_refused() -> None:
    with pytest.raises(ValidationError, match="control or invisible"):
        schemas.InvitationAccept.model_validate({"token": "t" * 43, "password": "x" * 16, "display_name": "a\x00b"})


@pytest.mark.django_db
def test_an_oversized_body_is_refused_before_it_is_read() -> None:
    response = Client().post(
        "/api/v1/invitations/accept",
        data=b"{}",
        content_type="application/json",
        headers={"Content-Length": str(10 * 1024 * 1024)},
    )
    assert response.status_code == 400
    assert response.json()["error"]["message"] == "The request body is too large."


def test_built_document_is_valid_openapi_3_1() -> None:
    spec = build_openapi_spec()
    assert spec["openapi"] == "3.1.0"
    validate(spec)


def test_committed_document_matches_a_fresh_build() -> None:
    committed = COMMITTED.read_text(encoding="utf-8")
    assert committed == render_openapi(), "Run: uv run --project api python api/manage.py export_openapi"
    assert json.loads(committed) == build_openapi_spec()
    assert committed.endswith("}\n")


def test_build_is_deterministic() -> None:
    assert render_openapi() == render_openapi()


def test_every_route_and_method_is_documented() -> None:
    paths = build_openapi_spec()["paths"]
    for route in api_routes():
        assert set(paths[route.openapi_path]) == {method.lower() for method in route.methods}


def test_request_schemas_forbid_additional_properties() -> None:
    components = build_openapi_spec()["components"]["schemas"]
    for model in VALID_BODIES:
        assert components[model.__name__]["additionalProperties"] is False


def test_unsafe_operations_document_csrf_and_idempotency() -> None:
    paths = build_openapi_spec()["paths"]
    create = paths["/api/v1/grants"]["post"]
    headers = {param["name"] for param in create["parameters"] if param["in"] == "header"}
    assert headers == {"Idempotency-Key", "X-CSRFToken"}
    assert create["x-step-up-max-age-seconds"] == 300
    assert create["x-policy-action"] == "access.grant"
    assert "409" in create["responses"]
    accept = paths["/api/v1/invitations/accept"]["post"]
    assert accept["security"] == []


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/api/v1/does-not-exist", "/api/v1/grants/not-a-uuid/revoke", "/api/v1/a/b/c"])
def test_unknown_api_paths_return_the_json_error_envelope(path: str) -> None:
    response = Client().get(path, headers={"X-Request-Id": "trace-12345678"})
    assert response.status_code == 404
    assert response["Content-Type"] == "application/json"
    assert response.headers["X-Request-Id"] == "trace-12345678"
    assert response.json() == {
        "status": 404,
        "error": {"code": "not_found", "message": "No API endpoint matches this path."},
        "request_id": "trace-12345678",
    }
    schemas.ErrorEnvelope.model_validate(response.json())


@pytest.mark.django_db
def test_wrong_method_returns_json_405() -> None:
    response = Client().put("/api/v1/me", "{}", content_type="application/json")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
