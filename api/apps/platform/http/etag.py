"""Optimistic concurrency over HTTP: a strong ETag made from a record's integer version, and If-Match.

A write to a versioned record must send If-Match with the ETag it last read: no header is a 428, a stale
one a 412. Weak tags and ``*`` never satisfy it, because neither proves which version the client saw.
Idempotent replays carry no headers, so a response should also put the version in its body.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any, cast

from django.http import HttpRequest, HttpResponseBase

from apps.platform.domain.errors import PreconditionFailedError, PreconditionRequiredError, ValidationError

IF_MATCH = "If-Match"
ETAG = "ETag"
# Markers the OpenAPI document reads.
REQUIRES_IF_MATCH = "requires_if_match"
SENDS_ETAG = "sends_etag"
MAX_IF_MATCH_LENGTH = 1024
_ENTITY_TAG = re.compile(r'(W/)?"([\x21\x23-\x7e]*)"')

View = Callable[..., HttpResponseBase]


def etag_for(version: int) -> str:
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        raise ValueError("A version is a non-negative integer.")
    return f'"{version}"'


@dataclass(frozen=True, slots=True)
class IfMatch:
    """The strong entity tags a client sent in If-Match."""

    tags: frozenset[str]

    def check(self, version: int) -> None:
        """Raise a 412 unless the client's tag names ``version``. Call it on the record as read with
        select_for_update, in the transaction that writes it, so two writers cannot both pass."""
        if etag_for(version) not in self.tags:
            raise PreconditionFailedError()


def parse_if_match(header: str | None) -> IfMatch:
    value = (header or "").strip()
    if not value or value == "*":
        raise PreconditionRequiredError()
    if len(value) > MAX_IF_MATCH_LENGTH:
        raise ValidationError("The If-Match header is too long.")
    tags: set[str] = set()
    for part in value.split(","):
        match = _ENTITY_TAG.fullmatch(part.strip())
        if match is None:
            raise ValidationError("The If-Match header must list quoted entity tags.")
        if match.group(1) is None:
            tags.add(f'"{match.group(2)}"')
    return IfMatch(frozenset(tags))


def if_match(request: HttpRequest) -> IfMatch:
    return parse_if_match(request.headers.get(IF_MATCH))


def with_etag[R: HttpResponseBase](response: R, version: int) -> R:
    response[ETAG] = etag_for(version)
    return response


def require_if_match[V: View](view: V) -> V:
    """Refuse the request with a 428 before the view runs when If-Match is missing.

    It cannot see the record, so the view must still call ``if_match(request).check(version)`` once it
    holds the locked row; without that call the write is not protected."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if_match(request)
        return view(request, *args, **kwargs)

    setattr(wrapper, REQUIRES_IF_MATCH, True)
    setattr(wrapper, SENDS_ETAG, True)
    return cast(V, wrapper)


def sends_etag[V: View](view: V) -> V:
    """Document that successful responses carry an ETag; the view sets it with ``with_etag``."""
    setattr(view, SENDS_ETAG, True)
    return view
