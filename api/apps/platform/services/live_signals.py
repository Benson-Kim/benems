"""Telling open connections that something changed. A signal carries ids only and may be lost: whoever misses one finds
the same change by asking the API."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from enum import StrEnum
from functools import lru_cache, partial
from time import monotonic

import valkey
from django.conf import settings
from django.db import transaction

logger = logging.getLogger(__name__)
CHANNEL = "benems.live"
TIMEOUT_SECONDS = 1.0
# After a failure, so that a broker that is down does not hold up every request in turn.
QUIET_SECONDS = 10.0
_quiet_until = 0.0

Publish = Callable[[str], None]
# Takes the ids a signal carries.
Reaction = Callable[[Mapping[str, str | list[str]]], None]


class Signal(StrEnum):
    ROOM_CHANGED = "room_changed"
    # Every connection of the person, or of the one session or device named, closes.
    ACCESS_CHANGED = "access_changed"


_reactions: dict[Signal, list[Reaction]] = {}


def react(signal: Signal, reaction: Reaction) -> None:
    """Have this server itself act on a signal, once the transaction that announced it commits. It works without a
    broker too. Each app registers when it starts."""
    _reactions.setdefault(signal, []).append(reaction)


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


def _send(signal: Signal, message: str) -> None:
    global _quiet_until
    # Someone who lost access must go at once, so that is always tried.
    if signal != Signal.ACCESS_CHANGED and monotonic() < _quiet_until:
        return
    try:
        _publisher(settings.LIVE_SIGNALS_URL)(message)
    except Exception:
        _quiet_until = monotonic() + QUIET_SECONDS
        # What happened is saved already, and people find it by asking the API.
        logger.warning("A live signal was not sent", exc_info=True)


def announce(signal: Signal, ids: Mapping[str, str | list[str]]) -> None:
    """Once the transaction commits. Nothing is said about work that did not happen."""
    message = json.dumps({"signal": signal.value, **ids}, separators=(",", ":"))
    transaction.on_commit(partial(_send, signal, message), robust=True)
    for reaction in _reactions.get(signal, ()):
        transaction.on_commit(partial(reaction, dict(ids)), robust=True)
