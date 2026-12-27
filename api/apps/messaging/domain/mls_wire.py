"""Reads the parts of an RFC 9420 message that are public, so the server can hold a room to its own membership.

A handshake travels readable and signed, so the server sees who is added and removed. A chat message shows only its
group, epoch and authenticated data. Nothing here can read what a message says, and checking a handshake's signature is
left to the members, who alone hold the group's context.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import IntEnum

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

VERSION = 1
SUITE = 2
# From the range the standard leaves for private use.
KEY_LOG_EXTENSION = 0xF0A1
_BASIC_CREDENTIAL = 1
_POINT_BYTES = 65


class WireError(ValueError):
    """The bytes are not a message this server accepts."""


class WireFormat(IntEnum):
    PUBLIC_MESSAGE = 1
    PRIVATE_MESSAGE = 2
    WELCOME = 3
    GROUP_INFO = 4
    KEY_PACKAGE = 5


class ContentType(IntEnum):
    APPLICATION = 1
    PROPOSAL = 2
    COMMIT = 3


class SenderType(IntEnum):
    MEMBER = 1
    EXTERNAL = 2
    NEW_MEMBER_PROPOSAL = 3
    NEW_MEMBER_COMMIT = 4


class ProposalType(IntEnum):
    ADD = 1
    UPDATE = 2
    REMOVE = 3
    PRE_SHARED_KEY = 4
    REINIT = 5
    EXTERNAL_INIT = 6
    GROUP_CONTEXT_EXTENSIONS = 7


class Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._at = 0

    @property
    def position(self) -> int:
        return self._at

    @property
    def is_done(self) -> bool:
        return self._at == len(self._data)

    def take(self, count: int) -> bytes:
        end = self._at + count
        if end > len(self._data):
            raise WireError("The message ends too early.")
        found = self._data[self._at : end]
        self._at = end
        return found

    def since(self, start: int) -> bytes:
        return self._data[start : self._at]

    def number(self, size: int) -> int:
        return int.from_bytes(self.take(size), "big")

    def vector(self) -> bytes:
        first = self.number(1)
        prefix = first >> 6
        if prefix == 3:
            raise WireError("A length is not valid.")
        size = 1 << prefix
        length = first & 0x3F
        for _ in range(size - 1):
            length = (length << 8) | self.number(1)
        # One length has one written form, so two readers cannot disagree about it.
        if prefix and length < (1 << (8 * (size // 2) - 2)):
            raise WireError("A length is not written in its shortest form.")
        return self.take(length)

    def finish(self) -> None:
        if not self.is_done:
            raise WireError("The message has bytes left over.")


@dataclass(frozen=True, slots=True)
class DeviceName:
    """Whom a leaf says it belongs to. The credential is the two ids, one after the other."""

    user_id: uuid.UUID
    device_id: uuid.UUID

    @classmethod
    def decode(cls, identity: bytes) -> DeviceName:
        if len(identity) != 32:
            raise WireError("A credential names one person and one device.")
        return cls(uuid.UUID(bytes=identity[:16]), uuid.UUID(bytes=identity[16:]))

    def encode(self) -> bytes:
        return self.user_id.bytes + self.device_id.bytes


@dataclass(frozen=True, slots=True)
class LeafNode:
    signature_key: bytes
    name: DeviceName
    source: int
    not_before: int
    not_after: int
    signed: bytes
    signature: bytes


@dataclass(frozen=True, slots=True)
class KeyPackage:
    leaf: LeafNode
    init_key: bytes
    signed: bytes
    signature: bytes

    def verify(self, public_key: bytes) -> None:
        if self.leaf.signature_key != public_key:
            raise WireError("The key package belongs to another device key.")
        _verify(public_key, b"LeafNodeTBS", self.leaf.signed, self.leaf.signature)
        _verify(public_key, b"KeyPackageTBS", self.signed, self.signature)

    def lasts_until(self, uploaded_at: datetime, longest: timedelta) -> int:
        start, end = self.leaf.not_before, self.leaf.not_after
        now = int(uploaded_at.timestamp())
        if not start <= now < end or end > now + int(longest.total_seconds()):
            raise WireError("The key package is not valid now, or is valid for too long.")
        return end


@dataclass(frozen=True, slots=True)
class Commit:
    group_id: bytes
    epoch: int
    sender: SenderType
    sender_leaf: int | None
    authenticated_data: bytes
    added: tuple[KeyPackage, ...] = ()
    removed: tuple[int, ...] = ()
    # What the sender says the head of the key log was.
    key_log_head: bytes | None = None
    path_leaf: LeafNode | None = None
    kinds: tuple[ProposalType, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class PrivateMessage:
    group_id: bytes
    epoch: int
    authenticated_data: bytes


@dataclass(frozen=True, slots=True)
class GroupInfo:
    group_id: bytes
    epoch: int
    signer: int
    # What the room's last change by a member said the head of the key log was.
    key_log_head: bytes


def _verify(public_key: bytes, label: bytes, content: bytes, signature: bytes) -> None:
    try:
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
        key.verify(signature, vector(b"MLS 1.0 " + label) + vector(content), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError) as error:
        raise WireError("A signature does not match.") from error


def vector(data: bytes) -> bytes:
    size = len(data)
    if size < 1 << 6:
        return bytes([size]) + data
    if size < 1 << 14:
        return (size | 1 << 14).to_bytes(2, "big") + data
    if size < 1 << 30:
        return (size | 2 << 30).to_bytes(4, "big") + data
    raise ValueError("The text is too long.")


def _open(data: bytes, wire_format: WireFormat) -> Reader:
    reader = Reader(data)
    if reader.number(2) != VERSION or reader.number(2) != wire_format:
        raise WireError("This is not the expected kind of message.")
    return reader


def _leaf_node(reader: Reader) -> LeafNode:
    start = reader.position
    reader.vector()
    signature_key = reader.vector()
    if len(signature_key) != _POINT_BYTES:
        raise WireError("A device key is one uncompressed point.")
    if reader.number(2) != _BASIC_CREDENTIAL:
        raise WireError("Only a basic credential is accepted.")
    name = DeviceName.decode(reader.vector())
    for _ in range(5):
        reader.vector()
    source = reader.number(1)
    not_before = not_after = 0
    if source == 1:
        not_before, not_after = reader.number(8), reader.number(8)
    elif source == 3:
        reader.vector()
    elif source != 2:
        raise WireError("A leaf says where it comes from.")
    reader.vector()
    signed = reader.since(start)
    return LeafNode(signature_key, name, source, not_before, not_after, signed, reader.vector())


def _key_package(reader: Reader) -> KeyPackage:
    start = reader.position
    if reader.number(2) != VERSION or reader.number(2) != SUITE:
        raise WireError("The key package uses another cipher suite.")
    init_key = reader.vector()
    leaf = _leaf_node(reader)
    if leaf.source != 1:
        raise WireError("The leaf was not made for a key package.")
    reader.vector()
    signed = reader.since(start)
    return KeyPackage(leaf, init_key, signed, reader.vector())


def _extensions(data: bytes) -> dict[int, bytes]:
    reader = Reader(data)
    found: dict[int, bytes] = {}
    while not reader.is_done:
        kind = reader.number(2)
        if kind in found:
            raise WireError("An extension is given twice.")
        found[kind] = reader.vector()
    return found


def _key_log_head(extensions: bytes) -> bytes:
    given = _extensions(extensions)
    if set(given) != {KEY_LOG_EXTENSION}:
        raise WireError("A group says which key log its members saw, and nothing else about itself.")
    return given[KEY_LOG_EXTENSION]


def read_key_package(data: bytes) -> KeyPackage:
    reader = _open(data, WireFormat.KEY_PACKAGE)
    package = _key_package(reader)
    reader.finish()
    return package


def read_private_message(data: bytes) -> PrivateMessage:
    reader = _open(data, WireFormat.PRIVATE_MESSAGE)
    group_id, epoch = reader.vector(), reader.number(8)
    if reader.number(1) != ContentType.APPLICATION:
        raise WireError("Only a chat message travels encrypted.")
    authenticated_data = reader.vector()
    reader.vector()
    reader.vector()
    reader.finish()
    return PrivateMessage(group_id, epoch, authenticated_data)


def read_group_info(data: bytes) -> GroupInfo:
    reader = _open(data, WireFormat.GROUP_INFO)
    if reader.number(2) != VERSION or reader.number(2) != SUITE:
        raise WireError("The group uses another cipher suite.")
    group_id, epoch = reader.vector(), reader.number(8)
    reader.vector()
    reader.vector()
    head = _key_log_head(reader.vector())
    reader.vector()
    reader.vector()
    signer = reader.number(4)
    reader.vector()
    reader.finish()
    return GroupInfo(group_id, epoch, signer, head)


def check_welcome(data: bytes) -> None:
    reader = _open(data, WireFormat.WELCOME)
    if reader.number(2) != SUITE:
        raise WireError("The welcome uses another cipher suite.")
    reader.vector()
    reader.vector()
    reader.finish()


def _proposals(data: bytes) -> tuple[list[ProposalType], list[KeyPackage], list[int], bytes | None]:
    reader = Reader(data)
    kinds: list[ProposalType] = []
    added: list[KeyPackage] = []
    removed: list[int] = []
    head: bytes | None = None
    while not reader.is_done:
        # A reference would hide from the server what the commit does.
        if reader.number(1) != 1:
            raise WireError("A commit carries its changes itself.")
        try:
            kind = ProposalType(reader.number(2))
        except ValueError:
            raise WireError("A commit makes a change that is not accepted.") from None
        kinds.append(kind)
        if kind == ProposalType.ADD:
            added.append(_key_package(reader))
        elif kind == ProposalType.REMOVE:
            removed.append(reader.number(4))
        elif kind == ProposalType.EXTERNAL_INIT:
            reader.vector()
        elif kind == ProposalType.GROUP_CONTEXT_EXTENSIONS:
            head = _key_log_head(reader.vector())
        else:
            raise WireError("A commit makes a change that is not accepted.")
    if len(set(removed)) != len(removed) or kinds.count(ProposalType.GROUP_CONTEXT_EXTENSIONS) > 1:
        raise WireError("A commit makes the same change twice.")
    return kinds, added, removed, head


def read_commit(data: bytes) -> Commit:
    reader = _open(data, WireFormat.PUBLIC_MESSAGE)
    group_id, epoch = reader.vector(), reader.number(8)
    try:
        sender = SenderType(reader.number(1))
    except ValueError:
        raise WireError("The sender is not known.") from None
    if sender not in {SenderType.MEMBER, SenderType.NEW_MEMBER_COMMIT}:
        raise WireError("Only a device in the room, or one that rejoins it, may commit.")
    sender_leaf = reader.number(4) if sender == SenderType.MEMBER else None
    authenticated_data = reader.vector()
    if reader.number(1) != ContentType.COMMIT:
        raise WireError("Only a commit travels readable.")
    kinds, added, removed, head = _proposals(reader.vector())
    path_leaf = None
    if reader.number(1) == 1:
        path_leaf = _leaf_node(reader)
        reader.vector()
    reader.vector()
    reader.vector()
    if sender == SenderType.MEMBER:
        reader.vector()
    reader.finish()
    if sender == SenderType.NEW_MEMBER_COMMIT:
        # The standard lets a device that rejoins remove its own old leaf and change nothing else.
        allowed = {ProposalType.EXTERNAL_INIT, ProposalType.REMOVE}
        if kinds.count(ProposalType.EXTERNAL_INIT) != 1 or set(kinds) - allowed or len(removed) > 1:
            raise WireError("A device that rejoins may only replace itself.")
        if path_leaf is None:
            raise WireError("A device that rejoins brings its own leaf.")
        head = authenticated_data
    elif ProposalType.EXTERNAL_INIT in kinds:
        raise WireError("A device in the room does not rejoin it.")
    elif authenticated_data:
        raise WireError("The commit carries something beside its changes.")
    return Commit(
        group_id,
        epoch,
        sender,
        sender_leaf,
        authenticated_data,
        tuple(added),
        tuple(removed),
        head,
        path_leaf,
        tuple(kinds),
    )
