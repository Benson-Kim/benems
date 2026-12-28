"""Records of end-to-end encrypted chat. The server keeps who, where and when, and never what was said, except what
someone chose to reveal in a safeguarding report."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, ClassVar

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.filestore.models import DiscardedObject, LeasedJob
from apps.filestore.storage import Area
from apps.identity.domain.roles import SCOPE_CHOICES, ScopeType, SensitivityTier
from apps.messaging.db.fields import UuidListField, between_bytes, empty_or, has_bytes
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.chat_rules import (
    AttachmentStatus,
    Capacity,
    EnvelopeKind,
    KdfProfile,
    KeyEvent,
    MinorPolicy,
    RemovalReason,
    ReportKind,
    ReportStatus,
    RoomKind,
    ScanVerdict,
)
from apps.platform.db.model_checks import choices, filled, one_of, sealed
from apps.workspaces.models import CrossCommitteeCollaborationLink

MAX_LABEL = 60
MAX_VAULT = 262_144
_ORGANIZATION = ScopeType.ORGANIZATION.value


def _person(*, null: bool = False) -> models.ForeignKey[Any, Any]:
    return models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=null, related_name="+")


def _scope_is_registered(kind: str, scope: str) -> Q:
    return Q(**{kind: _ORGANIZATION, f"{scope}__isnull": True}) | (
        ~Q(**{kind: _ORGANIZATION}) & Q(**{f"{scope}__isnull": False})
    )


class ChatDevice(models.Model):
    """One browser of one person. Its private key never leaves it."""

    # Chosen by the browser, because the statements that vouch for the key name it.
    id = models.UUIDField(primary_key=True)
    user = _person()
    # Numbers the active devices of one person, which limits how many there can be.
    slot = models.PositiveSmallIntegerField(null=True)
    label = models.CharField(max_length=MAX_LABEL, blank=True)
    identity_public_key_p256 = models.BinaryField()
    passkey_credential_id = models.BinaryField(null=True)
    passkey_binding_signature = models.BinaryField(null=True)
    # What the passkey signed besides the statement itself, without which its signature cannot be checked again.
    passkey_authenticator_data = models.BinaryField(null=True)
    passkey_client_data = models.BinaryField(null=True)
    cross_signed_by = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="+")
    cross_signature = models.BinaryField(null=True)
    cross_signed_at = models.DateTimeField(null=True)
    enrolled_at = models.DateTimeField(default=timezone.now, editable=False)
    last_resort_used_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)
    revoked_by = _person(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "slot"], condition=Q(revoked_at__isnull=True), name="messaging_device_slot_free"
            ),
            models.UniqueConstraint(fields=["identity_public_key_p256"], name="messaging_device_key_unique"),
            models.UniqueConstraint(fields=["id", "user"], name="messaging_device_id_holder_unique"),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=False, slot__isnull=True, revoked_by__isnull=False)
                | Q(
                    revoked_at__isnull=True,
                    revoked_by__isnull=True,
                    slot__gte=1,
                    slot__lte=rules.MAX_ACTIVE_DEVICES,
                ),
                name="messaging_device_active_has_slot",
            ),
            models.CheckConstraint(
                condition=has_bytes("identity_public_key_p256", rules.P256_POINT), name="messaging_device_key_size"
            ),
            models.CheckConstraint(
                condition=Q(
                    passkey_credential_id__isnull=True,
                    passkey_binding_signature__isnull=True,
                    passkey_authenticator_data__isnull=True,
                    passkey_client_data__isnull=True,
                )
                | Q(
                    passkey_credential_id__isnull=False,
                    passkey_binding_signature__isnull=False,
                    passkey_authenticator_data__isnull=False,
                    passkey_client_data__isnull=False,
                ),
                name="messaging_device_passkey_complete",
            ),
            models.CheckConstraint(
                condition=Q(cross_signed_by__isnull=True, cross_signature__isnull=True, cross_signed_at__isnull=True)
                | (
                    Q(cross_signed_by__isnull=False, cross_signature__isnull=False, cross_signed_at__isnull=False)
                    & ~Q(cross_signed_by=F("id"))
                ),
                name="messaging_device_vouching_complete",
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None


class DeviceKeyPackage(models.Model):
    """A one-time key that lets others add this device to a room while it is offline."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(ChatDevice, on_delete=models.PROTECT, related_name="key_packages")
    package = models.BinaryField()
    package_sha256 = models.BinaryField()
    # The one that is given out when no other is left. It is never used up.
    is_last_resort = models.BooleanField(default=False)
    uploaded_at = models.DateTimeField(default=timezone.now, editable=False)
    not_after = models.DateTimeField()
    claimed_at = models.DateTimeField(null=True)
    claimed_by = _person(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["package_sha256"], name="messaging_keypackage_once"),
            models.UniqueConstraint(
                fields=["device"], condition=Q(is_last_resort=True), name="messaging_keypackage_one_last_resort"
            ),
            models.CheckConstraint(
                condition=Q(not_after__gt=F("uploaded_at"))
                & Q(not_after__lte=F("uploaded_at") + rules.KEY_PACKAGE_LIFE),
                name="messaging_keypackage_short_lived",
            ),
            models.CheckConstraint(
                condition=Q(claimed_at__isnull=True, claimed_by__isnull=True)
                | Q(claimed_at__isnull=False, claimed_by__isnull=False, is_last_resort=False),
                name="messaging_keypackage_claim_complete",
            ),
        ]
        indexes = [
            models.Index(
                fields=["device", "uploaded_at"], condition=Q(claimed_at__isnull=True), name="messaging_keypackage_free"
            )
        ]

    def __str__(self) -> str:
        return str(self.id)


class ChatKeyTransparencyEntry(models.Model):
    """One line of the public key log. It names nobody: ids and keys only."""

    sequence = models.BigIntegerField(primary_key=True)
    event = models.CharField(max_length=24, choices=choices(KeyEvent))
    user_id = models.UUIDField()
    device_id = models.UUIDField()
    public_key_hex = models.CharField(max_length=2 * rules.P256_POINT)
    prev_entry_hash = models.BinaryField()
    entry_hash = models.BinaryField(unique=True)
    created_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(sequence__gte=1), name="messaging_keylog_starts_at_one"),
            models.CheckConstraint(condition=one_of("event", KeyEvent), name="messaging_keylog_known_event"),
            models.CheckConstraint(
                condition=Q(public_key_hex__regex=r"^04[0-9a-f]{128}$"), name="messaging_keylog_key_shape"
            ),
            models.CheckConstraint(
                condition=has_bytes("prev_entry_hash", rules.DIGEST) & has_bytes("entry_hash", rules.DIGEST),
                name="messaging_keylog_hash_size",
            ),
            models.UniqueConstraint(fields=["prev_entry_hash"], name="messaging_keylog_never_forks"),
        ]
        indexes = [models.Index(fields=["user_id", "sequence"], name="messaging_keylog_person_idx")]

    def __str__(self) -> str:
        return str(self.sequence)


class ChatRoom(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mls_group_id = models.BinaryField(unique=True)
    room_kind = models.CharField(max_length=32, choices=choices(RoomKind))
    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    scope_id = models.UUIDField(null=True)
    collaboration_link = models.ForeignKey(
        CrossCommitteeCollaborationLink, on_delete=models.PROTECT, null=True, related_name="+"
    )
    sensitivity_tier = models.CharField(
        max_length=16, choices=choices(SensitivityTier), default=SensitivityTier.STANDARD.value
    )
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, null=True, related_name="+")
    sealed_title = models.TextField(blank=True)
    current_epoch = models.BigIntegerField(default=0)
    last_room_seq = models.BigIntegerField(default=0)
    # Someone who may no longer read is still part of the encryption. Until a member removes them, nobody can write.
    heal_required = models.BooleanField(default=False)
    is_frozen_pending_supervisor = models.BooleanField(default=False)
    # Lets a device that lost its place rejoin. It is public by design and always describes the current epoch.
    group_info = models.BinaryField(null=True)
    group_info_epoch = models.BigIntegerField(null=True)
    created_by = _person()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    last_activity_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=has_bytes("mls_group_id", rules.GROUP_ID), name="messaging_room_group_id_size"
            ),
            models.CheckConstraint(condition=one_of("room_kind", RoomKind), name="messaging_room_known_kind"),
            models.CheckConstraint(condition=one_of("scope_type", ScopeType), name="messaging_room_known_scope_type"),
            models.CheckConstraint(
                condition=_scope_is_registered("scope_type", "scope_id"), name="messaging_room_scope_registered"
            ),
            models.CheckConstraint(
                condition=one_of("sensitivity_tier", SensitivityTier), name="messaging_room_known_tier"
            ),
            models.CheckConstraint(
                condition=Q(
                    room_kind__in=sorted(rules.ABOUT_A_BENEFICIARY),
                    beneficiary__isnull=False,
                    scope_type=ScopeType.GRADUATE.value,
                    scope_id=F("beneficiary_id"),
                )
                | (~Q(room_kind__in=sorted(rules.ABOUT_A_BENEFICIARY)) & Q(beneficiary__isnull=True)),
                name="messaging_room_names_its_beneficiary",
            ),
            models.CheckConstraint(
                condition=(~Q(room_kind=RoomKind.COMMITTEE.value) | Q(scope_type=ScopeType.COMMITTEE.value))
                & (~Q(room_kind=RoomKind.STAKEHOLDER.value) | Q(scope_type=ScopeType.DONOR_PARTNER.value)),
                name="messaging_room_kind_fits_scope",
            ),
            models.CheckConstraint(
                condition=Q(collaboration_link__isnull=True) | Q(room_kind=RoomKind.COMMITTEE.value),
                name="messaging_room_link_between_committees",
            ),
            models.CheckConstraint(condition=sealed("sealed_title"), name="messaging_room_title_sealed"),
            models.CheckConstraint(
                condition=Q(current_epoch__gte=0, last_room_seq__gte=0), name="messaging_room_counts_up"
            ),
        ]
        indexes = [models.Index(fields=["scope_type", "scope_id"], name="messaging_room_scope_idx")]

    def __str__(self) -> str:
        return str(self.id)

    @property
    def kind(self) -> RoomKind:
        return RoomKind(self.room_kind)

    @property
    def is_open_to_donors(self) -> bool:
        """A donor's own people hold access to nothing else, so they enter no other room."""
        return self.scope_type == ScopeType.DONOR_PARTNER

    @property
    def title_key(self) -> tuple[str, uuid.UUID]:
        """Whose key seals the title: a title about a person goes when that person is erased."""
        return ("beneficiary", self.beneficiary_id) if self.beneficiary_id else ("chat_room", self.pk)


class ChatRoomParticipant(models.Model):
    """Someone who may read a room, for as long as they hold access to the place named here."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.ForeignKey(ChatRoom, on_delete=models.PROTECT, related_name="participants")
    user = _person()
    capacity = models.CharField(max_length=16, choices=choices(Capacity), default=Capacity.MEMBER.value)
    # The access that brought them in. The same person acting for another place does not see the room.
    via_scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    via_scope_id = models.UUIDField(null=True)
    is_manager = models.BooleanField(default=False)
    added_by = _person()
    joined_at = models.DateTimeField(default=timezone.now, editable=False)
    left_at = models.DateTimeField(null=True)
    last_read_seq = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["room", "user"], condition=Q(left_at__isnull=True), name="messaging_participant_once"
            ),
            models.CheckConstraint(condition=one_of("capacity", Capacity), name="messaging_participant_capacity"),
            models.CheckConstraint(
                condition=_scope_is_registered("via_scope_type", "via_scope_id"),
                name="messaging_participant_scope_registered",
            ),
        ]
        indexes = [models.Index(fields=["user"], condition=Q(left_at__isnull=True), name="messaging_member_rooms_idx")]

    def __str__(self) -> str:
        return str(self.id)


class ChatRoomDeviceLeaf(models.Model):
    """Which device holds which place in a room's key tree, worked out from the commits the server took in."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.ForeignKey(ChatRoom, on_delete=models.PROTECT, related_name="leaves")
    user = _person()
    device = models.ForeignKey(ChatDevice, on_delete=models.PROTECT, related_name="leaves")
    leaf_index = models.PositiveIntegerField()
    added_epoch = models.BigIntegerField()
    removed_epoch = models.BigIntegerField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["room", "leaf_index"], condition=Q(removed_epoch__isnull=True), name="messaging_leaf_place_free"
            ),
            models.UniqueConstraint(
                fields=["room", "device"], condition=Q(removed_epoch__isnull=True), name="messaging_leaf_device_once"
            ),
            models.CheckConstraint(
                condition=Q(removed_epoch__isnull=True) | Q(removed_epoch__gt=F("added_epoch")),
                name="messaging_leaf_removed_later",
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)


class PendingMemberRemoval(models.Model):
    """A person, or one of their devices, that must leave the room's encryption before anyone writes again."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.ForeignKey(ChatRoom, on_delete=models.PROTECT, related_name="pending_removals")
    user = _person()
    # Null for the whole person.
    device = models.ForeignKey(ChatDevice, on_delete=models.PROTECT, null=True, related_name="+")
    reason = models.CharField(max_length=16, choices=choices(RemovalReason))
    opened_at = models.DateTimeField(default=timezone.now, editable=False)
    closed_at = models.DateTimeField(null=True)
    closed_epoch = models.BigIntegerField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["room", "user"],
                condition=Q(closed_at__isnull=True, device__isnull=True),
                name="messaging_removal_person_once",
            ),
            models.UniqueConstraint(
                fields=["room", "device"],
                condition=Q(closed_at__isnull=True, device__isnull=False),
                name="messaging_removal_device_once",
            ),
            models.CheckConstraint(condition=one_of("reason", RemovalReason), name="messaging_removal_known_reason"),
            models.CheckConstraint(
                condition=Q(closed_at__isnull=True, closed_epoch__isnull=True)
                | Q(closed_at__isnull=False, closed_epoch__isnull=False),
                name="messaging_removal_closed_by_epoch",
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)


class ChatEnvelope(models.Model):
    """One encrypted message or one change of a room's keys, exactly as its sender sent it. Never changed, and removed
    only once it is old enough and nobody has to keep it."""

    pk = models.CompositePrimaryKey("id", "server_created_at")
    id = models.UUIDField()
    server_created_at = models.DateTimeField()
    room = models.ForeignKey(ChatRoom, on_delete=models.PROTECT, related_name="envelopes")
    room_seq = models.BigIntegerField()
    kind = models.CharField(max_length=16, choices=choices(EnvelopeKind))
    # The epoch it was written in, and for a change of keys the one it leads to.
    epoch = models.BigIntegerField()
    committed_epoch = models.BigIntegerField(null=True)
    sender_user = _person()
    sender_device = models.ForeignKey(ChatDevice, on_delete=models.PROTECT, related_name="+")
    mls_wire_bytes = models.BinaryField()
    linked_attachment_ids = UuidListField(default=list)
    franking_commitment = models.BinaryField(null=True)
    server_franking_key_id = models.SmallIntegerField(null=True)
    server_franking_tag = models.BinaryField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["room", "room_seq", "server_created_at"], name="messaging_envelope_seq"),
            models.UniqueConstraint(
                fields=["room", "committed_epoch", "server_created_at"], name="messaging_envelope_epoch"
            ),
            models.CheckConstraint(
                condition=between_bytes("mls_wire_bytes", rules.MIN_WIRE, rules.MAX_WIRE),
                name="messaging_envelope_wire_size",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind=EnvelopeKind.APPLICATION.value,
                    committed_epoch__isnull=True,
                    franking_commitment__isnull=False,
                    server_franking_key_id__isnull=False,
                    server_franking_tag__isnull=False,
                )
                | Q(
                    kind=EnvelopeKind.COMMIT.value,
                    committed_epoch=F("epoch") + 1,
                    franking_commitment__isnull=True,
                    server_franking_key_id__isnull=True,
                    server_franking_tag__isnull=True,
                ),
                name="messaging_envelope_fits_its_kind",
            ),
            models.CheckConstraint(
                condition=empty_or("franking_commitment", has_bytes("franking_commitment", rules.DIGEST))
                & empty_or("server_franking_tag", has_bytes("server_franking_tag", rules.DIGEST)),
                name="messaging_envelope_franking_size",
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)


class ChatWelcome(models.Model):
    """What lets one device enter a room. Only that device's owner can fetch it, and it goes once they have."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.ForeignKey(ChatRoom, on_delete=models.PROTECT, related_name="+")
    device = models.ForeignKey(ChatDevice, on_delete=models.PROTECT, related_name="+")
    user = _person()
    welcome = models.BinaryField()
    epoch = models.BigIntegerField()
    # Together the key of the envelope, whose table is split by time.
    commit_envelope_id = models.UUIDField()
    commit_envelope_created_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["room", "device", "epoch"], name="messaging_welcome_once"),
            models.CheckConstraint(
                condition=between_bytes("welcome", rules.MIN_WIRE, rules.MAX_WELCOME), name="messaging_welcome_size"
            ),
        ]
        indexes = [
            models.Index(
                fields=["commit_envelope_id", "commit_envelope_created_at"], name="messaging_welcome_envelope_idx"
            )
        ]

    def __str__(self) -> str:
        return str(self.id)


class ChatAttachment(models.Model):
    """An encrypted file. The key is inside the message that sends it; which message that is, only envelopes say."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room = models.ForeignKey(ChatRoom, on_delete=models.PROTECT, related_name="attachments")
    uploaded_by = _person()
    status = models.CharField(
        max_length=16, choices=choices(AttachmentStatus), default=AttachmentStatus.AWAITING_UPLOAD.value
    )
    object_key = models.CharField(max_length=64, blank=True)
    ciphertext_size = models.PositiveIntegerField()
    ciphertext_sha256 = models.CharField(max_length=64)
    upload_token = models.UUIDField(null=True)
    upload_started_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    stored_at = models.DateTimeField(null=True)
    # Set by the first message that sends it. Until then it may be cleared away.
    sent_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("status", AttachmentStatus), name="messaging_attachment_known_status"
            ),
            models.CheckConstraint(
                condition=Q(ciphertext_size__gt=rules.CIPHER_TAG, ciphertext_size__lte=rules.MAX_STORED_ATTACHMENT),
                name="messaging_attachment_size",
            ),
            models.CheckConstraint(
                condition=Q(ciphertext_sha256__regex=r"^[0-9a-f]{64}$"), name="messaging_attachment_digest"
            ),
            models.CheckConstraint(
                condition=Q(object_key="") | Q(object_key__startswith="e2ee/"), name="messaging_attachment_area"
            ),
            models.CheckConstraint(
                condition=~Q(status=AttachmentStatus.STORED.value) | (Q(stored_at__isnull=False) & ~Q(object_key="")),
                name="messaging_attachment_stored_exists",
            ),
        ]
        indexes = [
            models.Index(fields=["created_at"], condition=Q(sent_at__isnull=True), name="messaging_attach_unsent_idx")
        ]

    def __str__(self) -> str:
        return str(self.id)

    def let_go(self, delete_after: datetime) -> None:
        DiscardedObject.add(self.object_key, delete_after, record_id=self.room_id)


class ChatAttachmentToken(models.Model):
    """Permission to fetch one encrypted file once, in one session, within a minute. Only its hash is stored."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token_hash = models.CharField(max_length=64, unique=True)
    attachment = models.ForeignKey(ChatAttachment, on_delete=models.CASCADE, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    session_key_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at"))
                & Q(expires_at__lte=F("created_at") + timedelta(seconds=rules.TOKEN_SECONDS)),
                name="messaging_token_short_lived",
            )
        ]
        indexes = [models.Index(fields=["expires_at"], name="messaging_token_expiry_idx")]

    def __str__(self) -> str:
        return str(self.id)


class EncryptedKeyVault(models.Model):
    """A person's own copy of their message history keys, locked with a code the server never sees."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, primary_key=True, related_name="+")
    kdf_profile = models.CharField(max_length=32, choices=choices(KdfProfile))
    salt = models.BinaryField()
    nonce = models.BinaryField()
    ciphertext = models.BinaryField()
    # Ties the ciphertext to one key, so no other code can open it as something else.
    key_commit_tag = models.BinaryField()
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=one_of("kdf_profile", KdfProfile), name="messaging_vault_known_kdf"),
            models.CheckConstraint(
                condition=has_bytes("salt", rules.DIGEST)
                & has_bytes("nonce", 12)
                & has_bytes("key_commit_tag", rules.DIGEST)
                & between_bytes("ciphertext", rules.CIPHER_TAG + 1, MAX_VAULT),
                name="messaging_vault_sizes",
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)


class SafeguardingChannelPolicy(models.Model):
    """How someone under eighteen may take part in chat. Changing it takes two people and an impact assessment."""

    class Status(models.TextChoices):
        PROPOSED = "proposed", "Proposed"
        ACTIVE = "active", "In force"
        REPLACED = "replaced", "Replaced"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    minor_channel_policy = models.CharField(max_length=32, choices=choices(MinorPolicy))
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PROPOSED)
    # Where the data protection impact assessment is kept.
    dpia_reference = models.CharField(max_length=120)
    proposed_by = _person()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    decided_by = _person(null=True)
    decided_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("minor_channel_policy", MinorPolicy), name="messaging_policy_known_choice"
            ),
            models.CheckConstraint(condition=filled("dpia_reference"), name="messaging_policy_names_assessment"),
            models.CheckConstraint(
                condition=Q(status="proposed", decided_by__isnull=True, decided_at__isnull=True)
                | (Q(decided_by__isnull=False, decided_at__isnull=False) & ~Q(status="proposed")),
                name="messaging_policy_decision_recorded",
            ),
            models.CheckConstraint(
                condition=Q(status="rejected") | Q(decided_by__isnull=True) | ~Q(decided_by=F("proposed_by")),
                name="messaging_policy_two_people",
            ),
            models.UniqueConstraint(
                fields=["status"], condition=Q(status="active"), name="messaging_policy_one_in_force"
            ),
            models.UniqueConstraint(
                fields=["status"], condition=Q(status="proposed"), name="messaging_policy_one_proposal"
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)


class ChatSafeguardingReport(models.Model):
    """A concern someone raised. What it reveals is sealed under a key of its own, which no erasure of the people it is
    about can destroy."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=16, choices=choices(ReportKind))
    room = models.ForeignKey(ChatRoom, on_delete=models.PROTECT, null=True, related_name="+")
    # Together the key of the envelope, whose table is split by time.
    reported_envelope_id = models.UUIDField(null=True)
    reported_envelope_created_at = models.DateTimeField(null=True)
    reporter = _person()
    reported_sender = _person(null=True)
    beneficiary = models.ForeignKey(Beneficiary, on_delete=models.PROTECT, null=True, related_name="+")
    # Whether the server could prove that the message said this.
    franking_verified = models.BooleanField(default=False)
    sealed_transcript = models.TextField(blank=True)
    sealed_notes = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=choices(ReportStatus), default=ReportStatus.OPEN.value)
    sealed_outcome = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    handled_by = _person(null=True)
    closed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=one_of("status", ReportStatus), name="messaging_report_known_status"),
            models.CheckConstraint(
                condition=Q(
                    kind=ReportKind.MESSAGE.value,
                    franking_verified=True,
                    room__isnull=False,
                    reported_envelope_id__isnull=False,
                    reported_envelope_created_at__isnull=False,
                    reported_sender__isnull=False,
                )
                & ~Q(sealed_transcript="")
                | Q(
                    kind=ReportKind.NARRATIVE_ONLY.value,
                    franking_verified=False,
                    reported_envelope_id__isnull=True,
                    reported_envelope_created_at__isnull=True,
                )
                & ~Q(sealed_notes=""),
                name="messaging_report_proof_fits_kind",
            ),
            models.CheckConstraint(
                condition=sealed("sealed_transcript", "sealed_notes", "sealed_outcome"),
                name="messaging_report_text_sealed",
            ),
            models.CheckConstraint(
                condition=(Q(status=ReportStatus.CLOSED.value) & Q(closed_at__isnull=False) & ~Q(sealed_outcome=""))
                | (~Q(status=ReportStatus.CLOSED.value) & Q(closed_at__isnull=True, sealed_outcome="")),
                name="messaging_report_outcome_recorded",
            ),
        ]
        indexes = [
            models.Index(fields=["-created_at", "-id"], name="messaging_report_newest_idx"),
            models.Index(
                fields=["reported_envelope_id", "reported_envelope_created_at"], name="messaging_report_envelope_idx"
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)


class ChatReportEvidence(LeasedJob):
    """One file of a reported message, opened with the key the reporter revealed, scanned, and stored apart."""

    OUTPUT_AREA: ClassVar[Area] = Area.SAFEGUARDING_EVIDENCE

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    report = models.ForeignKey(ChatSafeguardingReport, on_delete=models.PROTECT, related_name="evidence")
    attachment = models.ForeignKey(ChatAttachment, on_delete=models.PROTECT, related_name="+")
    verdict = models.CharField(max_length=24, choices=choices(ScanVerdict), default=ScanVerdict.PENDING.value)
    plaintext_sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField(null=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["report", "attachment"], name="messaging_evidence_once"),
            models.CheckConstraint(condition=one_of("verdict", ScanVerdict), name="messaging_evidence_known_verdict"),
            models.CheckConstraint(
                condition=Q(output_key="") | Q(output_key__startswith="safeguarding_evidence/"),
                name="messaging_evidence_area",
            ),
        ]
        indexes = [models.Index(fields=["status", "next_attempt_at"], name="messaging_evidence_queue_idx")]

    def __str__(self) -> str:
        return str(self.id)

    def postpone(self, now: datetime) -> None:
        """Waits for as long as it takes: nobody gives up on a safeguarding case because a service is down."""
        self.waiting_since = now
        super().postpone(now)

    def let_go(self, key: str, delete_after: datetime) -> None:
        DiscardedObject.add(key, delete_after, record_id=self.report_id)

    def on_given_up(self, now: datetime) -> None:
        """Custodians see that the file was not checked, and a referral goes on without it."""
        self.verdict = ScanVerdict.UNCHECKED.value
        self.finished_at = now


class SafeguardingReferralRequest(LeasedJob):
    """Two custodians agree to hand a report to an authority outside. The worker then builds the archive."""

    OUTPUT_AREA: ClassVar[Area] = Area.SAFEGUARDING_EVIDENCE
    PROPOSED = "proposed"
    REJECTED = "rejected"
    READY = "ready"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    report = models.ForeignKey(ChatSafeguardingReport, on_delete=models.PROTECT, related_name="referrals")
    recipient = models.CharField(max_length=200)
    # Both custodians agree that the archive need not wait for the scanner.
    takes_unscanned_files = models.BooleanField(default=False)
    proposed_by = _person()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    decided_by = _person(null=True)
    decided_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=filled("recipient"), name="messaging_referral_names_recipient"),
            models.CheckConstraint(
                condition=Q(status="proposed", decided_by__isnull=True)
                | (~Q(status="proposed") & Q(decided_by__isnull=False, decided_at__isnull=False)),
                name="messaging_referral_decision_recorded",
            ),
            models.CheckConstraint(
                condition=Q(status="rejected") | Q(decided_by__isnull=True) | ~Q(decided_by=F("proposed_by")),
                name="messaging_referral_two_people",
            ),
            models.UniqueConstraint(
                fields=["report"], condition=Q(status="proposed"), name="messaging_referral_one_proposal"
            ),
        ]
        indexes = [models.Index(fields=["status", "next_attempt_at"], name="messaging_referral_queue_idx")]

    def __str__(self) -> str:
        return str(self.id)

    def postpone(self, now: datetime) -> None:
        """Waits for as long as it takes: nobody gives up on a safeguarding case because a service is down."""
        self.waiting_since = now
        super().postpone(now)

    def let_go(self, key: str, delete_after: datetime) -> None:
        DiscardedObject.add(key, delete_after, record_id=self.report_id)


class SafeguardingReferralExport(models.Model):
    """A signed archive that left, or may leave, the organization. Never changed."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.OneToOneField(SafeguardingReferralRequest, on_delete=models.PROTECT, related_name="export")
    report = models.ForeignKey(ChatSafeguardingReport, on_delete=models.PROTECT, related_name="exports")
    proposed_by = _person()
    approved_by = _person()
    object_key = models.CharField(max_length=64)
    archive_size = models.PositiveBigIntegerField()
    archive_sha256 = models.CharField(max_length=64)
    signature = models.BinaryField()
    signing_key = models.CharField(max_length=200)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(approved_by=F("proposed_by")), name="messaging_export_two_people"),
            models.CheckConstraint(
                condition=Q(object_key__startswith="safeguarding_evidence/"), name="messaging_export_area"
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)


class SafeguardingReferralToken(models.Model):
    """The one delivery of an archive: a second token for the same archive cannot be used once one has been."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    token_hash = models.CharField(max_length=64, unique=True)
    export = models.ForeignKey(SafeguardingReferralExport, on_delete=models.PROTECT, related_name="tokens")
    actor = _person()
    session_key_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at"))
                & Q(expires_at__lte=F("created_at") + timedelta(seconds=rules.TOKEN_SECONDS)),
                name="messaging_referraltoken_short_lived",
            ),
            models.UniqueConstraint(
                fields=["export"], condition=Q(consumed_at__isnull=False), name="messaging_referraltoken_used_once"
            ),
        ]

    def __str__(self) -> str:
        return str(self.id)
