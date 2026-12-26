"""Telling open connections that something changed. A signal carries ids only and may be lost: whoever misses one finds
the same change by asking the API."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from enum import StrEnum
from functools import lru_cache, partial

import valkey
from django.conf import settings
from django.db import transaction

logger = logging.getLogger(__name__)
CHANNEL = "benems.live"
TIMEOUT_SECONDS = 1.0

Publish = Callable[[str], None]


class Signal(StrEnum):
    ROOM_CHANGED = "room_changed"
    # Every connection of the person, or of the one session or device named, closes.
    ACCESS_CHANGED = "access_changed"


def is_live() -> bool:
    return bool(settings.LIVE_SIGNALS_URL)


def _nowhere(message: str) -> None:
    """Without a message broker everyone asks the API instead."""


@lru_cache(maxsize=2)
def _publisher(url: str) -> Publish:
    if not url:
        return _nowhere
    client = valkey.Valkey.from_url(url, socket_timeout=TIMEOUT_SECONDS, socket_connect_timeout=TIMEOUT_SECONDS)

    def publish(message: str) -> None:
        client.publish(CHANNEL, message)

    return publish


def _send(message: str) -> None:
    try:
        _publisher(settings.LIVE_SIGNALS_URL)(message)
    except Exception:
        # What happened is saved already, and people find it by asking the API.
        logger.warning("A live signal was not sent", exc_info=True)


def announce(signal: Signal, ids: Mapping[str, str | list[str]]) -> None:
    """Once the transaction commits. Nothing is said about work that did not happen."""
    message = json.dumps({"signal": signal.value, **ids}, separators=(",", ":"))
    transaction.on_commit(partial(_send, message), robust=True)
