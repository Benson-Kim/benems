"""Calls over HTTP: who may ask, what the answers carry, and what a stale change gets."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.identity.models import AppUser
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, protected_call
from tests.chat.support import Device, colleagues, talk
from tests.people import new_school, send, signed_in

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.security_authz,
    pytest.mark.usefixtures("one_transaction_for_several"),
]


def _start(client: Client, device: Device, room_id: uuid.UUID, **extra: Any) -> Any:
    body = {"id": str(uuid.uuid4()), "room_id": str(room_id), "device_id": str(device.id), **extra}
    return send(client, "/api/v1/calls", body)


def test_a_call_from_start_to_end(media: FakeMediaServer) -> None:
    one, two = colleagues()
    room = talk(one, two)
    first, second = signed_in(one.user), signed_in(two.user)
    started = _start(first, one, room.room_id, topic="Weekly check")
    assert started.status_code == 201, started.content
    call = started.json()
    path = f"/api/v1/calls/{call['id']}"
    assert (call["state"], call["topic"], call["encryption_mode"]) == ("ringing", "Weekly check", "sframe_e2ee")

    listed = second.get(f"/api/v1/calls?room_id={room.room_id}").json()
    assert [item["id"] for item in listed["items"]] == [call["id"]]
    assert listed["takes_calls"] is True
    joined = send(second, f"{path}/join", {"device_id": str(two.id)}).json()
    assert joined["me"]["state"] == "admitted"
    issued = send(second, f"{path}/join-token", {"device_id": str(two.id)})
    assert issued.status_code == 201
    assert "no-store" in issued["Cache-Control"]
    assert issued.json()["url"].startswith("wss://")
    assert send(second, f"{path}/end", {}).status_code == 403
    send(first, f"{path}/join", {"device_id": str(one.id)})
    assert send(first, f"{path}/end", {}).status_code == 204
    ended = first.get(path).json()
    assert (ended["state"], ended["ended_reason"]) == ("ended", "ended_by_host")
    assert first.get("/api/v1/calls").json()["items"] == []


@pytest.mark.usefixtures("calls_with_minors")
def test_a_conversation_says_when_it_takes_no_calls(
    media: FakeMediaServer, pair: tuple[AppUser, AppUser], settings: Any
) -> None:
    found = protected_call(media, pair)
    adult = found.adults[0].user
    with rls_transaction(SYSTEM_CONTEXT):
        adult.set_mfa_enrolled(True, timezone.now())
    client, path = signed_in(adult), f"/api/v1/calls?room_id={found.call.talk.room_id}"
    assert client.get(path).json()["takes_calls"] is True
    settings.ENABLE_CALLS_WITH_MINORS = False
    assert client.get(path).json()["takes_calls"] is False


def test_a_change_needs_the_version_it_was_made_on(media: FakeMediaServer) -> None:
    one, two = colleagues()
    client = signed_in(one.user)
    call = _start(client, one, talk(one, two).room_id).json()
    path = f"/api/v1/calls/{call['id']}"
    send(client, f"{path}/join", {"device_id": str(one.id)})

    def change(tag: str | None) -> Any:
        headers = {} if tag is None else {"If-Match": tag}
        return client.patch(path, json.dumps({"is_locked": True}), content_type="application/json", headers=headers)

    tag = client.get(path)["ETag"]
    assert change(None).status_code == 428
    assert change(tag).json()["is_locked"] is True
    assert change(tag).status_code == 412


def test_outsiders_and_the_signed_out_learn_nothing(media: FakeMediaServer) -> None:
    one, two = colleagues()
    call = _start(signed_in(one.user), one, talk(one, two).room_id).json()
    path = f"/api/v1/calls/{call['id']}"
    stranger, _ = colleagues(new_school())
    client = signed_in(stranger.user)
    missing = f"/api/v1/calls/{uuid.uuid4()}"
    assert client.get(path).status_code == client.get(missing).status_code == 404
    assert client.get(path).json()["error"]["message"] == client.get(missing).json()["error"]["message"]
    for action in ("join", "join-token"):
        assert send(client, f"{path}/{action}", {"device_id": str(stranger.id)}).status_code == 404
    assert Client().get(path).status_code == 401


def test_a_person_changes_one_thing_about_another_at_a_time(media: FakeMediaServer) -> None:
    one, two = colleagues()
    client = signed_in(one.user)
    call = _start(client, one, talk(one, two).room_id).json()
    path = f"/api/v1/calls/{call['id']}"
    send(client, f"{path}/join", {"device_id": str(one.id)})
    person = send(signed_in(two.user), f"{path}/join", {"device_id": str(two.id)}).json()["me"]["id"]

    def change(**body: Any) -> Any:
        return client.patch(f"{path}/participants/{person}", json.dumps(body), content_type="application/json")

    assert change(is_muted_by_host=True, is_on_stage=True).status_code == 400
    assert change().status_code == 400
    assert change(call_role="host").status_code == 400
    people = change(is_muted_by_host=True).json()["people"]
    assert [one_["is_muted_by_host"] for one_ in people if one_["id"] == person] == [True]


def test_calls_are_unavailable_without_a_media_server() -> None:
    one, two = colleagues()
    refused = _start(signed_in(one.user), one, talk(one, two).room_id)
    assert refused.status_code == 503
    assert refused.json()["error"]["code"] == "calls_unavailable"
