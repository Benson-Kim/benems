"""Taking in what devices send: messages, and the changes of keys that decide who can read them.

One room at a time: its row stays locked while a message or change is taken in, so of two changes to the same keys the
second finds that they moved on.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import count

from django.db import connection
from django.db.models import Q, QuerySet
from django.db.models.functions import Length

from apps.identity.domain.roles import SensitivityTier
from apps.identity.models import AppUser
from apps.messaging.db.chat_access import DEVICE_SETTING
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.chat_rules import AttachmentStatus, EnvelopeKind
from apps.messaging.domain.errors import (
    InvalidWireError,
    MemberRemovalRequiredError,
    NotInEncryptionError,
    RoomFrozenError,
    StaleEpochError,
)
from apps.messaging.domain.franking import Stamp
from apps.messaging.domain.mls_wire import (
    Commit,
    DeviceName,
    KeyPackage,
    PrivateMessage,
    WireError,
    check_welcome,
    read_commit,
    read_group_info,
    read_private_message,
)
from apps.messaging.models import (
    ChatAttachment,
    ChatDevice,
    ChatEnvelope,
    ChatRoom,
    ChatRoomDeviceLeaf,
    ChatRoomParticipant,
    ChatWelcome,
)
from apps.messaging.services.chat.access import lock_room, reading, writing
from apps.messaging.services.chat.devices import is_approved, lock_devices, own_device, writing_device
from apps.messaging.services.chat.franking_keys import current_key
from apps.messaging.services.chat.key_log import known_head, last_change_of
from apps.messaging.services.chat.removals import (
    Settled,
    close_removals,
    leaves_to_remove,
    pause_unless_watched,
    record_changes,
    settle,
)
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.domain.errors import ConflictError, DomainError, ValidationError
from apps.platform.services.lock_order import LockRank, assert_lock_rank

MAX_PAGE = 200


@dataclass(frozen=True, slots=True)
class NewMessage:
    # Chosen by the sender, so sending it again after a lost reply adds nothing.
    envelope_id: uuid.UUID
    device_id: uuid.UUID
    wire: bytes
    commitment: bytes
    attachment_ids: tuple[uuid.UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class NewCommit:
    envelope_id: uuid.UUID
    device_id: uuid.UUID
    wire: bytes
    # Describes the room as it is once this change is made.
    group_info: bytes
    welcome: bytes | None = None


def _repeated(room: ChatRoom, envelope_id: uuid.UUID, device: ChatDevice, wire: bytes) -> ChatEnvelope | None:
    found = ChatEnvelope.objects.filter(id=envelope_id, room=room).first()
    if found is None:
        return None
    if (found.sender_device_id, bytes(found.mls_wire_bytes)) != (device.pk, wire):
        raise ConflictError("Another message has this id.")
    return found


def _require_epoch(room: ChatRoom, group_id: bytes, epoch: int) -> None:
    if group_id != bytes(room.mls_group_id):
        raise InvalidWireError("The message belongs to another room.")
    if epoch != room.current_epoch:
        raise StaleEpochError(details={"current_epoch": room.current_epoch})


def _removal_required(room: ChatRoom, waiting: Sequence[ChatRoomDeviceLeaf]) -> MemberRemovalRequiredError:
    return MemberRemovalRequiredError(
        details={"current_epoch": room.current_epoch, "leaf_indexes": [leaf.leaf_index for leaf in waiting]}
    )


def _leaf_of(room: ChatRoom, device: ChatDevice) -> ChatRoomDeviceLeaf | None:
    return ChatRoomDeviceLeaf.objects.filter(room=room, device=device, removed_epoch__isnull=True).first()


def _store(room: ChatRoom, envelope: ChatEnvelope, now: datetime) -> ChatEnvelope:
    room.last_room_seq += 1
    room.last_activity_at = now
    room.save(
        update_fields=[
            "last_room_seq",
            "last_activity_at",
            "current_epoch",
            "heal_required",
            "group_info",
            "group_info_epoch",
        ]
    )
    envelope.room_seq = room.last_room_seq
    envelope.server_created_at = now
    envelope.save(force_insert=True)
    return envelope


# Messages


def send_message(actor: AppUser, room_id: uuid.UUID, new: NewMessage, *, now: datetime) -> ChatEnvelope:
    message = _read_message(new)
    with writing(actor, now) as caller:
        caller.decision()
        device = writing_device(caller, new.device_id)
        room, membership = lock_room(caller, room_id)
        with caller.elevated():
            repeated = _repeated(room, new.envelope_id, device, new.wire)
            if repeated is not None:
                return repeated
            found = settle(room, now)
            outcome = _take_message(room, membership, device, new, message, now)
        record_changes(room, found)
        announce_rooms([room_id])
    # Refused only once the transaction has kept what it found out about people who lost access.
    if isinstance(outcome, DomainError):
        raise outcome
    return outcome


def _read_message(new: NewMessage) -> PrivateMessage:
    try:
        message = read_private_message(new.wire)
    except WireError as error:
        raise InvalidWireError(str(error)) from None
    if len(new.commitment) != rules.DIGEST or message.authenticated_data != new.envelope_id.bytes + new.commitment:
        raise InvalidWireError("The message is not bound to its id and commitment.")
    if (
        len(set(new.attachment_ids)) != len(new.attachment_ids)
        or len(new.attachment_ids) > rules.MAX_LINKED_ATTACHMENTS
    ):
        raise ValidationError(f"A message carries up to {rules.MAX_LINKED_ATTACHMENTS} different files.")
    return message


def _take_message(
    room: ChatRoom,
    membership: ChatRoomParticipant,
    device: ChatDevice,
    new: NewMessage,
    message: PrivateMessage,
    now: datetime,
) -> ChatEnvelope | DomainError:
    waiting = leaves_to_remove(room)
    if waiting:
        return _removal_required(room, waiting)
    if room.is_frozen_pending_supervisor:
        return RoomFrozenError()
    _require_epoch(room, message.group_id, message.epoch)
    if _leaf_of(room, device) is None:
        return NotInEncryptionError()
    _send_attachments(room, membership.user_id, new.attachment_ids, now)
    key_id, key = current_key()
    stamp = Stamp(
        key_id=key_id,
        room_id=room.pk,
        epoch=message.epoch,
        message_id=new.envelope_id,
        sender_user_id=membership.user_id,
        sender_device_id=device.pk,
        created_at=now,
        attachment_ids=new.attachment_ids,
        commitment=new.commitment,
    )
    return _store(
        room,
        ChatEnvelope(
            id=new.envelope_id,
            room=room,
            kind=EnvelopeKind.APPLICATION.value,
            epoch=message.epoch,
            sender_user_id=membership.user_id,
            sender_device=device,
            mls_wire_bytes=new.wire,
            linked_attachment_ids=sorted(new.attachment_ids),
            franking_commitment=new.commitment,
            server_franking_key_id=key_id,
            server_franking_tag=stamp.tag(key),
        ),
        now,
    )


def _send_attachments(room: ChatRoom, sender_id: uuid.UUID, ids: Collection[uuid.UUID], now: datetime) -> None:
    if not ids:
        return
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "chat attachments", step=1)
    own = ChatAttachment.objects.filter(
        pk__in=ids, room=room, uploaded_by=sender_id, status=AttachmentStatus.STORED.value
    )
    if len(own.select_for_update().order_by("pk")) != len(ids):
        raise ValidationError("A message carries only files its sender added to this conversation.")
    own.filter(sent_at__isnull=True).update(sent_at=now)


# Changes of keys


def post_commit(actor: AppUser, room_id: uuid.UUID, new: NewCommit, *, now: datetime) -> ChatEnvelope:
    commit = _read_change(new)
    with writing(actor, now, people={package.leaf.name.user_id for package in commit.added}) as caller:
        caller.decision()
        own = writing_device(caller, new.device_id)
        with caller.elevated():
            # Held, so a device that is being removed is either found here or finds its new place in the room.
            named = [package.leaf.name.device_id for package in commit.added]
            devices = {device.pk: device for device in lock_devices(Q(pk__in=[own.pk, *named]))}
        room, _ = lock_room(caller, room_id)
        with caller.elevated():
            repeated = _repeated(room, new.envelope_id, devices[own.pk], new.wire)
            if repeated is not None:
                return repeated
            found = settle(room, now)
            outcome = _take_commit(room, devices[own.pk], devices, new, commit, found, now)
        record_changes(room, found)
        if isinstance(outcome, ChatEnvelope) and (commit.added or commit.removed):
            caller.record(
                "chat_room.change_devices",
                "chat_room",
                room_id,
                caller.decision(),
                is_safeguarding=room.sensitivity_tier == SensitivityTier.SAFEGUARDING,
                epoch=commit.epoch + 1,
                added=len(commit.added),
                removed=len(commit.removed),
            )
        announce_rooms([room_id])
    if isinstance(outcome, DomainError):
        raise outcome
    return outcome


def _read_change(new: NewCommit) -> Commit:
    try:
        commit = read_commit(new.wire)
        info = read_group_info(new.group_info)
        if new.welcome is not None:
            check_welcome(new.welcome)
    except WireError as error:
        raise InvalidWireError(str(error)) from None
    if (info.group_id, info.epoch) != (commit.group_id, commit.epoch + 1):
        raise InvalidWireError("The description of the room does not match the change.")
    if bool(commit.added) != (new.welcome is not None):
        raise InvalidWireError("Devices that are added need a welcome, and only they do.")
    return commit


def _take_commit(
    room: ChatRoom,
    device: ChatDevice,
    devices: dict[uuid.UUID, ChatDevice],
    new: NewCommit,
    commit: Commit,
    found: Settled,
    now: datetime,
) -> ChatEnvelope | DomainError:
    _require_epoch(room, commit.group_id, commit.epoch)
    leaves = {
        leaf.leaf_index: leaf for leaf in ChatRoomDeviceLeaf.objects.filter(room=room, removed_epoch__isnull=True)
    }
    waiting = leaves_to_remove(room)
    own_leaf = next((leaf for leaf in leaves.values() if leaf.device_id == device.pk), None)
    _check_removed(commit, leaves, waiting, device)
    if commit.sender_leaf is None:
        if own_leaf is not None and own_leaf.leaf_index not in commit.removed:
            raise InvalidWireError("A device that rejoins gives up its old place.")
        missed = [leaf for leaf in waiting if leaf.leaf_index not in commit.removed]
        gone = {leaf.leaf_index for leaf in waiting} | set(commit.removed)
        # Rejoining cannot take others out. It is let through only when nobody is left who could.
        if missed and set(leaves) - gone:
            return _removal_required(room, waiting)
    else:
        if own_leaf is None or own_leaf.leaf_index != commit.sender_leaf:
            return NotInEncryptionError()
        if not {leaf.leaf_index for leaf in waiting} <= set(commit.removed):
            return _removal_required(room, waiting)
    if commit.path_leaf is not None and (
        commit.path_leaf.name != DeviceName(device.user_id, device.pk)
        or commit.path_leaf.signature_key != bytes(device.identity_public_key_p256)
    ):
        raise InvalidWireError("The change names another device as its sender.")
    _check_log_head(commit, [device.pk, *(package.leaf.name.device_id for package in commit.added)])

    epoch = commit.epoch + 1
    kept = {index for index in leaves if index not in commit.removed}
    ChatRoomDeviceLeaf.objects.filter(pk__in=[leaves[index].pk for index in commit.removed]).update(removed_epoch=epoch)
    joining = _joining(commit, devices, {member.user_id for member in found.members}, kept, leaves, now)
    if commit.sender_leaf is None:
        joining = [device]
    places = _free_places(kept, len(joining))
    signer = places[0] if commit.sender_leaf is None else commit.sender_leaf
    info = read_group_info(new.group_info)
    if info.signer != signer:
        raise InvalidWireError("The description of the room was signed by another device.")
    # Whoever joins compares this head with its own key log, so a wrong one keeps it out. Rejoining leaves it as it was.
    head = commit.key_log_head
    if commit.sender_leaf is None:
        head = read_group_info(bytes(room.group_info or b"")).key_log_head
    if info.key_log_head != head:
        raise InvalidWireError("The description of the room shows another key log than its last change.")
    close_removals(room, epoch, now)
    room.heal_required = bool(leaves_to_remove(room))
    room.current_epoch = epoch
    room.group_info = new.group_info
    room.group_info_epoch = epoch
    envelope = _store(
        room,
        ChatEnvelope(
            id=new.envelope_id,
            room=room,
            kind=EnvelopeKind.COMMIT.value,
            epoch=commit.epoch,
            committed_epoch=epoch,
            sender_user_id=device.user_id,
            sender_device=device,
            mls_wire_bytes=new.wire,
        ),
        now,
    )
    ChatRoomDeviceLeaf.objects.bulk_create(
        ChatRoomDeviceLeaf(room=room, user_id=one.user_id, device=one, leaf_index=place, added_epoch=epoch)
        for one, place in zip(joining, places, strict=True)
    )
    if new.welcome is not None:
        ChatWelcome.objects.bulk_create(
            ChatWelcome(
                room=room,
                device=one,
                user_id=one.user_id,
                welcome=new.welcome,
                epoch=epoch,
                commit_envelope_id=envelope.id,
                commit_envelope_created_at=envelope.server_created_at,
                created_at=now,
            )
            for one in joining
        )
    pause_unless_watched(room, now)
    return envelope


def _check_removed(
    commit: Commit, leaves: dict[int, ChatRoomDeviceLeaf], waiting: Sequence[ChatRoomDeviceLeaf], device: ChatDevice
) -> None:
    """A device takes out those who must go and its owner's own devices, and nobody else."""
    allowed = {leaf.leaf_index for leaf in waiting}
    allowed |= {index for index, leaf in leaves.items() if leaf.user_id == device.user_id}
    if commit.sender_leaf is None:
        allowed = {index for index in allowed if leaves[index].user_id == device.user_id}
    else:
        allowed.discard(commit.sender_leaf)
    if not set(commit.removed) <= allowed:
        raise InvalidWireError("The change removes a device that may stay.")


def _check_log_head(commit: Commit, device_ids: list[uuid.UUID]) -> None:
    if known_head(commit.key_log_head).sequence < last_change_of(device_ids):
        raise ConflictError("The key log has moved on. Fetch it, then try again.")


def _joining(
    commit: Commit,
    devices: dict[uuid.UUID, ChatDevice],
    member_ids: set[uuid.UUID],
    kept: set[int],
    leaves: dict[int, ChatRoomDeviceLeaf],
    now: datetime,
) -> list[ChatDevice]:
    inside = {leaves[index].device_id for index in kept}
    joining: list[ChatDevice] = []
    for package in commit.added:
        device = devices.get(package.leaf.name.device_id)
        if device is None or not device.is_active or device.user_id != package.leaf.name.user_id:
            raise ConflictError("One of the added devices is no longer in use.")
        if device.user_id not in member_ids:
            raise ConflictError("One of the added devices belongs to someone who is not in the conversation.")
        if not is_approved(device, now):
            raise ConflictError("One of the added devices needs its owner's passkey first.")
        if device.pk in inside:
            raise ConflictError("One of the added devices is in the conversation already.")
        _check_package(package, device, now)
        inside.add(device.pk)
        joining.append(device)
    return joining


def _check_package(package: KeyPackage, device: ChatDevice, now: datetime) -> None:
    try:
        package.verify(bytes(device.identity_public_key_p256))
        package.lasts_until(now, rules.KEY_PACKAGE_LIFE)
    except WireError as error:
        raise InvalidWireError(str(error)) from None


def _free_places(taken: set[int], wanted: int) -> list[int]:
    """The key tree gives each new device the lowest place that is empty."""
    free = (index for index in count() if index not in taken)
    return [next(free) for _ in range(wanted)]


# Reading


@dataclass(frozen=True, slots=True)
class EnvelopePage:
    items: list[ChatEnvelope]
    has_more: bool


def list_envelopes(actor: AppUser, room_id: uuid.UUID, *, after_seq: int, limit: int, now: datetime) -> EnvelopePage:
    with reading(actor, now) as caller:
        caller.membership(room_id)
        rows = ChatEnvelope.objects.filter(room=room_id, room_seq__gt=after_seq).order_by("room_seq")
        return _page(rows, min(limit, MAX_PAGE))


def _page(rows: QuerySet[ChatEnvelope], limit: int) -> EnvelopePage:
    """Measured before it is read, so that a few hundred of the largest messages are never in memory together."""
    sizes = list(rows.values_list("room_seq", Length("mls_wire_bytes"))[: limit + 1])
    last, carried = 0, 0
    for place, (seq, size) in enumerate(sizes[:limit]):
        carried += size
        if place and carried > rules.MAX_PAGE_BYTES:
            break
        last = seq
    return EnvelopePage(list(rows.filter(room_seq__lte=last)), bool(sizes) and last < sizes[-1][0])


def _name_device(device_id: uuid.UUID) -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config(%s, %s, true)", [DEVICE_SETTING, str(device_id)])


def list_welcomes(actor: AppUser, device_id: uuid.UUID, *, now: datetime) -> list[ChatWelcome]:
    with reading(actor, now) as caller:
        caller.decision()
        device = own_device(caller, device_id)
        _name_device(device.pk)
        rooms = caller.memberships().values("room_id")
        return list(
            ChatWelcome.objects.filter(device=device, user=actor, room__in=rooms).order_by("created_at")[:MAX_PAGE]
        )


def drop_welcome(actor: AppUser, device_id: uuid.UUID, welcome_id: uuid.UUID, *, now: datetime) -> None:
    """Once the device is in the room its welcome is of no more use."""
    with writing(actor, now) as caller:
        caller.decision()
        device = own_device(caller, device_id)
        with caller.elevated():
            ChatWelcome.objects.filter(pk=welcome_id, device=device).delete()


def clear_old_welcomes(now: datetime) -> int:
    """A device away for this long rejoins by itself instead."""
    return ChatWelcome.objects.filter(created_at__lte=now - timedelta(days=30)).delete()[0]
