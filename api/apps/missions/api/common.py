"""What every programme view shares."""

from __future__ import annotations

from apps.identity.api.endpoints import RateLimit
from apps.identity.api.schemas import CursorQuery
from apps.missions.selectors.queries import PageAsk

TAG = "missions"
MINUTE = 60
HOUR = 3600

WRITES = RateLimit("missions-write", 120, MINUTE)
DECISIONS = RateLimit("missions-decide", 30, HOUR)
PACKS = RateLimit("missions-pack", 20, HOUR)
DOWNLOADS_PER_HOUR = 30


def page_of(query: CursorQuery) -> PageAsk:
    return PageAsk(cursor=query.cursor, limit=query.limit)
