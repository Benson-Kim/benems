"""One open connection: what it follows, what it is sent, and when it closes."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import uuid
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from typing import Any

from django.utils import timezone

from apps.messaging.api.chat_schemas import EnvelopeResponse
from apps.messaging.api.chat_views import shown_envelope
from apps.messaging.socket.access import Admission, Credentials, admit, envelopes_after, require_room
from apps.messaging.socket.database import DatabaseThreads
from apps.messaging.socket.hub import Hub
from apps.platform.domain.errors import DomainError, NotFoundError

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 25.0
MISSED_HEARTBEATS = 2
RECHECK_SECONDS = (45.0, 75.0)
MAX_FOLLOWED = 500
MAX_FRAME = 4096
# Frames a client may send at once, and how many more it earns each second.
BURST, PER_SECOND = 600.0, 10.0

GONE = 1000
REVOKED = 4401
MISUSED = 1008
TRY_LATER = 1013

Receive = Callable[[], Awaitable[Mapping[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


class Closed(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


class Connection:
    def __init__(
        self,
        credentials: Credentials,
        admission: Admission,
        proven_from: float,
        *,
        hub: Hub,
        database: DatabaseThreads,
        receive: Receive,
        send: Send,
    ) -> None:
        self.user_id = admission.user_id
        self.session_id = admission.session_id
        self.device_id = admission.device_id
        self.proven_from = proven_from
        self._credentials = credentials
        self._hub = hub
        self._database = database
        self._receive = receive
        self._send = send
        self._followed: dict[uuid.UUID, int] = {}
        self._changed: set[uuid.UUID] = set()
        self._woken = asyncio.Event()
        self._sending = asyncio.Lock()
        self._heard_at = hub.now()
        self._allowance, self._counted_at = BURST, hub.now()

    # What the hub calls

    def room_changed(self, room_id: uuid.UUID) -> None:
        self._changed.add(room_id)
        self._woken.set()

    def wake(self) -> None:
        self._woken.set()

    # What runs while the connection is open

    async def run(self) -> int:
        """The code to close with."""
        self._hub.add(self)
        jobs = [asyncio.create_task(job()) for job in (self._listen, self._deliver, self._beat, self._recheck)]
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                failure = job.exception()
                if isinstance(failure, Closed):
                    return failure.code
                if isinstance(failure, OSError):
                    return GONE
                if failure is not None:
                    logger.error("A connection failed", exc_info=failure)
            return TRY_LATER
        finally:
            self._hub.remove(self)
            for job in jobs:
                job.cancel()
            for job in jobs:
                with suppress(asyncio.CancelledError, Exception):
                    await job

    def _check(self) -> None:
        if self._hub.is_revoked(self):
            raise Closed(REVOKED)
        if not self._hub.is_listening:
            raise Closed(TRY_LATER)

    async def send(self, frame: dict[str, Any]) -> None:
        text = json.dumps(frame, separators=(",", ":"))
        async with self._sending:
            # Nothing may wait between this check and the send, or a revocation could slip in between them.
            self._check()
            await self._send({"type": "websocket.send", "text": text})

    async def _listen(self) -> None:
        while True:
            event = await self._receive()
            if event["type"] == "websocket.disconnect":
                raise Closed(GONE)
            self._count_frame()
            self._take(event.get("text"))

    def _count_frame(self) -> None:
        now = self._hub.now()
        self._allowance = min(BURST, self._allowance + (now - self._counted_at) * PER_SECOND) - 1
        self._counted_at = now
        if self._allowance < 0:
            raise Closed(MISUSED)

    def _take(self, text: object) -> None:
        try:
            if not isinstance(text, str) or len(text) > MAX_FRAME:
                raise ValueError
            frame = json.loads(text)
            kind = frame["type"]
            if kind == "follow":
                room_id, after_seq = uuid.UUID(frame["room_id"]), frame["after_seq"]
                if type(after_seq) is not int or after_seq < 0:
                    raise ValueError
                if room_id not in self._followed and len(self._followed) >= MAX_FOLLOWED:
                    raise ValueError
                self._followed[room_id] = after_seq
                self.room_changed(room_id)
            elif kind == "unfollow":
                self._followed.pop(uuid.UUID(frame["room_id"]), None)
            elif kind != "pong":
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError):
            raise Closed(MISUSED) from None
        self._heard_at = self._hub.now()

    async def _deliver(self) -> None:
        while True:
            await self._woken.wait()
            self._woken.clear()
            self._check()
            while self._changed:
                await self._deliver_room(self._changed.pop())

    async def _deliver_room(self, room_id: uuid.UUID) -> None:
        after_seq = self._followed.get(room_id)
        if after_seq is None:
            # Someone in the room under another access than the one this connection was opened with hears nothing of it.
            with suppress(NotFoundError):
                await self._ask(lambda: require_room(self._credentials, room_id, timezone.now()))
                await self.send({"type": "room", "room_id": str(room_id)})
            return
        try:
            found = await self._ask(lambda: envelopes_after(self._credentials, room_id, after_seq, timezone.now()))
        except NotFoundError:
            self._followed.pop(room_id, None)
            await self.send({"type": "gone", "room_id": str(room_id)})
            return
        shown: list[EnvelopeResponse] = [shown_envelope(item) for item in found.items]
        # A change that added no message, such as a new member, is told as well.
        items = [item.model_dump(mode="json") for item in shown]
        await self.send({"type": "envelopes", "room_id": str(room_id), "items": items})
        if found.items and self._followed.get(room_id) == after_seq:
            self._followed[room_id] = found.items[-1].room_seq
        if found.has_more:
            self.room_changed(room_id)

    async def _ask[T](self, call: Callable[[], T]) -> T:
        try:
            return await self._database.run(call)
        except NotFoundError:
            raise
        except DomainError:
            raise Closed(REVOKED) from None

    async def _beat(self) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            if self._hub.now() - self._heard_at > MISSED_HEARTBEATS * HEARTBEAT_SECONDS + 5:
                raise Closed(TRY_LATER)
            await self.send({"type": "ping"})

    async def _recheck(self) -> None:
        """Finds what no signal told, such as access that ended by its date. The wait varies so that connections opened
        together do not all ask together."""
        while True:
            await asyncio.sleep(random.uniform(*RECHECK_SECONDS))  # noqa: S311 (spreads load, guards nothing)
            await self._prove()

    async def _prove(self) -> None:
        proven_from = self._hub.now()
        try:
            await self._database.run(lambda: admit(self._credentials, timezone.now()))
        except DomainError:
            raise Closed(REVOKED) from None
        self._check()
        self.proven_from = proven_from
