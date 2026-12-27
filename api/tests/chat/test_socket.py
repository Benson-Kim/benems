"""Open connections: who may have one, what it brings, and how fast it closes."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import pytest
from django.conf import settings as current_settings
from django.db import connection
from django.utils import timezone

from apps.identity.models import RoleGrant, UserSession
from apps.identity.services.sessions import revoke_all_sessions
from apps.messaging.services.chat import devices
from apps.messaging.socket import connection as rules
from apps.messaging.socket.application import MAX_PER_PERSON, PROTOCOL, SocketApplication
from apps.messaging.socket.database import MAX_CONNECTIONS, DatabaseThreads
from apps.messaging.socket.hub import Hub
from apps.platform.services import live_signals
from apps.platform.services.live_signals import Signal
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.chat.support import Device, colleagues, device_of, talk
from tests.people import signed_in

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.security_authz]


class Broker:
    """What the message broker would carry, kept in this process."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()

    async def listen(self) -> AsyncIterator[str | None]:
        yield None
        while True:
            yield await self.queue.get()


@dataclass
class Browser:
    app: SocketApplication
    session_key: str
    grant_id: uuid.UUID
    device: Device
    origin: str = "http://testserver"
    extra: tuple[tuple[bytes, bytes], ...] = ()
    frames: list[dict[str, Any]] = field(default_factory=list)
    code: int | None = None
    accepted: bool = False
    _in: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)

    async def _send(self, event: dict[str, Any]) -> None:
        if event["type"] == "websocket.accept":
            self.accepted = True
        elif event["type"] == "websocket.close":
            self.code = event["code"]
        else:
            self.frames.append(json.loads(event["text"]))

    def tell(self, **frame: object) -> None:
        self._in.put_nowait({"type": "websocket.receive", "text": json.dumps(frame)})

    def leave(self) -> None:
        self._in.put_nowait({"type": "websocket.disconnect", "code": 1000})

    async def open(self) -> None:
        self._in.put_nowait({"type": "websocket.connect"})
        cookie = f"{current_settings.SESSION_COOKIE_NAME}={self.session_key}"
        headers = [(b"host", b"testserver"), (b"origin", self.origin.encode()), (b"cookie", cookie.encode())]
        scope = {
            "type": "websocket",
            "path": "/ws/v1/chat",
            "query_string": f"device_id={self.device.id}".encode(),
            "headers": [*headers, *self.extra],
            "subprotocols": [PROTOCOL, f"grant.{self.grant_id}"],
        }
        await self.app(scope, self._in.get, self._send)


async def until(met: Callable[[], bool], seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while not met():
        assert time.monotonic() < deadline, "It never happened."
        await asyncio.sleep(0.01)


def browser_of(app: SocketApplication, device: Device, **more: Any) -> Browser:
    client = signed_in(device.user)
    with rls_transaction(SYSTEM_CONTEXT):
        chosen = RoleGrant.objects.get(user=device.user)
    return Browser(app, str(client.session.session_key), chosen.pk, device, **more)


def play(scene: Callable[[SocketApplication, Broker], Awaitable[None]]) -> None:
    async def run() -> None:
        broker = Broker()
        app = SocketApplication(broker.listen)
        listening = asyncio.create_task(app.hub.run())
        await until(lambda: app.hub.is_listening)
        try:
            await scene(app, broker)
        finally:
            listening.cancel()
            app.database.close()

    asyncio.run(run())


@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch, settings: Any) -> list[str]:
    settings.LIVE_SIGNALS_URL = "valkey://nowhere.invalid"
    sent: list[str] = []
    monkeypatch.setattr(live_signals, "_publisher", lambda url: sent.append)
    return sent


def test_people_do_not_wait_for_a_broker_that_just_failed(monkeypatch: pytest.MonkeyPatch, settings: Any) -> None:
    settings.LIVE_SIGNALS_URL = "valkey://nowhere.invalid"
    tried: list[str] = []
    clock = [1000.0]

    def fail(message: str) -> None:
        tried.append(json.loads(message)["signal"])
        raise OSError("The broker is down.")

    monkeypatch.setattr(live_signals, "_publisher", lambda url: fail)
    monkeypatch.setattr(live_signals, "monotonic", lambda: clock[0])
    monkeypatch.setattr(live_signals, "_quiet_until", 0.0)
    for _ in range(3):
        live_signals.announce(Signal.ROOM_CHANGED, {"room_id": "r"})
    assert tried == ["room_changed"]
    # Closing the connections of someone who lost access is always tried
    live_signals.announce(Signal.ACCESS_CHANGED, {"user_id": "u"})
    clock[0] += live_signals.QUIET_SECONDS + 1
    live_signals.announce(Signal.ROOM_CHANGED, {"room_id": "r"})
    assert tried == ["room_changed", "access_changed", "room_changed"]


def test_a_message_reaches_an_open_connection(heard: list[str]) -> None:
    one, two = colleagues()
    room = talk(one, two)

    async def scene(app: SocketApplication, broker: Broker) -> None:
        browser = await asyncio.to_thread(browser_of, app, two)
        open_one = asyncio.create_task(browser.open())
        await until(lambda: app.hub.connections_of(two.user.pk) == 1)
        browser.tell(type="follow", room_id=str(room.room_id), after_seq=1)
        await until(lambda: len(browser.frames) == 1)
        heard.clear()
        sent, _ = await asyncio.to_thread(room.say, one)
        assert [json.loads(item)["signal"] for item in heard] == ["room_changed"]
        broker.queue.put_nowait(heard[0])
        await until(lambda: any(frame.get("items") for frame in browser.frames))
        items = [item for frame in browser.frames for item in frame.get("items", ())]
        assert [item["id"] for item in items] == [str(sent.id)]
        browser.leave()
        await open_one
        assert app.hub.connections_of(two.user.pk) == 0

    play(scene)


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "https://elsewhere.example"},
        {"origin": "null"},
        {"extra": ((b"origin", b"http://testserver"),)},
        {"extra": ((b"x-active-grant-id", str(uuid.uuid4()).encode()),)},
    ],
)
def test_a_page_of_another_site_or_an_unclear_request_is_refused_before_it_opens(change: dict[str, Any]) -> None:
    one, _ = colleagues()

    async def scene(app: SocketApplication, _: Broker) -> None:
        browser = await asyncio.to_thread(lambda: browser_of(app, one, **change))
        await browser.open()
        assert not browser.accepted
        assert browser.code == rules.MISUSED

    play(scene)


def test_a_session_an_access_or_a_device_of_someone_else_does_not_open_one() -> None:
    one, two = colleagues()

    async def scene(app: SocketApplication, _: Broker) -> None:
        own = await asyncio.to_thread(browser_of, app, one)
        other = await asyncio.to_thread(browser_of, app, two)
        for bad in (
            Browser(app, "unknown", own.grant_id, one),
            Browser(app, own.session_key, other.grant_id, one),
            Browser(app, own.session_key, own.grant_id, two),
        ):
            await bad.open()
            assert (bad.code, bad.frames) == (rules.REVOKED, [])

    play(scene)


def test_a_revoked_connection_gets_nothing_more_even_what_was_ready_to_go(heard: list[str]) -> None:
    one, two = colleagues()
    room = talk(one, two)

    async def scene(app: SocketApplication, broker: Broker) -> None:
        browser = await asyncio.to_thread(browser_of, app, two)
        opened = asyncio.create_task(browser.open())
        await until(lambda: app.hub.connections_of(two.user.pk) == 1)
        browser.tell(type="follow", room_id=str(room.room_id), after_seq=0)
        await until(lambda: bool(browser.frames))
        await asyncio.to_thread(room.say, one)
        heard.clear()

        def end() -> None:
            with rls_transaction(SYSTEM_CONTEXT):
                revoke_all_sessions(two.user, "user_disabled", now=timezone.now())

        await asyncio.to_thread(end)
        (revocation,) = heard
        assert json.loads(revocation)["signal"] == Signal.ACCESS_CHANGED
        browser.frames.clear()
        # The message is heard first and is being read when the revocation arrives.
        room_changed = {"signal": "room_changed", "room_id": str(room.room_id), "user_ids": [str(two.user.pk)]}
        broker.queue.put_nowait(json.dumps(room_changed))
        broker.queue.put_nowait(revocation)
        await asyncio.wait_for(opened, 10)
        assert browser.code == rules.REVOKED
        assert browser.frames == []

    play(scene)


def test_a_change_heard_while_a_connection_was_proving_itself_still_counts() -> None:
    class One:
        user_id, session_id, device_id, proven_from = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), 10.0

        def room_changed(self, room_id: uuid.UUID) -> None: ...

        def wake(self) -> None: ...

    at = 9.0
    hub = Hub(lambda: Broker().listen(), clock=lambda: at)
    late = One()
    hub.hear(json.dumps({"signal": "access_changed", "session_id": str(late.session_id)}))
    assert not hub.is_revoked(late)
    at = 11.0
    hub.hear(json.dumps({"signal": "access_changed", "user_id": str(late.user_id)}))
    assert hub.is_revoked(late)
    hub.hear("not a signal")


def test_a_removed_device_is_cut_off_at_once_and_the_persons_other_one_is_not(heard: list[str]) -> None:
    one, two = colleagues()
    spare = device_of(two.user)
    room = talk(one, two)

    async def scene(app: SocketApplication, broker: Broker) -> None:
        kept = await asyncio.to_thread(browser_of, app, two)
        lost = Browser(app, kept.session_key, kept.grant_id, spare)
        opened = [asyncio.create_task(item.open()) for item in (kept, lost)]
        await until(lambda: app.hub.connections_of(two.user.pk) == 2)
        heard.clear()
        await asyncio.to_thread(lambda: devices.revoke_device(two.user, spare.id, now=timezone.now()))
        # What was not heard yet is found by the next read.
        lost.tell(type="follow", room_id=str(room.room_id), after_seq=0)
        await asyncio.wait_for(opened[1], 10)
        assert (lost.code, lost.frames) == (rules.REVOKED, [])
        (revocation,) = [item for item in heard if json.loads(item)["signal"] == Signal.ACCESS_CHANGED]
        assert json.loads(revocation)["device_id"] == str(spare.id)
        broker.queue.put_nowait(revocation)
        kept.tell(type="follow", room_id=str(room.room_id), after_seq=0)
        await until(lambda: bool(kept.frames))
        kept.leave()
        await opened[0]

    play(scene)


def test_a_connection_hears_nothing_of_a_room_its_access_does_not_open(heard: list[str]) -> None:
    one, two = colleagues()
    third, _ = colleagues()
    room = talk(one, two)

    async def scene(app: SocketApplication, broker: Broker) -> None:
        browser = await asyncio.to_thread(browser_of, app, third)
        opened = asyncio.create_task(browser.open())
        await until(lambda: app.hub.connections_of(third.user.pk) == 1)
        for room_id in (uuid.uuid4(), room.room_id):
            told = {"signal": "room_changed", "room_id": str(room_id), "user_ids": [str(third.user.pk)]}
            broker.queue.put_nowait(json.dumps(told))
        await asyncio.sleep(0.5)
        assert (browser.frames, browser.code) == ([], None)
        browser.leave()
        await opened

    play(scene)


def test_access_that_ended_without_a_signal_is_found_by_the_regular_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "RECHECK_SECONDS", (0.05, 0.1))
    one, _ = colleagues()

    async def scene(app: SocketApplication, _: Broker) -> None:
        browser = await asyncio.to_thread(browser_of, app, one)
        opened = asyncio.create_task(browser.open())
        await until(lambda: app.hub.connections_of(one.user.pk) == 1)

        def idle() -> None:
            with rls_transaction(SYSTEM_CONTEXT):
                UserSession.objects.filter(user=one.user).update(last_seen_at=timezone.now() - timedelta(hours=2))

        await asyncio.to_thread(idle)
        await asyncio.wait_for(opened, 10)
        assert browser.code == rules.REVOKED

    play(scene)


def test_the_regular_check_does_not_keep_an_idle_session_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "RECHECK_SECONDS", (0.02, 0.03))
    one, _ = colleagues()

    def last_seen() -> object:
        with rls_transaction(SYSTEM_CONTEXT):
            return UserSession.objects.get(user=one.user).last_seen_at

    async def scene(app: SocketApplication, _: Broker) -> None:
        browser = await asyncio.to_thread(browser_of, app, one)

        def earlier() -> None:
            with rls_transaction(SYSTEM_CONTEXT):
                UserSession.objects.filter(user=one.user).update(last_seen_at=timezone.now() - timedelta(minutes=30))

        await asyncio.to_thread(earlier)
        before = await asyncio.to_thread(last_seen)
        opened = asyncio.create_task(browser.open())
        await asyncio.sleep(0.5)
        browser.leave()
        await opened
        assert await asyncio.to_thread(last_seen) == before

    play(scene)


def test_without_a_broker_connections_are_told_to_ask_the_api() -> None:
    one, _ = colleagues()

    async def scene() -> None:
        app = SocketApplication(Broker().listen)
        browser = await asyncio.to_thread(browser_of, app, one)
        await browser.open()
        assert browser.code == rules.TRY_LATER
        app.database.close()

    asyncio.run(scene())


@pytest.mark.parametrize("frame", ["[]", "{}", '{"type":"follow","room_id":"x","after_seq":0}', '{"type":"other"}'])
def test_a_frame_that_makes_no_sense_closes_the_connection(frame: str) -> None:
    one, _ = colleagues()

    async def scene(app: SocketApplication, _: Broker) -> None:
        browser = await asyncio.to_thread(browser_of, app, one)
        opened = asyncio.create_task(browser.open())
        await until(lambda: app.hub.connections_of(one.user.pk) == 1)
        browser._in.put_nowait({"type": "websocket.receive", "text": frame})
        await asyncio.wait_for(opened, 10)
        assert browser.code == rules.MISUSED

    play(scene)


class CountedThreads(DatabaseThreads):
    """Counts how many calls use the database at once."""

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._now = self.most = self.total = 0
        self._opened: set[int] = set()

    async def run[T](self, call: Callable[[], T]) -> T:
        def counted() -> T:
            with self._lock:
                self._now += 1
                self.total += 1
                self.most = max(self.most, self._now)
            try:
                return call()
            finally:
                with self._lock:
                    self._now -= 1
                    if connection.vendor == "postgresql":
                        self._opened.add(connection.connection.info.backend_pid)

        return await super().run(counted)

    def still_open(self) -> int:
        """As the database itself counts them."""
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE pid = ANY(%s)", [list(self._opened)])
            return int(cursor.fetchone()[0])


def test_two_hundred_connections_share_ten_database_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("apps.messaging.socket.application.MAX_PER_PERSON", 200)
    one, two = colleagues()
    room = talk(one, two)
    assert MAX_PER_PERSON == 10

    async def scene(app: SocketApplication, broker: Broker) -> None:
        app.database = counted = CountedThreads()
        kept = [await asyncio.to_thread(browser_of, app, who) for who in (one, two)]
        browsers = [
            Browser(app, kept[at % 2].session_key, kept[at % 2].grant_id, kept[at % 2].device) for at in range(200)
        ]
        opened = [asyncio.create_task(item.open()) for item in browsers]
        await until(lambda: sum(app.hub.connections_of(who.user.pk) for who in (one, two)) == 200, 60)
        for item in browsers:
            item.tell(type="follow", room_id=str(room.room_id), after_seq=0)
        await until(lambda: all(item.frames for item in browsers), 60)
        assert counted.total >= 400
        assert 1 < counted.most <= MAX_CONNECTIONS
        if connection.vendor == "postgresql":
            assert 0 < await asyncio.to_thread(counted.still_open) <= MAX_CONNECTIONS
        for item in browsers:
            item.leave()
        await asyncio.gather(*opened)

    play(scene)
