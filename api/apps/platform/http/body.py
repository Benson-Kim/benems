"""One size limit for every JSON request body, applied while it is read. An endpoint may declare a larger one."""

from __future__ import annotations

from django.http import HttpRequest, UnreadablePostError

from apps.platform.domain.errors import ValidationError

MAX_BODY_BYTES = 64 * 1024
_LIMIT = "json_body_limit"


def allow_body(request: HttpRequest, limit: int) -> None:
    """Call before the body is read. It holds for whoever reads the body of this request afterwards."""
    setattr(request, _LIMIT, limit)


def _declared_length(request: HttpRequest) -> int:
    try:
        declared = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        raise ValidationError("The Content-Length header is not a number.") from None
    if declared < 0:
        raise ValidationError("The Content-Length header must not be negative.")
    return declared


def read_body(request: HttpRequest) -> bytes:
    """The raw body, refused from its declared length before it is read, and again if more arrives.
    The bytes stay on the request, so ``request.body`` returns them afterwards."""
    too_large = ValidationError("The request body is too large.")
    limit: int = getattr(request, _LIMIT, MAX_BODY_BYTES)
    if _declared_length(request) > limit:
        raise too_large
    if not hasattr(request, "_body"):
        try:
            request._body = request.read(limit + 1)
        except UnreadablePostError:
            raise ValidationError("The request body could not be read.") from None
    if len(request.body) > limit:
        raise too_large
    return request.body


def read_json_body(request: HttpRequest) -> bytes:
    body = read_body(request)
    if body and request.content_type != "application/json":
        raise ValidationError("Send the request body as application/json.")
    return body
