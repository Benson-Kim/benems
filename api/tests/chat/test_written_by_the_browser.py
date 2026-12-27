"""The server reads exactly what the browser writes. The file is made by the browser's own tests."""

from __future__ import annotations

import json
import uuid
from base64 import b64decode
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from apps.messaging.api.chat_schemas import RevealedMessage
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.franking import RevealedAttachment, RevealedPayload, canonical_json, commitment
from apps.messaging.domain.key_log import LogHead, entry_hash
from apps.messaging.domain.mls_wire import (
    DeviceName,
    WireError,
    check_welcome,
    read_commit,
    read_group_info,
    read_key_package,
    read_private_message,
)

VECTORS: dict[str, Any] = json.loads(
    Path(__file__).with_name("written_by_the_browser.json").read_text(encoding="utf-8")
)
WIRE: dict[str, str] = VECTORS["wire"]


def name(prefix: str) -> DeviceName:
    return DeviceName(uuid.UUID(WIRE[f"{prefix}_user_id"]), uuid.UUID(WIRE[f"{prefix}_device_id"]))


def test_a_payload_has_one_written_form_and_one_commitment() -> None:
    given = VECTORS["payload"]
    assert canonical_json(given).decode() == VECTORS["payload_written"]
    files = tuple(
        RevealedAttachment(**{**item, "attachment_id": uuid.UUID(item["attachment_id"])})
        for item in given["attachments"]
    )
    ids = {key: uuid.UUID(given[key]) for key in ("room_id", "sender_user_id", "sender_device_id")}
    payload = RevealedPayload(**ids, epoch=given["epoch"], text=given["text"], attachments=files)
    assert commitment(b64decode(VECTORS["opening"]), payload) == b64decode(VECTORS["commitment"])


def test_a_key_log_entry_has_one_hash() -> None:
    entry = VECTORS["log_entry"]
    found = entry_hash(
        sequence=entry["sequence"],
        previous=b64decode(VECTORS["log_previous"]),
        event=rules.KeyEvent(entry["event"]),
        user_id=uuid.UUID(entry["user_id"]),
        device_id=uuid.UUID(entry["device_id"]),
        public_key=bytes.fromhex(VECTORS["log_point"]),
        created_at=datetime.fromisoformat(entry["created_at"]),
    )
    assert found == b64decode(VECTORS["log_hash"])


def test_a_key_package_is_signed_and_does_not_last_too_long() -> None:
    package = read_key_package(b64decode(WIRE["key_package"]))
    assert package.leaf.name == name("added")
    package.verify(bytes.fromhex(WIRE["added_point"]))
    package.lasts_until(datetime.fromisoformat(WIRE["written_at"]), rules.KEY_PACKAGE_LIFE)
    with pytest.raises(WireError):
        package.verify(bytes.fromhex(WIRE["opener_point"]))


def test_a_change_by_a_member_names_what_it_changes() -> None:
    commit = read_commit(b64decode(WIRE["member_commit"]))
    assert commit.sender_leaf == 0
    assert commit.epoch == 1
    assert list(commit.removed) == [1]
    assert len(commit.added) == 2
    assert name("added") in [package.leaf.name for package in commit.added]
    assert commit.key_log_head == b64decode(WIRE["log_head"])
    assert LogHead.decode(commit.key_log_head).sequence == 4
    assert commit.path_leaf is not None
    assert commit.path_leaf.name == name("opener")
    assert commit.path_leaf.signature_key == bytes.fromhex(WIRE["opener_point"])
    info = read_group_info(b64decode(WIRE["member_group_info"]))
    assert (info.group_id, info.epoch, info.signer) == (commit.group_id, 2, 0)
    assert info.key_log_head == commit.key_log_head
    check_welcome(b64decode(WIRE["welcome"]))


def test_a_device_that_rejoins_gives_up_its_old_place_and_shows_its_key_log() -> None:
    commit = read_commit(b64decode(WIRE["rejoin_commit"]))
    assert commit.sender_leaf is None
    assert list(commit.removed) == [1]
    assert not commit.added
    assert LogHead.decode(commit.key_log_head or b"").sequence >= 2
    assert commit.path_leaf is not None
    assert commit.path_leaf.name == name("other")
    info = read_group_info(b64decode(WIRE["rejoin_group_info"]))
    assert (info.epoch, info.signer) == (commit.epoch + 1, 1)
    assert LogHead.decode(info.key_log_head).sequence >= 2


def test_a_message_is_bound_to_its_id_and_commitment() -> None:
    message = read_private_message(b64decode(WIRE["message"]))
    assert message.epoch == 1
    assert message.authenticated_data == uuid.UUID(WIRE["message_id"]).bytes + b64decode(WIRE["message_commitment"])


@pytest.mark.parametrize(
    ("kind", "most"),
    [("key_package", rules.MAX_WIRE), ("welcome", rules.MAX_WIRE), ("member_group_info", rules.MAX_GROUP_INFO)],
)
def test_the_sizes_fit(kind: str, most: int) -> None:
    assert rules.MIN_WIRE <= len(b64decode(WIRE[kind])) <= most


REPORTABLE: dict[str, Any] = json.loads(
    Path(__file__).with_name("reportable_messages.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case", REPORTABLE["cases"], ids=lambda case: str(case["name"]))
def test_a_report_takes_exactly_what_the_browser_shows(case: dict[str, Any]) -> None:
    text = REPORTABLE["message"]["text"]
    if "characters" in case:
        text = case.get("character", "a") * case["characters"]
    file = {**REPORTABLE["file"], **case.get("file", {})}
    message = {**REPORTABLE["message"], "text": text, "attachments": [file] * case["files"]}
    if case["fits"]:
        assert RevealedMessage.model_validate_json(json.dumps(message)).text == text
    else:
        with pytest.raises(ValidationError):
            RevealedMessage.model_validate_json(json.dumps(message))
