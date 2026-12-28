"""The door for the media server alone. It listens on a port of its own that only the private network reaches, and
knows one path besides its health check, so nothing else of this server can be asked through it."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from http import HTTPStatus
from typing import Any

from django.db import DatabaseError, close_old_connections
from django.utils import timezone

from apps.calls.services.webhooks import MAX_BODY, UntrustedError, receive

logger = logging.getLogger(__name__)

WEBHOOK = "/internal/v1/media/webhook"
HEALTH = "/internal/health"
_MEDIA_TYPES = {"application/webhook+json", "application/json"}
# Set by proxies. The media server speaks to this port directly, so a request with one took another way in.
_FORWARDED = ("HTTP_X_FORWARDED_FOR", "HTTP_FORWARDED", "HTTP_X_FORWARDED_HOST", "HTTP_X_REAL_IP")

Environ = dict[str, Any]
StartResponse = Callable[..., Any]


def _refusal(environ: Environ) -> HTTPStatus | None:
    if any(name in environ for name in _FORWARDED):
        return HTTPStatus.FORBIDDEN
    if environ.get("PATH_INFO") != WEBHOOK:
        return HTTPStatus.NOT_FOUND
    if environ.get("REQUEST_METHOD") != "POST":
        return HTTPStatus.METHOD_NOT_ALLOWED
    if str(environ.get("CONTENT_TYPE", "")).partition(";")[0].strip().lower() not in _MEDIA_TYPES:
        return HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    return None


def _body(environ: Environ) -> bytes | None:
    try:
        size = int(environ.get("CONTENT_LENGTH") or -1)
    except ValueError:
        return None
    if not 0 < size <= MAX_BODY:
        return None
    body: bytes = environ["wsgi.input"].read(size)
    return body if len(body) == size else None


def _answer(environ: Environ) -> HTTPStatus:
    refusal = _refusal(environ)
    if refusal is not None:
        return refusal
    body = _body(environ)
    if body is None:
        return HTTPStatus.BAD_REQUEST
    close_old_connections()
    try:
        receive(str(environ.get("HTTP_AUTHORIZATION", "")), body, now=timezone.now())
    except UntrustedError as error:
        logger.warning("A media message was refused", extra={"event": "media_message_refused", "reason": str(error)})
        return HTTPStatus.UNAUTHORIZED
    except DatabaseError:
        logger.exception("A media message could not be kept", extra={"event": "media_message_failed"})
        return HTTPStatus.SERVICE_UNAVAILABLE
    finally:
        close_old_connections()
    return HTTPStatus.OK


def application(environ: Environ, start_response: StartResponse) -> Iterable[bytes]:
    is_health = environ.get("PATH_INFO") == HEALTH and environ.get("REQUEST_METHOD") in {"GET", "HEAD"}
    status = HTTPStatus.OK if is_health else _answer(environ)
    body = b"" if environ.get("REQUEST_METHOD") == "HEAD" else status.phrase.encode("ascii")
    headers = [("Content-Type", "text/plain"), ("Cache-Control", "no-store"), ("Content-Length", str(len(body)))]
    start_response(f"{status.value} {status.phrase}", headers)
    return [body]
