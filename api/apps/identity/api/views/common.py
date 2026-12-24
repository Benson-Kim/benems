"""What the resource modules share: paging, and the keys that rate limits count by."""

from __future__ import annotations

from django.http import HttpRequest

from apps.identity.api import schemas as s
from apps.identity.api.decorators import current_user
from apps.identity.api.routing import parse_query
from apps.platform.services.paging import Page
from apps.platform.services.ratelimit import extract_client_ip, hash_ip

HOUR = 3600


def client_key(request: HttpRequest) -> str:
    return hash_ip(extract_client_ip(request))


def requester_key(request: HttpRequest) -> str:
    return str(current_user(request).pk)


def page_of(request: HttpRequest) -> Page:
    query = parse_query(request, s.PageQuery)
    return Page(offset=query.offset, limit=query.limit)
