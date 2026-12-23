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
from apps.identity.api.routing import ENDPOINT_SPEC, EndpointSpec, Route, View
from apps.identity.api.schemas import ErrorEnvelope
from apps.platform.http import etag

OPENAPI_VERSION = "3.1.0"
API_VERSION = "1.0.0"
SESSION_SCHEME = "sessionCookie"
_PATH_PARAM = re.compile(r"\{([a-z_]+)\}")
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_BINARY = {"type": "string", "format": "binary"}
_ERROR_TEXT = {
    400: "The request is not valid.",
    401: "Not signed in, or the session has ended.",
    403: "Refused by policy, CSRF protection, or a missing step-up verification.",
    404: "Not found.",
    405: "Method not allowed.",
    411: "Content-Length is required.",
    409: "Conflicts with the current state, or an Idempotency-Key was reused with a different body.",
    412: "The record changed since the ETag in If-Match was read.",
    413: "The request body is too large.",
    415: "The media type is not accepted.",
    428: "If-Match is required.",
    429: "Too many requests.",
}


class _Components:
    def __init__(self) -> None:
        self.schemas: dict[str, Any] = {}

    def ref(self, model: type[BaseModel], mode: JsonSchemaMode) -> dict[str, str]:
        self.schemas[model.__name__] = self.fields(model, mode)
        return {"$ref": f"#/components/schemas/{model.__name__}"}

    def fields(self, model: type[BaseModel], mode: JsonSchemaMode = "validation") -> dict[str, Any]:
        """``model``'s JSON schema with shared definitions such as enums moved into the components."""
        schema = model.model_json_schema(ref_template="#/components/schemas/{model}", mode=mode)
        for name, definition in schema.pop("$defs", {}).items():
            self.schemas[name] = definition
        return schema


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
    if getattr(view, d.IDEMPOTENT, False):
        params.append(
            {
                "name": d.IDEMPOTENCY_HEADER,
                "in": "header",
                "required": True,
                "description": (
                    "Unique per logical operation; a retry with the same key and body replays the first response."
                ),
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
        params.append(
            {
                "name": "X-CSRFToken",
                "in": "header",
                "required": True,
                "description": "The value of the CSRF cookie (__Host-kh_csrftoken in production).",
                "schema": {"type": "string"},
            }
        )
    return params


def _error_statuses(spec: EndpointSpec, view: View, method: str) -> list[int]:
    statuses = {405, *spec.errors}
    if spec.request is not None or spec.request_media or spec.query is not None or getattr(view, d.IDEMPOTENT, False):
        statuses.add(400)
    if getattr(view, d.REQUIRES_AUTH, False):
        statuses.add(401)
    if method in _UNSAFE or getattr(view, d.POLICY_ACTION, None) or getattr(view, d.STEP_UP_MAX_AGE, None):
        statuses.add(403)
    if getattr(view, d.IDEMPOTENT, False):
        statuses.add(409)
    if getattr(view, etag.REQUIRES_IF_MATCH, False):
        statuses.update({400, 412, 428})
    return sorted(statuses)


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
    if getattr(view, etag.SENDS_ETAG, False):
        responses[str(spec.status)]["headers"] = {
            etag.ETAG: {
                "description": "Strong tag of the record's version; send it back in If-Match to change it.",
                "schema": {"type": "string"},
            }
        }
    error_ref = components.ref(ErrorEnvelope, "serialization")
    for status in _error_statuses(spec, view, method):
        responses[str(status)] = {"description": _ERROR_TEXT[status], "content": _json(error_ref)}
    operation["responses"] = responses
    return operation


def build_openapi_spec(routes: tuple[Route, ...] | None = None) -> dict[str, Any]:
    """The document for ``routes``, by default every route in the registry."""
    if routes is None:
        from config.routes import api_routes

        routes = api_routes()
    components = _Components()
    paths: dict[str, Any] = {}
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
            "schemas": dict(sorted(components.schemas.items())),
            "securitySchemes": {
                SESSION_SCHEME: {"type": "apiKey", "in": "cookie", "name": "__Host-kh_session"},
            },
        },
    }
