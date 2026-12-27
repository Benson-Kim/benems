"""The devices a person chats from: adding one, vouching for one, taking one away, and their one-time keys."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from django.db.models import Q

from apps.identity.domain.roles import PRIVILEGED_ROLES, Role
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_whole_actor
from apps.identity.services.passkeys import PasskeyStatement, verify_statement
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.chat_rules import KeyEvent, RemovalReason
from apps.messaging.domain.errors import InvalidWireError
from apps.messaging.domain.mls_wire import DeviceName, WireError, read_key_package
from apps.messaging.models import ChatDevice, ChatRoom, ChatRoomDeviceLeaf, DeviceKeyPackage
from apps.messaging.services.chat.access import ChatCaller, clears_safeguarding, lock_rooms, reading, writing
from apps.messaging.services.chat.key_log import append_entry
from apps.messaging.services.chat.removals import open_removal
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.domain.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ValidationError,
)
from apps.platform.services.live_signals import Signal, announce
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.ratelimit import check_rate_limit

ENROLL_LABEL = b"benems-chat-device-enroll-v1"
VOUCH_LABEL = b"benems-chat-device-cross-sign-v1"
NOT_FOUND = "Device not found."


def enrolment_digest(user_id: uuid.UUID, device_id: uuid.UUID, public_key: bytes) -> bytes:
    return hashlib.sha256(ENROLL_LABEL + user_id.bytes + device_id.bytes + public_key).digest()


def vouching_text(user_id: uuid.UUID, device_id: uuid.UUID, public_key: bytes) -> bytes:
    return VOUCH_LABEL + user_id.bytes + device_id.bytes + public_key


@dataclass(frozen=True, slots=True)
class NewDevice:
    device_id: uuid.UUID
    public_key: bytes
    label: str
    passkey: PasskeyStatement | None = None


def needs_passkey(user: AppUser, now: datetime) -> bool:
    """Whether any access the person holds is one that a stolen session must not be able to add a device to."""
    grants = [grant for grant in load_whole_actor(user).grants if grant.is_live(now)]
    return user.is_staff or any(grant.role in PRIVILEGED_ROLES or clears_safeguarding(grant) for grant in grants)


def _check_key(public_key: bytes) -> None:
    try:
        if len(public_key) != rules.P256_POINT:
            raise ValueError
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
    except ValueError:
        raise ValidationError("The device key is not valid.") from None


def lock_devices(condition: Q) -> list[ChatDevice]:
    assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "chat devices")
    return list(ChatDevice.objects.select_for_update().filter(condition).order_by("pk"))


def enroll_device(actor: AppUser, new: NewDevice, *, now: datetime) -> ChatDevice:
    _check_key(new.public_key)
    with writing(actor, now, alone=True) as caller:
        decision = caller.decision()
        if new.passkey is not None:
            verify_statement(caller.user, new.passkey, enrolment_digest(actor.pk, new.device_id, new.public_key))
        elif needs_passkey(caller.user, now):
            raise ValidationError("Your role needs a passkey to approve each device.", details={"field": "passkey"})
        with caller.elevated():
            active = lock_devices(Q(user=actor, revoked_at__isnull=True))
            taken = {device.slot for device in active}
            slot = next((one for one in range(1, rules.MAX_ACTIVE_DEVICES + 1) if one not in taken), None)
            if slot is None:
                raise ConflictError("You already chat from five devices. Remove one first.")
            if ChatDevice.objects.filter(Q(pk=new.device_id) | Q(identity_public_key_p256=new.public_key)).exists():
                raise ConflictError("This device is already registered.")
            device = ChatDevice.objects.create(
                id=new.device_id,
                user=caller.user,
                slot=slot,
                label=new.label,
                identity_public_key_p256=new.public_key,
                passkey_credential_id=new.passkey.credential_id if new.passkey else None,
                passkey_binding_signature=new.passkey.signature if new.passkey else None,
                passkey_authenticator_data=new.passkey.authenticator_data if new.passkey else None,
                passkey_client_data=new.passkey.client_data if new.passkey else None,
                enrolled_at=now,
            )
            append_entry(KeyEvent.DEVICE_ENROLLED, device, now)
        caller.record("chat_device.enroll", "chat_device", device.pk, decision, passkey=new.passkey is not None)
    return device


def own_device(caller: ChatCaller, device_id: uuid.UUID) -> ChatDevice:
    device = ChatDevice.objects.filter(pk=device_id, user=caller.user, revoked_at__isnull=True).first()
    if device is None:
        raise NotFoundError(NOT_FOUND)
    return device


def is_approved(device: ChatDevice, now: datetime) -> bool:
    """A role given after the device was added can ask for a passkey the device never had."""
    return device.passkey_credential_id is not None or not needs_passkey(device.user, now)


def writing_device(caller: ChatCaller, device_id: uuid.UUID) -> ChatDevice:
    """For everything that lets the device into a room or speak in one."""
    device = own_device(caller, device_id)
    if device.passkey_credential_id is None and needs_passkey(caller.user, caller.now):
        raise PermissionDeniedError(
            "Your role needs a passkey for each device. Remove this device from chat, then add it again with yours.",
            details={"policy_id": "pol.chat.device_passkey"},
        )
    return device


def list_own_devices(actor: AppUser, *, now: datetime) -> list[tuple[ChatDevice, int]]:
    """With how many one-time keys others can still take."""
    with reading(actor, now) as caller:
        caller.decision()
        devices = list(ChatDevice.objects.filter(user=actor).order_by("revoked_at", "-enrolled_at", "pk"))
        left = {
            device.pk: DeviceKeyPackage.objects.filter(
                device=device, claimed_at__isnull=True, is_last_resort=False, not_after__gt=now
            ).count()
            for device in devices
            if device.is_active
        }
    return [(device, left.get(device.pk, 0)) for device in devices]


def vouch_for_device(
    actor: AppUser, device_id: uuid.UUID, by_device_id: uuid.UUID, signature: bytes, *, now: datetime
) -> ChatDevice:
    """One of the person's devices states that another is theirs too."""
    with writing(actor, now, alone=True) as caller:
        decision = caller.decision()
        with caller.elevated():
            found = {
                device.pk: device
                for device in lock_devices(Q(user=actor, pk__in=[device_id, by_device_id], revoked_at__isnull=True))
            }
            if len(found) != 2:
                raise NotFoundError(NOT_FOUND)
            device, voucher = found[device_id], found[by_device_id]
            if device.cross_signed_by_id is not None:
                raise ConflictError("This device was already confirmed.")
            _check_vouching(voucher, device, signature)
            device.cross_signed_by = voucher
            device.cross_signature = signature
            device.cross_signed_at = now
            device.save(update_fields=["cross_signed_by", "cross_signature", "cross_signed_at"])
            append_entry(KeyEvent.DEVICE_VOUCHED, device, now)
        caller.record("chat_device.vouch", "chat_device", device.pk, decision, by_device_id=str(by_device_id))
    return device


def _check_vouching(voucher: ChatDevice, device: ChatDevice, signature: bytes) -> None:
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), bytes(voucher.identity_public_key_p256))
    text = vouching_text(device.user_id, device.pk, bytes(device.identity_public_key_p256))
    try:
        key.verify(signature, text, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise ValidationError("The other device did not confirm this one.") from None


def revoke_device(actor: AppUser, device_id: uuid.UUID, *, now: datetime) -> ChatDevice:
    """The device keeps what it has read. It gets nothing new: every room it is in waits until it is taken out."""
    with writing(actor, now, alone=True) as caller:
        decision = caller.decision()
        with caller.elevated():
            found = lock_devices(Q(user=actor, pk=device_id))
            if not found:
                raise NotFoundError(NOT_FOUND)
            device = found[0]
            if not device.is_active:
                raise ConflictError("This device was already removed.")
            device.slot = None
            device.revoked_at = now
            device.revoked_by = caller.user
            device.save(update_fields=["slot", "revoked_at", "revoked_by"])
            room_ids = _rooms_of(device)
            for room in lock_rooms(*room_ids).values():
                open_removal(room, device.user_id, device, RemovalReason.DEVICE_REVOKED, now)
            append_entry(KeyEvent.DEVICE_REVOKED, device, now)
        caller.record("chat_device.revoke", "chat_device", device.pk, decision, rooms=len(room_ids))
        announce(Signal.ACCESS_CHANGED, {"device_id": str(device.pk)})
        announce_rooms(room_ids)
    return device


def _rooms_of(device: ChatDevice) -> list[uuid.UUID]:
    leaves = ChatRoomDeviceLeaf.objects.filter(device=device, removed_epoch__isnull=True)
    return sorted(leaves.values_list("room_id", flat=True))


# One-time keys


def add_key_packages(
    actor: AppUser, device_id: uuid.UUID, packages: Sequence[bytes], last_resort: bytes | None, *, now: datetime
) -> int:
    """How many one-time keys the device now has. A new last resort takes the place of the one before."""
    with writing(actor, now) as caller:
        caller.decision()
        device = own_device(caller, device_id)
        rows = [_package(device, data, is_last_resort=False, now=now) for data in packages]
        with caller.elevated():
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "chat devices")
            ChatDevice.objects.select_for_update().get(pk=device.pk)
            stored = DeviceKeyPackage.objects.filter(device=device)
            left = stored.filter(is_last_resort=False, claimed_at__isnull=True, not_after__gt=now).count()
            if left + len(rows) > rules.MAX_STORED_KEY_PACKAGES:
                raise ConflictError("This device already has enough one-time keys.")
            if last_resort is not None:
                rows.append(_package(device, last_resort, is_last_resort=True, now=now))
                stored.filter(is_last_resort=True).delete()
            digests = [row.package_sha256 for row in rows]
            if DeviceKeyPackage.objects.filter(package_sha256__in=digests).exists() or len(set(digests)) != len(rows):
                raise ConflictError("A one-time key was sent before.")
            DeviceKeyPackage.objects.bulk_create(rows)
    return left + len(packages)


def _package(device: ChatDevice, data: bytes, *, is_last_resort: bool, now: datetime) -> DeviceKeyPackage:
    try:
        package = read_key_package(data)
        package.verify(bytes(device.identity_public_key_p256))
        if package.leaf.name != DeviceName(device.user_id, device.pk):
            raise WireError("The key package names another device.")
        until = package.lasts_until(now, rules.KEY_PACKAGE_LIFE)
    except WireError as error:
        raise InvalidWireError(str(error)) from None
    return DeviceKeyPackage(
        device=device,
        package=data,
        package_sha256=hashlib.sha256(data).digest(),
        is_last_resort=is_last_resort,
        uploaded_at=now,
        not_after=min(datetime.fromtimestamp(until, UTC), now + rules.KEY_PACKAGE_LIFE),
    )


@dataclass(frozen=True, slots=True)
class ClaimedPackage:
    device: ChatDevice
    package: bytes
    is_last_resort: bool


def _may_use_reserve(caller: ChatCaller, target_user_id: uuid.UUID) -> bool:
    return (
        target_user_id == caller.user.pk
        or caller.grant.role in {Role.SYSTEM_ADMIN, Role.ACCESS_ADMINISTRATOR}
        or clears_safeguarding(caller.grant)
    )


def claim_key_packages(
    actor: AppUser, room_id: uuid.UUID, target_user_id: uuid.UUID, *, now: datetime
) -> list[ClaimedPackage]:
    """One key for each device of someone in the same room that is not part of its encryption yet."""
    with reading(actor, now) as caller:
        membership = caller.membership(room_id)
        with caller.elevated():
            _require_member(membership.room, target_user_id)
            inside = ChatRoomDeviceLeaf.objects.filter(room=room_id, removed_epoch__isnull=True)
            outside = (
                ChatDevice.objects.filter(user=target_user_id, revoked_at__isnull=True)
                .exclude(pk__in=inside.values("device_id"))
                .select_related("user")
                .order_by("pk")
            )
            wanted = [device.pk for device in outside if is_approved(device, now)]
    # Counted before the work and apart from it, so an attempt that fails still counts.
    allowed = [
        device_id
        for device_id in wanted
        if check_rate_limit(f"chat-key-claim:{actor.pk}:{device_id}", rules.CLAIMS_PER_HOUR, 3600)
    ]
    if wanted and not allowed:
        raise RateLimitError("Too many keys were taken for this person. Try again in an hour.")
    with writing(actor, now, people=[target_user_id]) as caller:
        # Asked again: either of the two may have left since.
        membership = caller.membership(room_id)
        with caller.elevated():
            _require_member(membership.room, target_user_id)
            return _claim_each(caller, target_user_id, allowed)


def _require_member(room: ChatRoom, user_id: uuid.UUID) -> None:
    if not room.participants.filter(user=user_id, left_at__isnull=True).exists():
        raise NotFoundError("This person is not in the room.")


def _claim_each(caller: ChatCaller, owner_id: uuid.UUID, device_ids: Sequence[uuid.UUID]) -> list[ClaimedPackage]:
    reserve = _may_use_reserve(caller, owner_id)
    devices = lock_devices(Q(pk__in=device_ids, revoked_at__isnull=True))
    claimed = [_claim(device, caller.user, caller.now, reserve=reserve) for device in devices]
    return [item for item in claimed if item is not None]


def _claim(device: ChatDevice, actor: AppUser, now: datetime, *, reserve: bool) -> ClaimedPackage | None:
    usable = DeviceKeyPackage.objects.filter(device=device, claimed_at__isnull=True, not_after__gt=now)
    fresh = list(usable.filter(is_last_resort=False).order_by("uploaded_at", "pk")[: rules.RESERVED_KEY_PACKAGES + 1])
    if fresh and (reserve or len(fresh) > rules.RESERVED_KEY_PACKAGES):
        taken = fresh[0]
        taken.claimed_at = now
        taken.claimed_by = actor
        taken.save(update_fields=["claimed_at", "claimed_by"])
        return ClaimedPackage(device, bytes(taken.package), is_last_resort=False)
    spare = usable.filter(is_last_resort=True).first()
    if spare is None:
        return None
    device.last_resort_used_at = now
    device.save(update_fields=["last_resort_used_at"])
    return ClaimedPackage(device, bytes(spare.package), is_last_resort=True)


def clear_old_packages(now: datetime) -> int:
    old = DeviceKeyPackage.objects.filter(Q(not_after__lte=now) | Q(claimed_at__lte=now - timedelta(days=1)))
    return old.delete()[0]
