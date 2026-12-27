"""Devices that speak the public parts of the group protocol, and rooms made with them. Every name is invented.

A handshake's own signature and a message's content stay opaque to the server, so random bytes stand in for them here.
What the server does check, such as a key package's signatures, is real.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.utils import timezone

from apps.beneficiaries.domain.majority import MajorityStatus
from apps.beneficiaries.models import Beneficiary, MajorityTransitionCase
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.grants import GrantRequest, grant_role
from apps.messaging.domain.chat_rules import Capacity, KeyEvent, RoomKind
from apps.messaging.domain.franking import RevealedAttachment, RevealedPayload, commitment
from apps.messaging.domain.mls_wire import KEY_LOG_EXTENSION, SUITE, VERSION, DeviceName, read_group_info, vector
from apps.messaging.models import ChatDevice, ChatEnvelope, ChatRoom
from apps.messaging.services.chat import messages, rooms
from apps.messaging.services.chat.key_log import append_entry, log_head
from apps.messaging.services.chat.reports import RevealedMessage
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import School
from tests.conftest import appoint_to_safeguarding
from tests.people import new_account, new_graduate, new_school, staff
from tests.workspaces.support import current, custodians


def u16(value: int) -> bytes:
    return value.to_bytes(2, "big")


def opaque(size: int = 64) -> bytes:
    return vector(os.urandom(size))


def head_bytes() -> bytes:
    with rls_transaction(SYSTEM_CONTEXT):
        return log_head().encode()


@dataclass
class Device:
    user: AppUser
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    key: ec.EllipticCurvePrivateKey = field(default_factory=lambda: ec.generate_private_key(ec.SECP256R1()))

    @property
    def public_key(self) -> bytes:
        point = serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        return self.key.public_key().public_bytes(*point)

    def sign(self, label: bytes, content: bytes) -> bytes:
        return self.key.sign(vector(b"MLS 1.0 " + label) + vector(content), ec.ECDSA(hashes.SHA256()))

    def leaf(self, source: int, *, user_id: uuid.UUID | None = None, days: int = 29) -> bytes:
        now = int(timezone.now().timestamp())
        life = (now - 60).to_bytes(8, "big") + (now + days * 86400).to_bytes(8, "big")
        name = DeviceName(user_id or self.user.pk, self.id).encode()
        capabilities = vector(u16(VERSION)) + vector(u16(SUITE)) + vector(u16(KEY_LOG_EXTENSION)) + vector(b"")
        body = (
            opaque(65)
            + vector(self.public_key)
            + u16(1)
            + vector(name)
            + capabilities
            + vector(u16(1))
            + bytes([source])
            + (life if source == 1 else opaque(32))
            + vector(b"")
        )
        return body + vector(self.sign(b"LeafNodeTBS", body) if source == 1 else os.urandom(70))

    def package(self, **leaf: Any) -> bytes:
        body = u16(VERSION) + u16(SUITE) + opaque(65) + self.leaf(1, **leaf) + vector(b"")
        return body + vector(self.sign(b"KeyPackageTBS", body))

    def key_package(self, **leaf: Any) -> bytes:
        return u16(VERSION) + u16(5) + self.package(**leaf)


def group_info(group_id: bytes, epoch: int, signer: int = 0, head: bytes | None = None) -> bytes:
    context = u16(VERSION) + u16(SUITE) + vector(group_id) + epoch.to_bytes(8, "big") + opaque(32) + opaque(32)
    extensions = vector(u16(KEY_LOG_EXTENSION) + vector(head_bytes() if head is None else head))
    return (
        u16(VERSION) + u16(4) + context + extensions + vector(b"") + opaque(32) + signer.to_bytes(4, "big") + opaque()
    )


def welcome() -> bytes:
    return u16(VERSION) + u16(3) + u16(SUITE) + opaque() + opaque()


def private_message(group_id: bytes, epoch: int, authenticated: bytes) -> bytes:
    body = vector(group_id) + epoch.to_bytes(8, "big") + b"\x01" + vector(authenticated)
    return u16(VERSION) + u16(2) + body + opaque(28) + opaque(200)


def commit_message(
    group_id: bytes,
    epoch: int,
    device: Device,
    *,
    leaf: int | None,
    adds: Sequence[Device] = (),
    removes: Sequence[int] = (),
    head: bytes | None = None,
) -> bytes:
    head = head_bytes() if head is None else head
    proposals = b"" if leaf is not None else b"\x01" + u16(6) + opaque(65)
    proposals += b"".join(b"\x01" + u16(3) + index.to_bytes(4, "big") for index in removes)
    proposals += b"".join(b"\x01" + u16(1) + one.package() for one in adds)
    if leaf is not None:
        proposals += b"\x01" + u16(7) + vector(u16(KEY_LOG_EXTENSION) + vector(head))
    sender = b"\x01" + leaf.to_bytes(4, "big") if leaf is not None else b"\x04"
    return (
        u16(VERSION)
        + u16(1)
        + vector(group_id)
        + epoch.to_bytes(8, "big")
        + sender
        + vector(head if leaf is None else b"")
        + b"\x03"
        + vector(proposals)
        + b"\x01"
        + device.leaf(3)
        + opaque()
        + opaque(70)
        + opaque(32)
        + (opaque(32) if leaf is not None else b"")
    )


def device_of(user: AppUser, *, has_passkey: bool = True) -> Device:
    """A registered device. What its passkey signed is checked in tests of its own."""
    device = Device(user)
    passkey = (
        {
            "passkey_credential_id": os.urandom(16),
            "passkey_binding_signature": os.urandom(70),
            "passkey_authenticator_data": os.urandom(37),
            "passkey_client_data": b"{}",
        }
        if has_passkey
        else {}
    )
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        slot = ChatDevice.objects.filter(user=user, revoked_at__isnull=True).count() + 1
        row = ChatDevice.objects.create(
            id=device.id, user=user, slot=slot, identity_public_key_p256=device.public_key, enrolled_at=now, **passkey
        )
        append_entry(KeyEvent.DEVICE_ENROLLED, row, now)
    return device


@dataclass
class Talk:
    """A room as its members' devices see it."""

    room_id: uuid.UUID
    group_id: bytes
    opener: Device
    epoch: int = 0

    def row(self) -> ChatRoom:
        with rls_transaction(SYSTEM_CONTEXT):
            return ChatRoom.objects.get(pk=self.room_id)

    @property
    def head(self) -> bytes:
        """The key log in the room's description."""
        return read_group_info(bytes(self.row().group_info or b"")).key_log_head

    def commit(
        self,
        device: Device,
        *,
        leaf: int | None = 0,
        adds: Sequence[Device] = (),
        removes: Sequence[int] = (),
        signer: int | None = None,
        head: bytes | None = None,
        described: bytes | None = None,
        epoch: int | None = None,
        now: datetime | None = None,
    ) -> ChatEnvelope:
        """``described`` is the key log in the description of the room, which otherwise is the one it should show."""
        at = self.epoch if epoch is None else epoch
        head = head_bytes() if head is None else head
        if described is None:
            described = self.head if leaf is None else head
        new = messages.NewCommit(
            uuid.uuid4(),
            device.id,
            commit_message(self.group_id, at, device, leaf=leaf, adds=adds, removes=removes, head=head),
            group_info(self.group_id, at + 1, (leaf or 0) if signer is None else signer, described),
            welcome() if adds else None,
        )
        stored = messages.post_commit(device.user, self.room_id, new, now=now or timezone.now())
        self.epoch = at + 1
        return stored

    def reveal(self, device: Device, text: str, files: tuple[RevealedAttachment, ...] = ()) -> RevealedPayload:
        return RevealedPayload(self.room_id, self.epoch, device.user.pk, device.id, text, files)

    def say(
        self,
        device: Device,
        text: str = "Good morning",
        *,
        files: tuple[RevealedAttachment, ...] = (),
        now: datetime | None = None,
    ) -> tuple[ChatEnvelope, RevealedMessage]:
        payload, key, envelope_id = self.reveal(device, text, files), os.urandom(32), uuid.uuid4()
        bound = commitment(key, payload)
        new = messages.NewMessage(
            envelope_id,
            device.id,
            private_message(self.group_id, self.epoch, envelope_id.bytes + bound),
            bound,
            tuple(item.attachment_id for item in files),
        )
        stored = messages.send_message(device.user, self.room_id, new, now=now or timezone.now())
        return stored, RevealedMessage(envelope_id, key, payload)


def talk(opener: Device, *others: Device | rooms.Invitee, kind: RoomKind = RoomKind.DIRECT, **extra: Any) -> Talk:
    """A room whose people are all in the encryption. Someone given as an invitee has no device yet."""
    group_id = os.urandom(32)
    people = tuple(one if isinstance(one, rooms.Invitee) else rooms.Invitee(one.user.pk) for one in others)
    new = rooms.NewRoom(kind, group_id, group_info(group_id, 0), opener.id, extra.pop("title", ""), people, **extra)
    view = rooms.open_room(opener.user, new, now=timezone.now())
    started = Talk(view.room.pk, group_id, opener)
    devices = [one for one in others if isinstance(one, Device)]
    if devices:
        started.commit(opener, adds=devices)
    return started


def colleagues(school: School | None = None) -> tuple[Device, Device]:
    place = school or new_school()
    one, two = (device_of(staff(Role.MENTOR_SURVEY_COORDINATOR, place)) for _ in range(2))
    return one, two


def cleared(pair: tuple[AppUser, AppUser] | None = None, name: str = "Focal point") -> AppUser:
    """Someone two settled custodians agreed to put in charge of safeguarding."""
    person = new_account(name)
    proposer, approver = pair or custodians()
    appoint_to_safeguarding(person, proposer, approver)
    grant_role(
        approver,
        GrantRequest(
            person.pk,
            Role.SAFEGUARDING_FOCAL_POINT,
            ScopeType.ORGANIZATION,
            "Checked",
            sensitivity_tier=SensitivityTier.SAFEGUARDING,
            valid_until=timezone.now() + timedelta(days=30),
        ),
    )
    return current(person)


def grown_graduate(school: School, status: MajorityStatus = MajorityStatus.COMPLETED) -> tuple[AppUser, Beneficiary]:
    """Twenty years old, and as far on the way to answering for themselves as ``status`` says."""
    user, row = new_graduate(school)
    now, born = timezone.now(), date(timezone.localdate().year - 20, 1, 1)
    case: dict[str, Any] = {"status": status.value, "verified_at": now, "verified_by": new_account()}
    if status == MajorityStatus.COMPLETED:
        case |= {"completed_at": now, "adult_user": user}
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(
            date_of_birth=born,
            birth_year=born.year,
            dob_verified_at=now,
            dob_verified_by=new_account(),
            attained_majority_at=now,
        )
        MajorityTransitionCase.objects.update_or_create(beneficiary=row, defaults=case)
        row.refresh_from_db()
    return user, row


def end_access(user: AppUser) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=user).update(revoked_at=timezone.now())


def hold_account(user: AppUser, held: bool = True) -> None:
    """As a restore leaves every account, until someone releases it."""
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=user.pk).update(recovery_pending=held)
        user.refresh_from_db()


def supervisor(user: AppUser) -> rooms.Invitee:
    return rooms.Invitee(user.pk, Capacity.SUPERVISOR)


def later(**ahead: float) -> datetime:
    return timezone.now() + timedelta(**ahead)
