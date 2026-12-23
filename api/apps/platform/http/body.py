"""One size limit for every JSON request body, applied while it is read."""

from __future__ import annotations

from django.http import HttpRequest, UnreadablePostError

from apps.platform.domain.errors import ValidationError

MAX_BODY_BYTES = 64 * 1024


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
    if _declared_length(request) > MAX_BODY_BYTES:
        raise too_large
    if not hasattr(request, "_body"):
        try:
            request._body = request.read(MAX_BODY_BYTES + 1)
        except UnreadablePostError:
            raise ValidationError("The request body could not be read.") from None
    if len(request.body) > MAX_BODY_BYTES:
        raise too_large
    return request.body


def read_json_body(request: HttpRequest) -> bytes:
    body = read_body(request)
    if body and request.content_type != "application/json":
        raise ValidationError("Send the request body as application/json.")
    return body
