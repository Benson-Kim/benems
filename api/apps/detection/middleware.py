"""Containment that must outlive a refused request.

This runs inside the error handling but outside every view, so the view's transactions, and the
account lock an idempotent write holds, have ended before anything here is written.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import suppress
from functools import partial
from typing import Any

from django.contrib.auth import logout
from django.db import DatabaseError
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.utils import timezone

from apps.detection.domain.errors import AccessBudgetExceededError
from apps.detection.services.read_budget import current_session_key, record_block
from apps.detection.services.traps import find_trap, handle_hit, open_hits, record_hit
from apps.identity.models import AppUser
from apps.platform.http.errors import json_error_response, unavailable_response
from apps.platform.http.middleware import get_request_id

logger = logging.getLogger("apps.detection")

GetResponse = Callable[[HttpRequest], HttpResponseBase]
_UUID = re.compile(r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}")


_ID_FIELD = re.compile(r"(?:.*_)?ids?")
# Rows of an uploaded file. Their names are the file's own column headings, so even ``id`` asks for nothing.
_UPLOADED = "rows"


def _whole_identifier(text: str) -> Iterator[uuid.UUID]:
    # The longest spelling a view accepts is "urn:uuid:" and 36 characters.
    if len(text) <= 64:
        with suppress(ValueError):
            yield uuid.UUID(text.strip())


def _identifiers(value: Any) -> Iterator[uuid.UUID]:
    """Identifiers in fields that ask for a record: ``id``, ``ids``, ``*_id``, ``*_ids``, or a key of its own.

    Free text and the cells of an uploaded file are left out. Someone may paste an identifier there that
    they were sent, and it asks for nothing."""
    pending: list[tuple[str, Any]] = [("", value)]
    while pending:
        field, item = pending.pop()
        if isinstance(item, str):
            if _ID_FIELD.fullmatch(field):
                yield from _whole_identifier(item)
        elif isinstance(item, dict):
            for key, child in item.items():
                if key == _UPLOADED:
                    continue
                yield from _whole_identifier(key)
                pending.append((key, child))
        elif isinstance(item, list):
            pending.extend((field, child) for child in item)


def _body_identifiers(request: HttpRequest) -> Iterator[uuid.UUID]:
    # Only a body the view has read: reading one here could consume an upload the view streams itself.
    body = getattr(request, "_body", b"")
    if body and request.content_type == "application/json":
        try:
            yield from _identifiers(json.loads(body))
        except (ValueError, RecursionError):
            return


def named_identifiers(request: HttpRequest) -> set[uuid.UUID]:
    """Every record the request asks for, decoded the way a view would see it."""
    texts = [request.path, *(text for name, values in request.GET.lists() for text in (name, *values))]
    asked_for = {uuid.UUID(match) for text in texts for match in _UUID.findall(text)}
    return asked_for.union(_body_identifiers(request))


def _was_linked(request: HttpRequest) -> bool:
    """The web app calls the API with fetch() from its own pages; a followed link never looks like that.

    Another site can make a signed-in browser follow a link, but not send anything else."""
    return request.method == "GET" and (
        request.headers.get("Sec-Fetch-Site") == "cross-site" or request.headers.get("Sec-Fetch-Mode") == "navigate"
    )


def _handle(hit_id: uuid.UUID) -> None:
    try:
        handle_hit(hit_id, now=timezone.now())
    except Exception:
        # The hit stays open: the person is refused meanwhile, and the next request or the sweep finishes it.
        logger.exception("Trap hit could not be handled yet", extra={"hit_id": str(hit_id)})


class ContainmentMiddleware:
    def __init__(self, get_response: GetResponse) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        user = getattr(request, "user", None)
        if not isinstance(user, AppUser) or not request.path.startswith("/api/"):
            return self.get_response(request)
        try:
            unfinished = open_hits(user.pk)
        except DatabaseError:
            logger.exception("Containment check could not reach the database")
            return unavailable_response(request)
        if unfinished:
            for hit_id in unfinished:
                _handle(hit_id)
            logout(request)
            return json_error_response(
                401, "session_revoked", "Your session has ended. Sign in again.", request=request
            )
        session_key = request.session.session_key or ""
        token = current_session_key.set(session_key)
        try:
            response = self.get_response(request)
        finally:
            current_session_key.reset(token)
        return self._check_for_traps(request, response, user, session_key)

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse | None:
        if isinstance(exception, AccessBudgetExceededError):
            try:
                record_block(exception)
            except DatabaseError:
                # Without the record the next request would read on, so the outage is what gets reported.
                logger.exception("Read block could not be recorded")
                return unavailable_response(request)
        return None

    def _check_for_traps(
        self, request: HttpRequest, response: HttpResponseBase, user: AppUser, session_key: str
    ) -> HttpResponseBase:
        try:
            trap = find_trap(named_identifiers(request))
            if trap is None:
                return response
            hit = record_hit(
                trap,
                user.pk,
                session_key,
                linked=_was_linked(request),
                now=timezone.now(),
                request_id=get_request_id(request),
            )
        except DatabaseError:
            logger.exception("Trap check could not reach the database")
            return unavailable_response(request)
        # Runs once the body has been sent, so the slower part does not show in the time to answer.
        closers: list[Callable[[], object]] = getattr(response, "_resource_closers")  # noqa: B009
        closers.append(partial(_handle, hit.pk))
        return response
