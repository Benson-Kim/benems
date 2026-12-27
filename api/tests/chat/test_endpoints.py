"""The chat API as a browser uses it."""

from __future__ import annotations

import hashlib
import os
import uuid
from base64 import b64encode
from typing import Any, cast

import pytest
from django.http import StreamingHttpResponse
from django.test import Client

from apps.identity.domain.roles import Role
from apps.messaging.api.chat_schemas import COMMIT_BODY
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.franking import commitment
from apps.messaging.domain.mls_wire import vector
from apps.messaging.models.chat import MAX_VAULT
from tests.chat.support import Device, Talk, colleagues, commit_message, group_info, private_message, welcome
from tests.chat.test_reports import custodian
from tests.people import new_school, signed_in, staff

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz, pytest.mark.usefixtures("private_files")]
CHAT = "/api/v1/chat"
OPAQUE = "application/octet-stream"


def b64(data: bytes) -> str:
    return b64encode(data).decode()


def write(client: Client, path: str, body: dict[str, Any], status: int = 200, method: str = "post") -> Any:
    reply = getattr(client, method)(f"{CHAT}/{path}", body, content_type="application/json")
    assert reply.status_code == status, reply.content
    return reply.json() if reply.content else None


def show(client: Client, path: str, status: int = 200) -> Any:
    reply = client.get(f"{CHAT}/{path}")
    assert reply.status_code == status, reply.content
    return reply.json()


def opened(one: Device, two: Device, client: Client) -> Talk:
    group = os.urandom(32)
    body = {
        "kind": "direct",
        "group_id": b64(group),
        "group_info": b64(group_info(group, 0)),
        "device_id": str(one.id),
        "title": "Term plans",
        "people": [{"user_id": str(two.user.pk)}],
    }
    room = write(client, "rooms", body, 201)
    assert write(client, "rooms", body, 201)["id"] == room["id"]
    change = {
        "id": str(uuid.uuid4()),
        "device_id": str(one.id),
        "wire": b64(commit_message(group, 0, one, leaf=0, adds=[two])),
        "group_info": b64(group_info(group, 1)),
        "welcome": b64(welcome()),
    }
    write(client, f"rooms/{room['id']}/commits", change, 201)
    return Talk(uuid.UUID(room["id"]), group, one, 1)


def message(room: Talk, device: Device, text: str) -> tuple[dict[str, Any], dict[str, Any]]:
    payload, key, message_id = room.reveal(device, text), os.urandom(32), uuid.uuid4()
    bound = commitment(key, payload)
    sent = {
        "id": str(message_id),
        "device_id": str(device.id),
        "wire": b64(private_message(room.group_id, room.epoch, message_id.bytes + bound)),
        "commitment": b64(bound),
    }
    proof = {
        "envelope_id": str(message_id),
        "franking_key": b64(key),
        "message": {
            "room_id": str(room.room_id),
            "epoch": room.epoch,
            "sender_user_id": str(device.user.pk),
            "sender_device_id": str(device.id),
            "text": text,
            "attachments": [],
        },
    }
    return sent, proof


def test_a_conversation_from_opening_it_to_a_report() -> None:
    one, two = colleagues()
    opener, other = signed_in(one.user), signed_in(two.user)
    found = show(opener, "people?search=person")["items"]
    assert str(two.user.pk) in {item["user_id"] for item in found}
    room = opened(one, two, opener)

    (invitation,) = show(other, f"devices/{two.id}/welcomes")["items"]
    write(other, f"devices/{two.id}/welcomes/{invitation['id']}", {}, 204, "delete")
    assert show(other, "rooms")["items"][0]["title"] == "Term plans"

    # A character nobody can see must not keep a message from being reported.
    sent, proof = message(room, two, "Meet\u200b me\x07 alone")
    write(other, f"rooms/{room.room_id}/messages", sent, 201)
    received = show(opener, f"rooms/{room.room_id}/envelopes?after_seq=1")["items"]
    assert [item["wire"] for item in received] == [sent["wire"]]
    assert write(opener, f"rooms/{room.room_id}/read", {"up_to_seq": 2}) == {"last_read_seq": 2}

    report = {"id": str(uuid.uuid4()), "room_id": str(room.room_id), "proof": proof, "notes": "Worrying"}
    assert write(opener, "reports", report, 201)["message_was_proven"] is True
    show(opener, "reports", 403)
    reader = signed_in(custodian())
    assert show(reader, f"reports/{report['id']}")["text"] == "Meet\u200b me\x07 alone"

    altered = {**report, "id": str(uuid.uuid4()), "proof": {**proof, "franking_key": b64(os.urandom(32))}}
    write(opener, "reports", altered, 400)


def test_a_file_is_uploaded_once_and_fetched_with_a_token_that_works_once() -> None:
    one, two = colleagues()
    opener, other = signed_in(one.user), signed_in(two.user)
    room = opened(one, two, opener)
    data = os.urandom(500)
    announced = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    file = write(opener, f"rooms/{room.room_id}/attachments", announced, 201)
    stored = opener.put(f"{CHAT}/attachments/{file['id']}/bytes", data, content_type=OPAQUE)
    assert stored.json()["status"] == "stored", stored.content

    token = write(other, f"attachments/{file['id']}/tokens", {}, 201)["token"]
    path = f"{CHAT}/attachments/{file['id']}/download"
    reply = other.post(path, {"token": token}, content_type="application/json")
    assert b"".join(cast(StreamingHttpResponse, reply)) == data
    assert reply["Content-Disposition"].startswith("attachment")
    assert reply["X-Content-Type-Options"] == "nosniff"
    assert other.post(path, {"token": token}, content_type="application/json").status_code == 428


def test_a_file_that_is_not_what_was_announced_is_refused() -> None:
    one, two = colleagues()
    client = signed_in(one.user)
    room = opened(one, two, client)
    announced = {"size": 500, "sha256": "0" * 64}
    file = write(client, f"rooms/{room.room_id}/attachments", announced, 201)
    path = f"{CHAT}/attachments/{file['id']}/bytes"
    assert client.put(path, os.urandom(500), content_type=OPAQUE).status_code in {400, 409}


def test_a_backup_needs_a_recent_identity_check_and_a_known_key_setting() -> None:
    person = staff(Role.MENTOR_SURVEY_COORDINATOR, new_school())
    body = {
        "kdf_profile": "recovery_code_hkdf_v1",
        "salt": b64(os.urandom(32)),
        "nonce": b64(os.urandom(12)),
        "ciphertext": b64(os.urandom(90)),
        "key_commit_tag": b64(os.urandom(32)),
        "expected_version": 0,
    }
    write(signed_in(person, step_up=False), "key-backup", body, 403, "put")
    client = signed_in(person)
    write(client, "key-backup", {**body, "kdf_profile": "argon2id_v1_1mib_t1_p1"}, 400, "put")
    write(client, "key-backup", {**body, "kdf_iterations": 1}, 400, "put")
    assert write(client, "key-backup", body, method="put")["version"] == 1
    write(client, "key-backup", body, 409, "put")
    assert show(client, "key-backup")["ciphertext"] == body["ciphertext"]
    write(client, "key-backup", {}, 204, "delete")


def test_the_largest_room_backup_and_message_get_through_and_nothing_larger_does() -> None:
    one, two = colleagues()
    client = signed_in(one.user)
    room = opened(one, two, client)

    def grown(data: bytes, last: int, size: int) -> bytes:
        """``data`` made ``size`` bytes long by its last field, which had ``last`` and means nothing to the server."""
        before = data[: -len(vector(bytes(last)))]
        return before + vector(os.urandom(size - len(before) - 4))

    change = {
        "id": str(uuid.uuid4()),
        "device_id": str(one.id),
        "wire": b64(commit_message(room.group_id, 1, one, leaf=0)),
        "group_info": b64(grown(group_info(room.group_id, 2), 64, rules.MAX_GROUP_INFO)),
    }
    write(client, f"rooms/{room.room_id}/commits", change, 201)
    write(client, f"rooms/{room.room_id}/commits", {**change, "extra": "x" * COMMIT_BODY}, 400)

    room.epoch = 2
    payload, message_id = room.reveal(one, "Long"), uuid.uuid4()
    bound = commitment(os.urandom(32), payload)
    wire = private_message(room.group_id, 2, message_id.bytes + bound)
    sent = {
        "id": str(message_id),
        "device_id": str(one.id),
        "wire": b64(grown(wire, 200, rules.MAX_WIRE)),
        "commitment": b64(bound),
    }
    write(client, f"rooms/{room.room_id}/messages", sent, 201)

    backup = {
        "kdf_profile": "recovery_code_hkdf_v1",
        "salt": b64(os.urandom(32)),
        "nonce": b64(os.urandom(12)),
        "ciphertext": b64(os.urandom(MAX_VAULT)),
        "key_commit_tag": b64(os.urandom(32)),
        "expected_version": 0,
    }
    write(client, "key-backup", backup, method="put")
    write(client, "devices", {"label": "x" * 70_000}, 400)


def test_who_placed_a_safeguarding_hold_is_not_shown() -> None:
    one, two = colleagues()
    opener = signed_in(one.user)
    room = opened(one, two, opener)
    concern = {"id": str(uuid.uuid4()), "room_id": str(room.room_id), "reported_user_id": str(two.user.pk)}
    write(opener, "reports", {**concern, "notes": "Worrying"}, 201)
    holds = signed_in(custodian()).get("/api/v1/legal-holds").json()["items"]
    assert len(holds) == 2
    assert {item["placed_by_id"] for item in holds} == {None}
    assert str(one.user.pk) not in str(holds)


def test_a_concern_can_name_someone_who_handles_reports() -> None:
    one, _ = colleagues()
    accused = custodian("Accused")
    opener = signed_in(one.user)
    assert {"user_id": str(accused.pk), "name": "Accused"} in show(opener, "custodians")["items"]
    concern = {"id": str(uuid.uuid4()), "reported_user_id": str(accused.pk), "notes": "Worrying"}
    assert write(opener, "reports", concern, 201)["has_custodian"] is False
    custodian("Someone else")
    assert write(opener, "reports", {**concern, "id": str(uuid.uuid4())}, 201)["has_custodian"] is True


def test_two_custodians_change_how_minors_take_part() -> None:
    first, second = signed_in(custodian("First")), signed_in(custodian("Second"))
    wanted = {"choice": "two_adult_franked_e2ee", "assessment": "DPIA-12"}
    show(signed_in(staff(Role.SYSTEM_ADMIN)), "channel-policies", 403)
    asked = write(first, "channel-policies", wanted, 201)
    path = f"channel-policies/{asked['id']}/decision"
    write(first, path, {"approve": True}, 403)
    assert write(second, path, {"approve": True})["status"] == "active"
    assert [item["choice"] for item in show(first, "channel-policies")["items"]] == [wanted["choice"]]


def test_the_key_log_names_nobody() -> None:
    one, _ = colleagues()
    page = show(signed_in(one.user), "key-log")
    assert page["head_sequence"] == page["items"][-1]["sequence"]
    assert one.user.email not in str(page)
    assert set(page["items"][0]) == {
        "sequence", "event", "user_id", "device_id", "public_key_hex", "prev_entry_hash", "entry_hash", "created_at",
    }  # fmt: skip
