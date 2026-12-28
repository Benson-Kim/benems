"""The door for the media server: what gets through it, and what does not."""

from __future__ import annotations

import base64
import io
import json
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.db import DatabaseError
from django.utils import timezone

from apps.calls.api import internal
from apps.calls.domain.call_rules import CallState, ParticipantState
from apps.calls.models import WebhookReceipt
from apps.calls.services import watching, webhooks
from apps.calls.services.webhooks import UntrustedError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, message, plain_call, signed, tell

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


@pytest.fixture(autouse=True)
def _keep_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """The door closes old connections, and the test's own is one."""
    monkeypatch.setattr(internal, "close_old_connections", lambda: None)


def _knock(body: bytes, token: str = "", **environ: Any) -> int:
    asked = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": internal.WEBHOOK,
        "CONTENT_TYPE": "application/webhook+json",
        "CONTENT_LENGTH": str(len(body)),
        "HTTP_AUTHORIZATION": token,
        "wsgi.input": io.BytesIO(body),
        **environ,
    }
    said: list[str] = []
    b"".join(internal.application(asked, lambda status, headers: said.append(status)))
    return int(said[0].split()[0])


def _body(event: str = "room_started", room: str = "call-x") -> bytes:
    return json.dumps(message(event, room)).encode("utf-8")


def test_a_signed_message_is_acted_on_once(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media)
    call.join(one)
    call.token(one)
    present = media.connect(call.room, f"{one.user.pk}:{one.id}")
    body = json.dumps(message("participant_joined", call.room, present)).encode("utf-8")
    assert _knock(body, signed(body)) == 200
    assert call.person(one).state == ParticipantState.CONNECTED
    assert call.row().state == CallState.LIVE
    call.drop(one)
    # The same message again, signed afresh, brings nobody back.
    assert _knock(body, signed(body)) == 200
    assert call.person(one).state == ParticipantState.LEFT
    with rls_transaction(SYSTEM_CONTEXT):
        kept = WebhookReceipt.objects.values()
    assert str(one.user.pk) not in str(list(kept))
    assert call.room not in str(list(kept))


def test_late_news_of_an_earlier_connection_changes_nothing(media: FakeMediaServer) -> None:
    call, one, _two = plain_call(media)
    (old,) = call.connect(one)
    call.token(one)
    call.arrive(one)
    tell("participant_left", call.room, old)
    assert call.person(one).state == ParticipantState.CONNECTED


def test_someone_who_connects_again_at_once_stays_in(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    old, _ = call.connect(one, two)
    call.token(one)
    tell("participant_left", call.room, old)
    assert call.person(one).state == ParticipantState.ADMITTED
    media.asked.clear()
    new = call.arrive(one)
    assert (call.person(one).state, call.person(one).media_session) == (ParticipantState.CONNECTED, new.sid)
    assert media.times("remove") == 0


def test_someone_who_does_not_come_back_loses_their_place(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    old, _ = call.connect(one, two)
    call.token(one)
    media.rooms[call.room].pop(old.identity)
    tell("participant_left", call.room, old)
    now = timezone.now()
    watching.check_calls(now + timedelta(seconds=10))
    assert call.person(one).state == ParticipantState.ADMITTED
    watching.check_calls(now + timedelta(seconds=60))
    assert call.person(one).state == ParticipantState.LEFT


def test_a_token_that_was_used_brings_nobody_back(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    call.drop(one)
    assert call.person(one).state == ParticipantState.LEFT


@pytest.mark.parametrize("told_by", ["a message", "a list"])
def test_late_news_that_an_ended_connection_opened_counts_for_nothing(told_by: str, media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    old, _ = call.connect(one, two)
    call.token(one)
    tell("participant_left", call.room, old)
    if told_by == "a message":
        tell("participant_joined", call.room, old)
    else:
        watching.check_calls(timezone.now())
    assert call.person(one).state == ParticipantState.ADMITTED


@pytest.mark.parametrize("header", ["X_FORWARDED_FOR", "FORWARDED", "X_REAL_IP", "X_FORWARDED_HOST"])
def test_a_request_that_came_through_a_proxy_is_refused(header: str) -> None:
    body = _body()
    assert _knock(body, signed(body), **{f"HTTP_{header}": "10.0.0.1"}) == 403


def test_the_door_knows_one_path(media: FakeMediaServer) -> None:
    body = _body()
    assert _knock(b"", PATH_INFO="/internal/health", REQUEST_METHOD="GET") == 200
    assert _knock(body, signed(body), PATH_INFO="/api/v1/me") == 404
    assert _knock(body, signed(body), REQUEST_METHOD="GET") == 405
    assert _knock(body, signed(body), CONTENT_TYPE="text/plain") == 415
    assert _knock(body, signed(body), CONTENT_LENGTH=str(10**9)) == 400
    assert _knock(body, signed(body), CONTENT_LENGTH="many") == 400


def test_the_public_server_does_not_serve_the_door(client: Any) -> None:
    assert client.post(internal.WEBHOOK, data=b"{}", content_type="application/json").status_code == 404


def _unsigned(claims: dict[str, Any], algorithm: str = "none") -> str:
    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    return f"{part({'alg': algorithm})}.{part(claims)}."


def _refusals(now: datetime) -> dict[str, tuple[bytes, str]]:
    body = _body()
    at = int(now.timestamp())
    good = signed(body, now)
    head, claims, mark = good.split(".")
    return {
        "another body": (_body("room_finished"), good),
        "signed long ago": (body, signed(body, now - timedelta(seconds=31))),
        "signed ahead of time": (body, signed(body, now + timedelta(seconds=31))),
        "good for too long": (body, signed(body, now, exp=at + 301)),
        "no end": (body, signed(body, now, exp=None)),
        "no start": (body, signed(body, now, iat=None, nbf=None)),
        "another issuer": (body, good.replace(claims, signed(body, now, sub="x").split(".")[1])),
        "a changed signature": (body, f"{head}.{claims}.{'A' * len(mark)}"),
        "no signature": (body, _unsigned({"iss": "test", "iat": at, "exp": at + 60})),
        "nothing": (body, ""),
        "noise": (body, "é.é.é"),
        "no digest": (body, signed(body, now, sha256="")),
    }


@pytest.mark.parametrize("name", sorted(_refusals(timezone.now())))
def test_a_message_that_cannot_be_trusted_is_refused(name: str, media: FakeMediaServer) -> None:
    body, token = _refusals(timezone.now())[name]
    assert _knock(body, token) == 401
    with rls_transaction(SYSTEM_CONTEXT):
        assert not WebhookReceipt.objects.exists()


@pytest.mark.parametrize("body", [b"[]", b"{}", b"{", b'{"id": "x", "event": "y"}', b'{"id":"EV_1234","event":"A B"}'])
def test_a_signed_message_of_another_shape_is_refused(body: bytes, media: FakeMediaServer) -> None:
    with pytest.raises(UntrustedError):
        webhooks.receive(signed(body), body, now=timezone.now())


def test_a_failure_leaves_no_receipt_so_the_next_try_counts(
    media: FakeMediaServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = _body()

    def fail(*_: object) -> None:
        raise DatabaseError

    with monkeypatch.context() as patch:
        patch.setattr(webhooks, "_act_on", fail)
        assert _knock(body, signed(body)) == 503
    assert _knock(body, signed(body)) == 200
    with rls_transaction(SYSTEM_CONTEXT):
        assert WebhookReceipt.objects.count() == 1
