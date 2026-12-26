"""Binds each API request to the one grant it acts under. Runs after the session has been checked.

Every endpoint needs a compartment unless its view says otherwise, so one added without a thought is closed. The
grant comes from the X-Active-Grant-Id header, or is implied when the person has nothing to choose between.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from enum import StrEnum
from functools import wraps
from typing import Any, cast

from django.http import HttpRequest, HttpResponseBase

from apps.identity.models import AppUser
from apps.identity.services.compartments import bootstrap_context, chosen_grant, only_grant
from apps.platform.domain.errors import CompartmentRequiredError, DomainError
from apps.platform.http.errors import exception_response
from apps.platform.http.middleware import ACTOR_CONTEXT_ATTR, get_actor_context
from apps.platform.services.rls import current_active_grant_id

View = Callable[..., HttpResponseBase]
GetResponse = Callable[[HttpRequest], HttpResponseBase]

ACTIVE_GRANT_HEADER = "X-Active-Grant-Id"
# Attribute on a view: how it uses compartments. A dispatcher carries one for each method it serves.
COMPARTMENT_USE = "compartment_use"


class CompartmentUse(StrEnum):
    REQUIRED = "required"
    # Reads the signed-in person's own grants, so that they can choose one.
    BOOTSTRAP = "bootstrap"
    # Works on what is the person's own, or on what everyone signed in may see. No grant decides either, so it stays
    # open to someone who has none, or who has yet to choose.
    OWN_ACCOUNT = "own_account"


def use_of(view: View) -> CompartmentUse:
    return cast(CompartmentUse, getattr(view, COMPARTMENT_USE, CompartmentUse.REQUIRED))


def require_compartment[V: View](view: V) -> V:
    """Refuse the call unless a grant is bound, however the view came to be called."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if current_active_grant_id.get() is None:
            raise CompartmentRequiredError
        return view(request, *args, **kwargs)

    setattr(wrapper, COMPARTMENT_USE, CompartmentUse.REQUIRED)
    return cast(V, wrapper)


def bootstrap_self_only[V: View](view: V) -> V:
    setattr(view, COMPARTMENT_USE, CompartmentUse.BOOTSTRAP)
    return view


def own_account_only[V: View](view: V) -> V:
    setattr(view, COMPARTMENT_USE, CompartmentUse.OWN_ACCOUNT)
    return view


def _requested_grant(request: HttpRequest) -> uuid.UUID | None:
    given = request.headers.get(ACTIVE_GRANT_HEADER)
    if given is None:
        return None
    try:
        parsed = uuid.UUID(given)
    except ValueError:
        parsed = None
    # The parser also takes braces, prefixes and missing dashes; one grant has one spelling here.
    if parsed is None or str(parsed) != given.lower():
        raise CompartmentRequiredError(
            f"{ACTIVE_GRANT_HEADER} must be the id of one of your access grants.",
            details={"header": ACTIVE_GRANT_HEADER},
        )
    return parsed


class CompartmentContextMiddleware:
    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        token = current_active_grant_id.set(None)
        try:
            return self.get_response(request)
        finally:
            current_active_grant_id.reset(token)

    def process_view(
        self, request: HttpRequest, view: View, args: Any, kwargs: Mapping[str, Any]
    ) -> HttpResponseBase | None:
        user = getattr(request, "user", None)
        # The view answers a visitor who is not signed in.
        if not request.path.startswith("/api/") or not isinstance(user, AppUser):
            return None
        uses = getattr(view, COMPARTMENT_USE, CompartmentUse.REQUIRED)
        if isinstance(uses, Mapping):
            # A method the endpoint does not serve is refused by the dispatcher.
            uses = uses.get(request.method, CompartmentUse.OWN_ACCOUNT)
        if uses == CompartmentUse.OWN_ACCOUNT:
            return None
        if uses == CompartmentUse.BOOTSTRAP:
            setattr(request, ACTOR_CONTEXT_ATTR, bootstrap_context(user))
            return None
        try:
            requested = _requested_grant(request)
            active = only_grant(user) if requested is None else chosen_grant(user, requested)
        except DomainError as refusal:
            return exception_response(request, refusal)
        current_active_grant_id.set(active)
        ctx = get_actor_context(request)
        if ctx is not None:
            setattr(request, ACTOR_CONTEXT_ATTR, replace(ctx, active_grant_id=active))
        return None
