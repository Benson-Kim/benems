"""Route table plumbing: request parsing, JSON responses, endpoint metadata and method dispatch.

Each Route lists its views by HTTP method. config.routes gathers every app's table; the URL
configuration and the OpenAPI document are both built from it, so the two cannot drift apart.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, TypeVar

from django.http import HttpRequest, HttpResponse, HttpResponseBase, JsonResponse
from django.urls import URLPattern, path
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from pydantic import BaseModel
from pydantic import ValidationError as SchemaValidationError

from apps.platform.domain.errors import ValidationError
from apps.platform.http.errors import json_error_response

View = Callable[..., HttpResponseBase]
_V = TypeVar("_V", bound=View)

ENDPOINT_SPEC = "endpoint_spec"
MAX_BODY_BYTES = 64 * 1024
MAX_FIELD_NAME_ECHO = 64


@dataclass(frozen=True, slots=True)
class EndpointSpec:
    operation_id: str
    summary: str
    tag: str
    response: type[BaseModel] | None
    status: int = 200
    request: type[BaseModel] | None = None
    query: type[BaseModel] | None = None
    errors: tuple[int, ...] = ()
    # A raw (non-JSON) request body, such as "application/octet-stream" for an upload.
    request_media: str = ""
    # Media types of a file response, documented instead of ``response``.
    response_media: tuple[str, ...] = ()


def endpoint(spec: EndpointSpec) -> Callable[[_V], _V]:
    def decorate(view: _V) -> _V:
        setattr(view, ENDPOINT_SPEC, spec)
        return view

    return decorate


@dataclass(frozen=True, slots=True)
class Route:
    """``pattern`` is the URL pattern; ``openapi_path`` is the same path as an OpenAPI template."""

    pattern: str
    openapi_path: str
    name: str
    methods: Mapping[str, View] = field(default_factory=dict)


def _field_errors(exc: SchemaValidationError) -> list[dict[str, str]]:
    # Never echo the submitted input back: it may be a password or token.
    return [
        {
            "field": (".".join(str(part) for part in error["loc"]) or "body")[:MAX_FIELD_NAME_ECHO],
            "message": error["msg"],
            "type": error["type"],
        }
        for error in exc.errors(include_url=False, include_input=False, include_context=False)
    ]


def read_body(request: HttpRequest) -> bytes:
    """The raw body, refused from its declared length before any of it is read when it is too large."""
    try:
        declared = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        raise ValidationError("The Content-Length header is not a number.") from None
    if declared > MAX_BODY_BYTES:
        raise ValidationError("The request body is too large.")
    body = request.body
    if len(body) > MAX_BODY_BYTES:
        raise ValidationError("The request body is too large.")
    return body


def parse_body[M: BaseModel](request: HttpRequest, model: type[M]) -> M:
    content_type = request.content_type or ""
    body = read_body(request)
    if body and content_type != "application/json":
        raise ValidationError("Send the request body as application/json.")
    try:
        return model.model_validate_json(body or b"{}")
    except SchemaValidationError as exc:
        raise ValidationError(details={"fields": _field_errors(exc)}) from None


def parse_query[M: BaseModel](request: HttpRequest, model: type[M]) -> M:
    params: dict[str, str] = {}
    for key in request.GET:
        values = request.GET.getlist(key)
        if len(values) != 1:
            raise ValidationError(f"Give the query parameter {key!r} once.")
        params[key] = values[0]
    try:
        return model.model_validate(params)
    except SchemaValidationError as exc:
        raise ValidationError(details={"fields": _field_errors(exc)}) from None


def respond(payload: BaseModel, status: int = 200) -> JsonResponse:
    return JsonResponse(payload.model_dump(mode="json"), status=status)


def route_patterns(routes: tuple[Route, ...]) -> list[URLPattern]:
    return [path(route.pattern, dispatcher(route), name=route.name) for route in routes]


def dispatcher(route: Route) -> View:
    allowed = sorted(route.methods)

    @never_cache
    @ensure_csrf_cookie
    def dispatch(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        view = route.methods.get(request.method or "")
        if view is None:
            response: HttpResponse = json_error_response(
                405, "method_not_allowed", "This method is not allowed here.", request=request
            )
            response["Allow"] = ", ".join(allowed)
            return response
        return view(request, *args, **kwargs)

    dispatch.__name__ = f"dispatch_{route.name.replace('-', '_')}"
    return dispatch
