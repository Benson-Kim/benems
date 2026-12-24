"""One decorator per kind of endpoint, so every app applies the same checks in the same order.

``reads`` runs the view in the signed-in person's row-security transaction. ``writes`` adds the
Idempotency-Key and, when asked, If-Match and a recent step-up. The service still evaluates the full policy.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from functools import wraps
from typing import Any

from django.http import HttpRequest, HttpResponseBase, JsonResponse
from pydantic import BaseModel

from apps.identity.api.decorators import (
    actor_context,
    confirm_actor,
    current_user,
    idempotent_endpoint,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, Route, View, endpoint, respond
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.http.etag import SENDS_ETAG, require_if_match, sends_etag, with_etag
from apps.platform.services.rls import rls_transaction

_PARAMETER = re.compile(r"\{([a-z_]+)\}")


# Reads one record by its id as the person, and raises when they may not see it.
Finder = Callable[[AppUser, uuid.UUID], object]


def _in_actor_transaction(view: View, *, confirm: bool = False) -> View:
    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        with rls_transaction(actor_context(request)):
            if confirm:
                confirm_actor(current_user(request))
            return view(request, *args, **kwargs)

    return wrapper


def reads(spec: EndpointSpec, action: Action | None = None, *, etag: bool = False) -> Callable[[View], View]:
    def decorate(view: View) -> View:
        view = _in_actor_transaction(view)
        if etag:
            view = sends_etag(view)
        if action is not None:
            view = require_policy(action)(view)
        return endpoint(spec)(require_authenticated(view))

    return decorate


def writes(
    spec: EndpointSpec,
    action: Action | None = None,
    *,
    find: Finder | None = None,
    if_match: bool = False,
    step_up: bool = False,
) -> Callable[[View], View]:
    """A state change. ``find`` reads the record it answers with: a retry repeats the stored answer only to
    someone who can still read that record. A change that answers with no body, such as a deletion, has nothing
    to repeat, so If-Match alone guards it."""
    fields = spec.response.model_fields if spec.response is not None else {}
    versioned = "version" in fields
    if versioned and find is None:
        raise ValueError(f"{spec.operation_id} answers with a record, so it needs find.")

    def may_repeat(request: HttpRequest, body: Any, **_: Any) -> object:
        return find(current_user(request), uuid.UUID(body["id"])) if find is not None else None

    def decorate(view: View) -> View:
        if spec.response is None:
            view = _in_actor_transaction(view, confirm=True)
        else:
            view = idempotent_endpoint(replay_guard=may_repeat)(view) if find else idempotent_endpoint(view)
        if if_match:
            view = require_if_match(view)
        setattr(view, SENDS_ETAG, versioned)
        if step_up:
            view = require_step_up_mfa()(view)
        if action is not None:
            view = require_policy(action)(view)
        return endpoint(spec)(require_authenticated(view))

    return decorate


def respond_versioned[M: BaseModel](payload: M, version: int, status: int = 200) -> JsonResponse:
    return with_etag(respond(payload, status=status), version)


def api_route(path: str, name: str, **methods: View) -> Route:
    """A route under /api/v1/ from its OpenAPI path, such as ``tasks/{task_id}``. Every parameter is a UUID."""
    return Route(_PARAMETER.sub(r"<uuid:\1>", path), f"/api/v1/{path}", name, methods)
