"""Hears what changed and wakes the connections it concerns.

What was revoked is remembered with the moment it was heard. A connection that began to prove itself before that moment
counts as revoked, even when its proof was read from the database just before the change.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from typing import Protocol

from apps.platform.services.live_signals import Signal

logger = logging.getLogger(__name__)
REMEMBER_SECONDS = 600.0
RETRY_SECONDS = 5.0

Listen = Callable[[], AsyncIterator[str | None]]


class Listener(Protocol):
    user_id: uuid.UUID
    session_id: uuid.UUID
    device_id: uuid.UUID
    proven_from: float

    def room_changed(self, room_id: uuid.UUID) -> None: ...

    def wake(self) -> None: ...


def _names(listener: Listener) -> tuple[uuid.UUID, ...]:
    """Whatever may be revoked under it."""
    return listener.user_id, listener.session_id, listener.device_id


class Hub:
    def __init__(self, listen: Listen, clock: Callable[[], float] = time.monotonic) -> None:
        self._listen = listen
        self._clock = clock
        self._by_user: dict[uuid.UUID, set[Listener]] = defaultdict(set)
        self._revoked: dict[uuid.UUID, float] = {}
        self.is_listening = False

    def now(self) -> float:
        return self._clock()

    def connections_of(self, user_id: uuid.UUID) -> int:
        return len(self._by_user.get(user_id, ()))

    def add(self, listener: Listener) -> None:
        self._by_user[listener.user_id].add(listener)

    def remove(self, listener: Listener) -> None:
        mine = self._by_user.get(listener.user_id)
        if mine is not None:
            mine.discard(listener)
            if not mine:
                del self._by_user[listener.user_id]

    def is_revoked(self, listener: Listener) -> bool:
        return any(self._revoked.get(name, float("-inf")) >= listener.proven_from for name in _names(listener))

    def hear(self, message: str) -> None:
        try:
            said = json.loads(message)
            signal = Signal(said["signal"])
            if signal == Signal.ROOM_CHANGED:
                self._tell_room(uuid.UUID(said["room_id"]), [uuid.UUID(one) for one in said["user_ids"]])
            else:
                self._revoke(uuid.UUID(said.get("user_id") or said.get("session_id") or said["device_id"]))
        except (KeyError, TypeError, ValueError):
            logger.warning("A live signal could not be read")

    def _tell_room(self, room_id: uuid.UUID, user_ids: list[uuid.UUID]) -> None:
        for user_id in user_ids:
            for listener in self._by_user.get(user_id, ()):
                listener.room_changed(room_id)

    def _revoke(self, name: uuid.UUID) -> None:
        now = self._clock()
        self._revoked = {key: at for key, at in self._revoked.items() if at > now - REMEMBER_SECONDS}
        self._revoked[name] = now
        self._wake_all(lambda listener: name in _names(listener))

    def _wake_all(self, concerned: Callable[[Listener], bool] = lambda _: True) -> None:
        for mine in list(self._by_user.values()):
            for listener in list(mine):
                if concerned(listener):
                    listener.wake()

    async def run(self) -> None:
        """Listens for as long as the service runs. While nothing can be heard, connections close and ask the API."""
        while True:
            try:
                async for message in self._listen():
                    self.is_listening = True
                    if message is not None:
                        self.hear(message)
            except Exception:
                logger.warning("Live signals cannot be heard", exc_info=True)
            self.is_listening = False
            self._wake_all()
            with suppress(asyncio.CancelledError):
                await asyncio.sleep(RETRY_SECONDS)
                continue
            return
