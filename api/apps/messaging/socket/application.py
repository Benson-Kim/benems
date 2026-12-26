"""Serves ``/ws/v1/chat``: tells browsers what is new in their rooms.

Everything here can also be read through the API. A browser that is turned away, or loses its connection, asks there.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import suppress
from typing import Any
from urllib.parse import parse_qs

import valkey.asyncio
from django.conf import settings
from django.db import DatabaseError
from django.http.request import split_domain_port, validate_host
from django.utils import timezone

from apps.messaging.socket.access import Credentials, admit
from apps.messaging.socket.connection import MISUSED, REVOKED, TRY_LATER, Connection, Receive, Send
from apps.messaging.socket.database import DatabaseThreads
from apps.messaging.socket.hub import Hub, Listen
from apps.platform.domain.errors import DomainError
from apps.platform.services.live_signals import CHANNEL

logger = logging.getLogger(__name__)

PATH = "/ws/v1/chat"
PROTOCOL = "benems.chat.v1"
# A browser cannot set headers on a socket, so it names its access among the protocols it offers.
GRANT_PREFIX = "grant."
MAX_PER_PERSON = 10
MAX_OPEN = 2000
QUIET_SECONDS = 20.0

Scope = Mapping[str, Any]


class Refused(Exception):
    pass


async def _signals() -> AsyncIterator[str | None]:
    """Gives None now and then while all is quiet, which shows that the broker can still be heard."""
    if not settings.LIVE_SIGNALS_URL:
        return
    client = valkey.asyncio.Valkey.from_url(
        settings.LIVE_SIGNALS_URL, socket_connect_timeout=5, health_check_interval=int(QUIET_SECONDS)
    )
    async with client, client.pubsub() as channel:
        await channel.subscribe(CHANNEL)
        while True:
            message = await channel.get_message(timeout=QUIET_SECONDS)
            if message is None or message["type"] == "message":
                yield message["data"].decode() if message else None
            elif message["type"] == "subscribe":
                yield None


def _one(headers: list[tuple[bytes, bytes]], name: bytes) -> str:
    found = [value for key, value in headers if key.lower() == name]
    if len(found) != 1:
        raise Refused(name.decode())
    return found[0].decode("latin-1")


def _check_origin(headers: list[tuple[bytes, bytes]]) -> None:
    """A page of another site could open this socket with the person's cookie, so only our own pages may."""
    host, origin = _one(headers, b"host"), _one(headers, b"origin")
    if not validate_host(split_domain_port(host)[0], settings.ALLOWED_HOSTS):
        raise Refused("host")
    own = {f"https://{host}"} if settings.SESSION_COOKIE_SECURE else {f"http://{host}", f"https://{host}"}
    if origin not in own | set(settings.CSRF_TRUSTED_ORIGINS):
        raise Refused("origin")


def _id(text: str) -> uuid.UUID:
    try:
        found = uuid.UUID(text)
    except ValueError:
        raise Refused("id") from None
    if str(found) != text.lower():
        raise Refused("id")
    return found


def read_credentials(scope: Scope) -> Credentials:
    headers = list(scope["headers"])
    _check_origin(headers)
    offered = scope.get("subprotocols") or []
    if PROTOCOL not in offered:
        raise Refused("protocol")
    grants = [item.removeprefix(GRANT_PREFIX) for item in offered if item.startswith(GRANT_PREFIX)]
    grants += [value.decode("latin-1") for key, value in headers if key.lower() == b"x-active-grant-id"]
    devices = parse_qs(scope["query_string"].decode("latin-1")).get("device_id", [])
    if len(grants) != 1 or len(devices) != 1:
        raise Refused("access")
    cookies = (part.strip().partition("=") for part in _one(headers, b"cookie").split(";"))
    sessions = [value for name, _, value in cookies if name == settings.SESSION_COOKIE_NAME]
    if len(sessions) != 1 or not sessions[0].isascii():
        raise Refused("cookie")
    return Credentials(sessions[0], _id(grants[0]), _id(devices[0]))


class SocketApplication:
    def __init__(self, listen: Listen = _signals) -> None:
        self.hub = Hub(listen)
        self.database = DatabaseThreads()
        self._open = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        match scope["type"]:
            case "lifespan":
                await self._live(receive, send)
            case "websocket":
                await self._connect(scope, receive, send)
            case "http":
                await self._answer(scope, send)

    async def _live(self, receive: Receive, send: Send) -> None:
        listening: asyncio.Task[None] | None = None
        while True:
            event = await receive()
            if event["type"] == "lifespan.startup":
                listening = asyncio.create_task(self.hub.run())
                await send({"type": "lifespan.startup.complete"})
            else:
                if listening is not None:
                    listening.cancel()
                    with suppress(asyncio.CancelledError):
                        await listening
                self.database.close()
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def _answer(self, scope: Scope, send: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        is_health = scope["path"] == "/health/live"
        headers = [(b"content-type", b"text/plain"), (b"cache-control", b"no-store")]
        await send({"type": "http.response.start", "status": 200 if is_health else 404, "headers": headers})
        await send({"type": "http.response.body", "body": b"ok" if is_health else b"Not found"})

    async def _connect(self, scope: Scope, receive: Receive, send: Send) -> None:
        await receive()
        try:
            if scope["path"] != PATH:
                raise Refused("path")
            credentials = read_credentials(scope)
        except Refused as refusal:
            logger.info("A connection was refused", extra={"reason": str(refusal)})
            # Closed before it was accepted, which the browser sees as a plain refusal.
            await send({"type": "websocket.close", "code": MISUSED})
            return
        await send({"type": "websocket.accept", "subprotocol": PROTOCOL})
        with suppress(OSError):
            await send({"type": "websocket.close", "code": await self._serve(credentials, receive, send)})

    async def _serve(self, credentials: Credentials, receive: Receive, send: Send) -> int:
        if not self.hub.is_listening or self._open >= MAX_OPEN:
            return TRY_LATER
        self._open += 1
        try:
            proven_from = self.hub.now()
            admission = await self.database.run(lambda: admit(credentials, timezone.now()))
            if self.hub.connections_of(admission.user_id) >= MAX_PER_PERSON:
                return TRY_LATER
            return await Connection(
                credentials,
                admission,
                proven_from,
                hub=self.hub,
                database=self.database,
                receive=receive,
                send=send,
            ).run()
        except DomainError:
            return REVOKED
        except DatabaseError:
            logger.warning("A connection could not be checked", exc_info=True)
            return TRY_LATER
        finally:
            self._open -= 1
