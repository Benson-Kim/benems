"""Decorator stacks and response shapes shared by endpoints that read and change records."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import wraps
from typing import Annotated, Any, cast

from django.http import HttpRequest, HttpResponseBase, JsonResponse
from pydantic import Field, StringConstraints, model_validator

from apps.identity.api.decorators import (
    Recall,
    actor_context,
    confirm_actor,
    current_user,
    idempotent_endpoint,
    rate_limited,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import DISCLOSES, EndpointSpec, Route, endpoint, respond
from apps.identity.api.schemas import Strict
from apps.identity.domain.policy import Action
from apps.platform.http.etag import SENDS_ETAG, require_if_match, sends_etag, with_etag
from apps.platform.services.rls import rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read

View = Callable[..., HttpResponseBase]


def text(max_length: int, *, required: bool = False, pattern: str | None = None) -> StringConstraints:
    return StringConstraints(
        strip_whitespace=True, min_length=1 if required else None, max_length=max_length, pattern=pattern
    )


Name = Annotated[str, text(150, required=True)]
ArchiveReason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
Search = Annotated[str, text(100)]


def optional() -> Any:
    """A field of a partial update that may be left out but not sent as null, unless its type allows null."""
    return Field(default_factory=lambda: None)


class ArchiveRequest(Strict):
    reason: ArchiveReason


class CursorResponse(Strict):
    next_cursor: str | None = Field(description="Pass it back as cursor for the next page; null on the last page.")


class Changes(Strict):
    """A partial update: only the fields sent change, and at least one must be sent."""

    @model_validator(mode="after")
    def _has_a_change(self) -> Changes:
        if not self.model_fields_set:
            raise ValueError("Send at least one field to change.")
        return self

    def sent(self) -> dict[str, Any]:
        return self.model_dump(include=self.model_fields_set)


@dataclass(frozen=True, slots=True)
class RateLimit:
    """How many attempts one person has within the window, counted under ``scope``."""

    scope: str
    attempts: int
    window_seconds: int


def in_actor_transaction[V: View](view: V) -> V:
    """Run the view in the signed-in person's row-security transaction, for one that queries records itself."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        with rls_transaction(actor_context(request)):
            return view(request, *args, **kwargs)

    return cast(V, wrapper)


def _confirmed(view: View) -> View:
    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        confirm_actor(current_user(request))
        return view(request, *args, **kwargs)

    return in_actor_transaction(wrapper)


def _authorized(action: Action | None, view: View) -> View:
    return require_authenticated(view if action is None else require_policy(action)(view))


def reads(
    action: Action | None, spec: EndpointSpec, *, etag: bool = False, sensitive: bool = True
) -> Callable[[View], View]:
    """``action`` is None when only the record decides who may read it. ``sensitive``: the view passes what it
    returns to ``disclose``."""

    def decorate(view: View) -> View:
        checked = _authorized(action, sends_etag(view) if etag else view)
        setattr(checked, DISCLOSES, sensitive)
        return endpoint(spec)(checked)

    return decorate


def writes(
    action: Action | None,
    spec: EndpointSpec,
    *,
    recall: Recall | None = None,
    versioned: bool = False,
    step_up: bool = False,
    limit: RateLimit | None = None,
    sensitive: bool = True,
) -> Callable[[View], View]:
    """A write that can be retried with the same Idempotency-Key, which ``recall`` then answers.

    ``versioned``: it also needs If-Match. ``limit`` counts every attempt, refused ones too, and commits the
    count before the write's transaction starts. Only a change that answers with no body, such as a deletion,
    goes without ``recall``: it has nothing to repeat, so If-Match alone guards it.
    """
    if (recall is None) != (spec.response is None) or (recall is None and not versioned):
        raise ValueError(f"{spec.operation_id} needs recall for its answer, or If-Match when it has none.")
    sends_version = spec.response is not None and "version" in spec.response.model_fields

    def decorate(view: View) -> View:
        checked: View = _confirmed(view) if recall is None else idempotent_endpoint(recall=recall)(view)
        if limit is not None:
            checked = rate_limited(limit.scope, limit.attempts, limit.window_seconds, _person)(checked)
        if versioned:
            checked = require_if_match(checked)
        setattr(checked, SENDS_ETAG, sends_version)
        if step_up:
            checked = require_step_up_mfa()(checked)
        checked = _authorized(action, checked)
        setattr(checked, DISCLOSES, sensitive)
        return endpoint(spec)(checked)

    return decorate


def _person(request: HttpRequest) -> str:
    return str(current_user(request).pk)


def disclose(request: HttpRequest, resource_type: str, ids: Iterable[uuid.UUID]) -> None:
    """Ask the sensitive-read guard about the records a read is about to return. It may refuse them.

    A write asks in its service instead, before it records the audit event.
    """
    found = tuple(ids)
    if found:
        guard_sensitive_read(actor_id=current_user(request).pk, resource_type=resource_type, record_ids=found)


def versioned_response(payload: Strict, version: int, status: int = 200) -> JsonResponse:
    return with_etag(respond(payload, status), version)


def route(path: str, name: str, **methods: View) -> Route:
    """``path`` is written the way the contract writes it, with ids as ``{survey_id}``."""
    return Route(path.replace("{", "<uuid:").replace("}", ">"), f"/api/v1/{path}", name, methods)
