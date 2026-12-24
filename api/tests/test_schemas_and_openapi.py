from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, get_args

import pytest
from django.conf import settings
from django.test import Client
from django.urls import URLResolver, get_resolver
from openapi_schema_validator import OAS31Validator
from openapi_spec_validator import validate
from pydantic import BaseModel, ValidationError

from apps.identity.api import openapi, schemas
from apps.identity.api.auth_openapi import AUTH_OPERATIONS
from apps.identity.api.auth_routes import AUTH_ROUTES
from apps.identity.api.openapi import build_openapi_spec
from apps.identity.management.commands.export_openapi import render_openapi
from apps.identity.models import AppUser, MfaRecoveryRequest
from config.routes import api_routes
from tests.conftest import sign_in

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


def _mounted(patterns: Iterable[Any], prefix: str = "/") -> Iterator[str]:
    for pattern in patterns:
        path = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            yield from _mounted(pattern.url_patterns, path)
        else:
            yield re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", path)


def test_every_mounted_path_is_documented() -> None:
    fallback = r"/^api(?:/(?P{rest}.*))?$"
    mounted = set(_mounted(get_resolver().url_patterns)) - {fallback, "/health/"}
    assert mounted == set(build_openapi_spec()["paths"])


def test_every_sign_in_route_is_described() -> None:
    assert set(AUTH_OPERATIONS) == set(AUTH_ROUTES)


@pytest.mark.django_db
@pytest.mark.parametrize("route", sorted(AUTH_OPERATIONS))
def test_sign_in_routes_accept_only_the_documented_methods(route: str, make_user: Callable[..., AppUser]) -> None:
    client = sign_in(make_user())
    for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        response = client.generic(method, f"/api/{route}", "{}", content_type="application/json")
        assert (response.status_code == 405) == (method not in AUTH_OPERATIONS[route]), (method, response.content)


@pytest.mark.django_db
def test_sign_in_replies_match_the_document(make_user: Callable[..., AppUser]) -> None:
    spec = build_openapi_spec()
    user = make_user()
    client = sign_in(user, step_up=False)
    credentials = {"email": user.email, "password": "not the password"}
    for caller, method, path, body in (
        (client, "get", "/api/v1/config", None),
        (client, "get", "/api/v1/auth/session", None),
        (Client(), "get", "/api/v1/auth/session", None),
        (Client(), "post", "/api/v1/auth/login", credentials),
        (client, "post", "/api/v1/auth/login", credentials),
        (client, "get", "/api/v1/account/authenticators", None),
        (client, "delete", "/api/v1/account/authenticators/totp", {}),
        (client, "get", "/api/v1/account/authenticators/recovery-codes", None),
        (Client(), "get", "/api/v1/auth/webauthn/login", None),
        (Client(), "get", "/health/ready", None),
        (Client(), "post", "/api/v1/account/authenticators/totp", {}),
    ):
        response = (
            getattr(caller, method)(path, body, content_type="application/json")
            if body is not None
            else (caller.get(path))
        )
        documented = spec["paths"][path][method]["responses"][str(response.status_code)]
        schema = {**documented["content"]["application/json"]["schema"], "components": spec["components"]}
        OAS31Validator(schema).validate(response.json())


def test_statuses_and_headers_every_client_must_handle_are_documented() -> None:
    paths = build_openapi_spec()["paths"]
    for path, item in paths.items():
        for method, operation in item.items():
            responses = operation["responses"]
            assert {"405", "500", "503"} <= set(responses), (method, path)
            assert all("X-Request-Id" in response["headers"] for response in responses.values())
            assert "Allow" in responses["405"]["headers"]
            assert "Retry-After" in responses["503"]["headers"]
    assert "403" in paths["/api/v1/sessions"]["get"]["responses"]
    assert "403" not in paths["/api/v1/me"]["get"]["responses"]
    assert "429" in paths["/api/v1/invitations/accept"]["post"]["responses"]
    created = paths["/api/v1/grants"]["post"]["responses"]["201"]
    assert "Idempotent-Replayed" in created["headers"]


def test_lists_say_where_the_next_page_starts() -> None:
    schemas_ = build_openapi_spec()["components"]["schemas"]
    for name in ("GrantListResponse", "InvitationListResponse", "RecoveryListResponse", "ScopeListResponse"):
        assert "next_offset" in schemas_[name]["required"]


def test_recovery_statuses_match_the_model() -> None:
    assert set(get_args(schemas.RecoveryStatus)) == set(MfaRecoveryRequest.Status.values)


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


def test_two_different_schemas_cannot_share_a_name() -> None:
    components = openapi._Components()
    components.add("Thing", {"type": "string"})
    components.add("Thing", {"type": "string"})
    with pytest.raises(ValueError, match="'Thing'"):
        components.add("Thing", {"type": "integer"})

    class GrantResponse(BaseModel):
        other: int

    components.ref(schemas.GrantResponse, "serialization")
    with pytest.raises(ValueError, match="'GrantResponse'"):
        components.ref(GrantResponse, "serialization")


def test_adding_a_passkey_documents_what_is_optional() -> None:
    path = build_openapi_spec()["paths"]["/api/v1/account/authenticators/webauthn"]
    assert [(p["name"], p["required"]) for p in path["get"]["parameters"]] == [("passwordless", False)]
    body = path["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert body["required"] == ["credential"]
    assert body["properties"]["passwordless"] == {"type": "boolean"}
