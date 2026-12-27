"""Builds the OpenAPI 3.1 document from the route table, the view decorators and the request and response schemas.

Deterministic: the same code always yields the same document, so the committed
api/openapi/benems.openapi.json can be compared with a fresh build in tests.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel
from pydantic.json_schema import JsonSchemaMode

from apps.identity.api import decorators as d
from apps.identity.api.auth_openapi import AUTH_OPERATIONS, HEALTH_OPERATIONS, SCHEMAS, LibraryOperation
from apps.identity.api.routing import DISCLOSES, ENDPOINT_SPEC, EndpointSpec, Route, View
from apps.identity.api.schemas import ErrorEnvelope
from apps.identity.http.compartment import ACTIVE_GRANT_HEADER, CompartmentUse, use_of
from apps.platform.http import etag
from apps.platform.http.middleware import allowed_before_enrolment

OPENAPI_VERSION = "3.1.0"
API_VERSION = "1.0.0"
SESSION_SCHEME = "sessionCookie"
_PATH_PARAM = re.compile(r"\{([a-z_]+)\}")
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_BINARY = {"type": "string", "format": "binary"}
_ERROR_TEXT = {
    400: "The request is not valid.",
    401: "Not signed in, or the session has ended.",
    403: "Refused by policy, CSRF protection, a missing step-up verification, or an account that must enrol MFA first.",
    404: "Not found.",
    405: "Method not allowed.",
    410: "It was delivered already and cannot be fetched again.",
    411: "Content-Length is required.",
    409: "Conflicts with the current state, or an Idempotency-Key was reused with a different body.",
    412: "The record changed since the ETag in If-Match was read.",
    413: "The request body is too large.",
    415: "The media type is not accepted.",
    422: "Well formed, but its conditions cannot work as written or are too complex to check.",
    428: "If-Match is missing, or reading more sensitive records needs a fresh identity check first.",
    429: "Too many requests.",
    500: "Something went wrong on the server.",
    503: "Briefly unavailable; try again after Retry-After seconds.",
}
# By whether the endpoint reads the record again for a retry instead of repeating a stored response.
_RETRY_TEXT = {
    False: "Unique per logical operation; a retry with the same key and body replays the first response.",
    True: (
        "Unique per logical operation; a retry with the same key and body changes nothing and returns the record "
        "as it is by then, if you may still see it."
    ),
}
_HEADERS: dict[str, Any] = {
    "XRequestId": {"description": "Quote this reference when reporting a problem.", "schema": {"type": "string"}},
    "Allow": {"description": "The methods this path accepts.", "schema": {"type": "string"}},
    "RetryAfter": {"description": "Seconds to wait before trying again.", "schema": {"type": "integer"}},
    "IdempotentReplayed": {
        "description": "Sent as true when this Idempotency-Key was used before, so nothing was done again.",
        "schema": {"type": "string", "const": "true"},
    },
    "ETag": {
        "description": "Strong tag of the record's version; send it back in If-Match to change it.",
        "schema": {"type": "string"},
    },
}
_GRANT_PARAMETER: dict[str, Any] = {
    "name": ACTIVE_GRANT_HEADER,
    "in": "header",
    "required": False,
    "description": (
        "The id of the access grant to work under. It may be left out only when every grant you hold is for the same "
        "scope and safeguarding clearance; otherwise the answer is 400 with the code active_compartment_required."
    ),
    "schema": {"type": "string", "format": "uuid"},
}
_CSRF_PARAMETER: dict[str, Any] = {
    "name": "X-CSRFToken",
    "in": "header",
    "required": True,
    "description": "The value of the CSRF cookie (__Host-kh_csrftoken in production).",
    "schema": {"type": "string"},
}


class _Components:
    def __init__(self) -> None:
        self.schemas: dict[str, Any] = {}

    def add(self, name: str, schema: Mapping[str, Any]) -> None:
        """Two different schemas under one name would leave one of them documented wrongly."""
        if self.schemas.setdefault(name, schema) != schema:
            raise ValueError(f"Two different schemas are named {name!r}.")

    def ref(self, model: type[BaseModel], mode: JsonSchemaMode) -> dict[str, str]:
        self.add(model.__name__, self.fields(model, mode))
        return {"$ref": f"#/components/schemas/{model.__name__}"}

    def fields(self, model: type[BaseModel], mode: JsonSchemaMode = "validation") -> dict[str, Any]:
        """``model``'s JSON schema with shared definitions such as enums moved into the components."""
        schema = model.model_json_schema(ref_template="#/components/schemas/{model}", mode=mode)
        for name, definition in schema.pop("$defs", {}).items():
            self.add(name, definition)
        return schema


def _needs_a_grant(view: View) -> bool:
    return getattr(view, d.REQUIRES_AUTH, False) and use_of(view) == CompartmentUse.REQUIRED


def _json(schema: Mapping[str, Any]) -> dict[str, Any]:
    return {"application/json": {"schema": dict(schema)}}


def _parameters(
    components: _Components, route: Route, spec: EndpointSpec, view: View, method: str
) -> list[dict[str, Any]]:
    params: list[dict[str, Any]] = [
        {"name": name, "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}
        for name in _PATH_PARAM.findall(route.openapi_path)
    ]
    if spec.query is not None:
        query = components.fields(spec.query)
        required = set(query.get("required", []))
        for name, schema in sorted(query.get("properties", {}).items()):
            params.append({"name": name, "in": "query", "required": name in required, "schema": schema})
    if _needs_a_grant(view):
        params.append(dict(_GRANT_PARAMETER))
    if getattr(view, d.IDEMPOTENT, False):
        params.append(
            {
                "name": d.IDEMPOTENCY_HEADER,
                "in": "header",
                "required": True,
                "description": _RETRY_TEXT[bool(getattr(view, d.RECALLS, False))],
                "schema": {"type": "string", "minLength": 1, "maxLength": 128},
            }
        )
    if getattr(view, etag.REQUIRES_IF_MATCH, False):
        params.append(
            {
                "name": etag.IF_MATCH,
                "in": "header",
                "required": True,
                "description": "The ETag of the version being changed, as last read.",
                "schema": {"type": "string", "maxLength": etag.MAX_IF_MATCH_LENGTH},
            }
        )
    if method in _UNSAFE:
        params.append(dict(_CSRF_PARAMETER))
    return params


def _headers(status: int, *extra: str) -> dict[str, Any]:
    headers = {"X-Request-Id": "XRequestId"}
    if status == 405:
        headers["Allow"] = "Allow"
    if status in {429, 503}:
        headers["Retry-After"] = "RetryAfter"
    for name in extra:
        headers[name] = name.replace("-", "")
    return {name: {"$ref": f"#/components/headers/{key}"} for name, key in sorted(headers.items())}


def _error_statuses(route: Route, spec: EndpointSpec, view: View, method: str) -> list[int]:
    statuses = {405, 500, 503, *spec.errors}
    if spec.request is not None or spec.request_media or spec.query is not None or getattr(view, d.IDEMPOTENT, False):
        statuses.add(400)
    if getattr(view, d.REQUIRES_AUTH, False):
        statuses.add(401)
        if not allowed_before_enrolment(route.openapi_path):
            statuses.add(403)
    if _needs_a_grant(view):
        statuses.update({400, 403})
    if getattr(view, d.RATE_LIMITED, False):
        statuses.add(429)
    if method in _UNSAFE or getattr(view, d.POLICY_ACTION, None) or getattr(view, d.STEP_UP_MAX_AGE, None):
        statuses.add(403)
    if getattr(view, d.IDEMPOTENT, False):
        statuses.add(409)
    if getattr(view, etag.REQUIRES_IF_MATCH, False):
        statuses.update({400, 412, 428})
    if getattr(view, DISCLOSES, False):
        statuses.add(428)
    return sorted(statuses)


def _error(status: int, schema: Mapping[str, Any]) -> dict[str, Any]:
    return {"description": _ERROR_TEXT[status], "headers": _headers(status), "content": _json(schema)}


def _operation(components: _Components, route: Route, method: str, view: View) -> dict[str, Any]:
    spec: EndpointSpec = getattr(view, ENDPOINT_SPEC)
    operation: dict[str, Any] = {
        "operationId": spec.operation_id,
        "summary": spec.summary,
        "tags": [spec.tag],
        "parameters": _parameters(components, route, spec, view, method),
        "security": [{SESSION_SCHEME: []}] if getattr(view, d.REQUIRES_AUTH, False) else [],
    }
    if not operation["parameters"]:
        del operation["parameters"]
    extensions: dict[str, Any] = {}
    action = getattr(view, d.POLICY_ACTION, None)
    if action is not None:
        extensions["x-policy-action"] = str(action)
    step_up = getattr(view, d.STEP_UP_MAX_AGE, None)
    if step_up is not None:
        extensions["x-step-up-max-age-seconds"] = step_up
    operation.update(extensions)
    if spec.request is not None:
        operation["requestBody"] = {"required": True, "content": _json(components.ref(spec.request, "validation"))}
    elif spec.request_media:
        operation["requestBody"] = {"required": True, "content": {spec.request_media: {"schema": _BINARY}}}
    responses: dict[str, Any] = {}
    if spec.response_media:
        responses[str(spec.status)] = {
            "description": "The file.",
            "content": {media: {"schema": _BINARY} for media in spec.response_media},
        }
    elif spec.response is None:
        responses[str(spec.status)] = {"description": "Done."}
    else:
        responses[str(spec.status)] = {
            "description": "Success.",
            "content": _json(components.ref(spec.response, "serialization")),
        }
    extra = [etag.ETAG] if getattr(view, etag.SENDS_ETAG, False) else []
    if getattr(view, d.IDEMPOTENT, False):
        extra.append("Idempotent-Replayed")
    responses[str(spec.status)]["headers"] = _headers(spec.status, *extra)
    error_ref = components.ref(ErrorEnvelope, "serialization")
    for status in _error_statuses(route, spec, view, method):
        responses[str(status)] = _error(status, error_ref)
    operation["responses"] = responses
    return operation


def _library_operation(path: str, method: str, operation: LibraryOperation, tag: str) -> dict[str, Any]:
    unsafe = method in _UNSAFE
    refusals = {405: "ErrorEnvelope", 500: "ErrorEnvelope", 503: "ErrorEnvelope"}
    refusals |= dict.fromkeys(operation.refusals, "AuthRefused")
    if unsafe or not allowed_before_enrolment(path):
        refusals[403] = "ErrorEnvelope"
    responses = {
        str(status): _error(status, {"$ref": f"#/components/schemas/{name}"}) for status, name in refusals.items()
    }
    for status, name in operation.replies.items():
        responses[str(status)] = {
            "description": "Success." if status == 200 else _ERROR_TEXT[status],
            "headers": _headers(status),
            "content": _json({"$ref": f"#/components/schemas/{name}"}),
        }
    described: dict[str, Any] = {
        "operationId": operation.operation_id,
        "summary": operation.summary,
        "tags": [tag],
        "security": [{SESSION_SCHEME: []}] if operation.signed_in else [],
        "responses": dict(sorted(responses.items())),
    }
    parameters = [dict(parameter) for parameter in operation.parameters]
    if unsafe:
        parameters.append(dict(_CSRF_PARAMETER))
    if parameters:
        described["parameters"] = parameters
    if operation.body is not None:
        described["requestBody"] = {"required": True, "content": _json(operation.body)}
    return described


def _add_library_paths(components: _Components, paths: dict[str, Any]) -> None:
    for name, schema in SCHEMAS.items():
        components.add(name, schema)
    components.ref(ErrorEnvelope, "serialization")
    for route, operations in AUTH_OPERATIONS.items():
        paths[f"/api/{route}"] = {
            method.lower(): _library_operation(f"/api/{route}", method, operation, "authentication")
            for method, operation in operations.items()
        }
    for path, operation in HEALTH_OPERATIONS.items():
        paths[path] = {"get": _library_operation(path, "GET", operation, "health")}


def build_openapi_spec(routes: tuple[Route, ...] | None = None) -> dict[str, Any]:
    """The document for ``routes``, by default everything the server mounts."""
    components = _Components()
    paths: dict[str, Any] = {}
    if routes is None:
        _add_library_paths(components, paths)
        from config.routes import api_routes

        routes = api_routes()
    for route in routes:
        item = paths.setdefault(route.openapi_path, {})
        for method, view in sorted(route.methods.items()):
            item[method.lower()] = _operation(components, route, method, view)
    return {
        "openapi": OPENAPI_VERSION,
        "info": {
            "title": "BeneMS API",
            "version": API_VERSION,
            "description": (
                "Same-origin JSON API for the BeneMS web client. Authentication is the "
                "browser session under /api/v1/auth/; every unsafe request needs the CSRF token. Errors "
                "use the ErrorEnvelope shape and every response carries X-Request-Id."
            ),
        },
        "servers": [{"url": "/"}],
        "paths": dict(sorted(paths.items())),
        "components": {
            "headers": dict(sorted(_HEADERS.items())),
            "schemas": dict(sorted(components.schemas.items())),
            "securitySchemes": {
                SESSION_SCHEME: {"type": "apiKey", "in": "cookie", "name": "__Host-kh_session"},
            },
        },
    }
