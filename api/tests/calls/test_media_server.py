"""What is sent to the media server, and what is made of its answers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from django.conf import settings

from apps.calls.services import media_server as media
from apps.calls.services.media_server import (
    NOTHING,
    HttpMediaServer,
    MediaServerError,
    NotThereError,
    Permission,
    Present,
    Track,
)


class _Answers:
    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        self.status, self.body, self.wait = 200, b"{}", 0.0


def _claims(token: str) -> dict[str, Any]:
    head, body, mark = token.split(".")
    expected = hmac.new(settings.MEDIA_API_SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(mark + "=" * (-len(mark) % 4)) == expected
    found: dict[str, Any] = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    return found


@pytest.fixture
def answers() -> Iterator[_Answers]:
    said = _Answers()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            said.asked.append((self.path, body, _claims(self.headers["Authorization"].removeprefix("Bearer "))))
            time.sleep(said.wait)
            self.send_response(said.status)
            self.send_header("Content-Length", str(len(said.body)))
            self.end_headers()
            self.wfile.write(said.body)

        def log_message(self, *_: Any) -> None: ...

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    said.url = f"http://127.0.0.1:{server.server_port}"  # type: ignore[attr-defined]
    yield said
    server.shutdown()
    server.server_close()


@pytest.fixture
def server(answers: _Answers) -> HttpMediaServer:
    return HttpMediaServer(answers.url)  # type: ignore[attr-defined]


def test_each_request_carries_only_the_right_it_needs(server: HttpMediaServer, answers: _Answers) -> None:
    server.create_room("call-1", "{}", 200)
    server.remove("call-1", "one:two")
    server.mute("call-1", "one:two", "TR_1")
    server.permit("call-1", "one:two", NOTHING)
    server.set_metadata("call-1", '{"version":2}')
    server.delete_room("call-1")
    paths = [path.rpartition("/")[2] for path, _, _ in answers.asked]
    assert paths == [
        "CreateRoom",
        "RemoveParticipant",
        "MutePublishedTrack",
        "UpdateParticipant",
        "UpdateRoomMetadata",
        "DeleteRoom",
    ]
    rights = [claims["video"] for _, _, claims in answers.asked]
    in_room = {"roomAdmin": True, "room": "call-1"}
    assert rights == [{"roomCreate": True}, in_room, in_room, in_room, in_room, {"roomCreate": True}]
    assert all(claims["exp"] - claims["nbf"] <= 60 for _, _, claims in answers.asked)
    permission = answers.asked[3][1]["permission"]
    assert not any(permission[name] for name in ("can_publish", "can_subscribe", "can_publish_data"))


def test_a_removal_cancels_every_token_of_this_second_and_before(server: HttpMediaServer, answers: _Answers) -> None:
    before = int(time.time())
    server.remove("call-1", "one:two")
    # The media server cancels what started before this moment, and refuses one that is a minute or more away
    assert before + 1 <= answers.asked[0][1]["revoke_token_ts"] <= int(time.time()) + 1


def test_who_is_present_is_read_in_either_spelling(server: HttpMediaServer, answers: _Answers) -> None:
    allowed = {"can_publish": True, "can_subscribe": True, "can_publish_sources": ["MICROPHONE", "CAMERA"]}
    also = {"canPublish": True, "canSubscribe": True, "canPublishSources": ["CAMERA", "MICROPHONE"]}
    people = [
        {"identity": "a:b", "sid": "PA_1", "tracks": [{"sid": "TR_1", "muted": True}], "permission": allowed},
        {"identity": "c:d", "sid": "PA_2", "permission": also},
    ]
    answers.body = json.dumps({"participants": people}).encode()
    both = Permission(True, True, ("camera", "microphone"))
    assert server.present("call-1") == [
        Present("a:b", "PA_1", (Track("TR_1", True),), both),
        Present("c:d", "PA_2", (), both),
    ]


def test_a_room_that_is_gone_has_nobody_in_it(server: HttpMediaServer, answers: _Answers) -> None:
    answers.status, answers.body = 404, b'{"code":"not_found","msg":"requested room does not exist"}'
    assert server.present("call-1") == []
    server.remove("call-1", "a:b")
    server.delete_room("call-1")
    with pytest.raises(NotThereError):
        server.set_metadata("call-1", "{}")


@pytest.mark.parametrize(("status", "body"), [(500, b"{}"), (401, b'{"code":"unauthenticated"}'), (200, b"<html>")])
def test_a_refusal_is_an_error(status: int, body: bytes, server: HttpMediaServer, answers: _Answers) -> None:
    answers.status, answers.body = status, body
    with pytest.raises(MediaServerError):
        server.present("call-1")


def test_it_waits_only_so_long(server: HttpMediaServer, answers: _Answers, monkeypatch: pytest.MonkeyPatch) -> None:
    assert media.TIMEOUT_SECONDS == 1.5
    monkeypatch.setattr(media, "TIMEOUT_SECONDS", 0.1)
    answers.wait = 0.5
    with pytest.raises(MediaServerError):
        server.delete_room("call-1")


def test_a_recording_is_started_and_stopped_by_name(server: HttpMediaServer, answers: _Answers) -> None:
    answers.body = b'{"egress_id":"EG_1"}'
    assert server.start_recording("call-1", "call_recordings/x") == "EG_1"
    server.stop_recording("EG_1")
    assert [claims["video"] for _, _, claims in answers.asked] == [{"roomRecord": True}] * 2


def test_a_recording_that_ended_by_itself_needs_no_stopping(server: HttpMediaServer, answers: _Answers) -> None:
    answers.status, answers.body = 412, b'{"code":"failed_precondition","msg":"egress cannot be stopped"}'
    server.stop_recording("EG_1")
    with pytest.raises(MediaServerError):
        server.delete_room("call-1")
