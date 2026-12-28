from __future__ import annotations

import base64
import binascii
import uuid
from datetime import datetime
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    WithJsonSchema,
)

from apps.identity.api.endpoints import CursorResponse, text
from apps.identity.api.schemas import CursorQuery, Strict
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.chat_rules import (
    AttachmentStatus,
    Capacity,
    EnvelopeKind,
    KdfProfile,
    KeyEvent,
    MinorPolicy,
    ReportKind,
    ReportStatus,
    RoomKind,
    ScanVerdict,
)
from apps.messaging.models.chat import MAX_LABEL, MAX_VAULT
from apps.platform.http.body import MAX_BODY_BYTES


def _decode(value: object) -> object:
    """Standard Base64, and nothing that only resembles it."""
    if not isinstance(value, str):
        return value
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("Send standard Base64.") from None


def _encode(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def sized(least: int, most: int | None = None) -> AfterValidator:
    """Counts the decoded bytes, which the published schema cannot say."""
    most = most or least

    def check(value: bytes) -> bytes:
        if not least <= len(value) <= most:
            raise ValueError(f"Send {least} bytes." if least == most else f"Send {least} to {most} bytes.")
        return value

    return AfterValidator(check)


Bytes = Annotated[
    bytes,
    BeforeValidator(_decode),
    PlainSerializer(_encode, return_type=str),
    WithJsonSchema({"type": "string", "format": "byte"}),
]
Digest = Annotated[Bytes, sized(rules.DIGEST)]
PublicKey = Annotated[Bytes, sized(rules.P256_POINT)]
Signature = Annotated[Bytes, sized(8, 128)]
Wire = Annotated[Bytes, sized(rules.MIN_WIRE, rules.MAX_WIRE)]
GroupInfo = Annotated[Bytes, sized(rules.MIN_WIRE, rules.MAX_GROUP_INFO)]
Welcome = Annotated[Bytes, sized(rules.MIN_WIRE, rules.MAX_WELCOME)]


def body_with(*sizes: int) -> int:
    """The most bytes of a JSON body that carries Base64 of these sizes beside its other fields."""
    return MAX_BODY_BYTES + sum(4 * -(-size // 3) for size in sizes)


MESSAGE_BODY = body_with(rules.MAX_WIRE)
COMMIT_BODY = body_with(rules.MAX_WIRE, rules.MAX_GROUP_INFO, rules.MAX_WELCOME)
VAULT_BODY = body_with(MAX_VAULT)
# What a message said is sent as text, in which some characters take six.
REPORT_BODY = MAX_BODY_BYTES + 6 * rules.MAX_TEXT
KEY_PACKAGES_BODY = 2 * MAX_BODY_BYTES
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Title = Annotated[str, text(150)]
Notes = Annotated[str, Field(max_length=8000)]


class PasskeyApproval(Strict):
    credential_id: Annotated[Bytes, sized(1, 1024)]
    signature: Signature
    authenticator_data: Annotated[Bytes, sized(37, 4096)]
    client_data: Annotated[Bytes, sized(1, 4096)]


class DeviceCreate(Strict):
    id: uuid.UUID
    public_key: PublicKey
    label: Annotated[str, text(MAX_LABEL)] = ""
    passkey: PasskeyApproval | None = Field(
        default=None,
        description="A passkey's signature over the device. Needed for privileged and safeguarding roles.",
    )


class DeviceResponse(Strict):
    id: uuid.UUID
    label: str
    public_key: PublicKey
    enrolled_at: datetime
    approved_by_passkey: bool
    confirmed_by_device_id: uuid.UUID | None
    one_time_keys_left: int
    last_resort_used_at: datetime | None = Field(
        description="When someone last had to use the device's reusable key. It should then refresh its keys."
    )
    revoked_at: datetime | None


class DeviceList(Strict):
    items: list[DeviceResponse]


class VouchRequest(Strict):
    by_device_id: uuid.UUID
    signature: Signature


class KeyPackagesCreate(Strict):
    packages: Annotated[tuple[Wire, ...], Field(max_length=50)] = ()
    last_resort: Wire | None = None


class KeyPackagesLeft(Strict):
    one_time_keys_left: int


class WelcomeResponse(Strict):
    id: uuid.UUID
    room_id: uuid.UUID
    epoch: int
    welcome: Bytes
    created_at: datetime


class WelcomeList(Strict):
    items: list[WelcomeResponse]


class KeyLogQuery(Strict):
    after_sequence: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=500)


class KeyLogEntry(Strict):
    sequence: int
    event: KeyEvent
    user_id: uuid.UUID
    device_id: uuid.UUID
    public_key_hex: str
    prev_entry_hash: Digest
    entry_hash: Digest
    created_at: datetime


class KeyLogPage(Strict):
    head_sequence: int
    head_hash: Digest
    items: list[KeyLogEntry]


class PeopleQuery(Strict):
    search: Annotated[str, text(100)] = ""
    beneficiary_id: uuid.UUID | None = None
    only_cleared: bool = False


class PersonResponse(Strict):
    user_id: uuid.UUID
    name: str
    capacity: Capacity


class PeopleList(Strict):
    items: list[PersonResponse]


class ChatParticipantCreate(Strict):
    user_id: uuid.UUID
    capacity: Capacity = Capacity.MEMBER


class RoomCreate(Strict):
    kind: RoomKind
    group_id: Annotated[Bytes, sized(rules.GROUP_ID)]
    group_info: GroupInfo
    device_id: uuid.UUID
    title: Title = ""
    people: Annotated[list[ChatParticipantCreate], Field(min_length=1, max_length=rules.MAX_PARTICIPANTS - 1)]
    own_capacity: Capacity = Capacity.MEMBER
    scope_id: uuid.UUID | None = None
    beneficiary_id: uuid.UUID | None = None
    collaboration_link_id: uuid.UUID | None = None


class RoomQuery(Strict):
    before: datetime | None = Field(default=None, description="Rooms last active before this moment.")
    limit: int = Field(default=50, ge=1, le=100)


class RoomRename(Strict):
    title: Title


class ChatParticipantResponse(Strict):
    user_id: uuid.UUID
    name: str
    capacity: Capacity
    is_manager: bool
    joined_at: datetime


class RoomSummary(Strict):
    id: uuid.UUID
    kind: RoomKind
    title: str
    beneficiary_id: uuid.UUID | None
    is_safeguarding: bool
    is_open_to_donors: bool = Field(description="A donor's own people are in the room or can be let in.")
    current_epoch: int
    last_seq: int
    last_read_seq: int
    is_manager: bool
    needs_removal: bool = Field(description="Someone must be taken out of the encryption before anyone writes.")
    is_paused: bool = Field(description="Two vetted adults must be watching over the room first.")
    last_activity_at: datetime
    people: list[ChatParticipantResponse]


class RoomList(Strict):
    items: list[RoomSummary]


class RoomDevice(Strict):
    id: uuid.UUID
    user_id: uuid.UUID
    public_key: PublicKey
    approved_by_passkey: bool
    confirmed_by_device_id: uuid.UUID | None
    is_revoked: bool


class RoomLeaf(Strict):
    leaf_index: int
    device_id: uuid.UUID


class RoomRemoval(Strict):
    user_id: uuid.UUID
    device_id: uuid.UUID | None


class RoomResponse(RoomSummary):
    group_id: Bytes
    devices: list[RoomDevice]
    leaves: list[RoomLeaf]
    removals: list[RoomRemoval]


class GroupInfoResponse(Strict):
    epoch: int
    group_info: Bytes


class ClaimRequest(Strict):
    user_id: uuid.UUID


class ClaimedKey(Strict):
    device_id: uuid.UUID
    public_key: PublicKey
    package: Bytes
    is_last_resort: bool


class ClaimedKeys(Strict):
    items: list[ClaimedKey]


class MessageSend(Strict):
    id: uuid.UUID
    device_id: uuid.UUID
    wire: Wire
    commitment: Digest
    attachment_ids: Annotated[tuple[uuid.UUID, ...], Field(max_length=rules.MAX_LINKED_ATTACHMENTS)] = ()


class CommitSend(Strict):
    id: uuid.UUID
    device_id: uuid.UUID
    wire: Wire
    group_info: GroupInfo
    welcome: Welcome | None = None


class EnvelopeQuery(Strict):
    after_seq: int = Field(default=0, ge=0)
    limit: int = Field(default=100, ge=1, le=200)


class EnvelopeResponse(Strict):
    id: uuid.UUID
    room_id: uuid.UUID
    seq: int
    kind: EnvelopeKind
    epoch: int
    sender_user_id: uuid.UUID
    sender_device_id: uuid.UUID
    wire: Bytes
    attachment_ids: list[uuid.UUID]
    commitment: Digest | None
    created_at: datetime


class EnvelopeList(Strict):
    items: list[EnvelopeResponse]
    has_more: bool


class ReadMarker(Strict):
    up_to_seq: int = Field(ge=0)


class ReadState(Strict):
    last_read_seq: int


class AttachmentCreate(Strict):
    size: int = Field(gt=rules.CIPHER_TAG, le=rules.MAX_STORED_ATTACHMENT, description="Bytes of the encrypted file.")
    sha256: Sha256Hex


class AttachmentResponse(Strict):
    id: uuid.UUID
    room_id: uuid.UUID
    status: AttachmentStatus
    size: int
    sha256: Sha256Hex


class TokenResponse(Strict):
    token: str
    expires_at: datetime


class TokenUse(Strict):
    token: Annotated[str, Field(min_length=20, max_length=100)]


class VaultStore(Strict):
    kdf_profile: KdfProfile
    salt: Digest
    nonce: Annotated[Bytes, sized(12)]
    ciphertext: Annotated[Bytes, sized(rules.CIPHER_TAG + 1, MAX_VAULT)]
    key_commit_tag: Digest
    expected_version: int = Field(ge=0, description="0 for the first backup.")


class VaultResponse(Strict):
    kdf_profile: KdfProfile
    salt: Digest
    nonce: Bytes
    ciphertext: Bytes
    key_commit_tag: Digest
    version: int
    updated_at: datetime


class Exact(BaseModel):
    """What a message said, character by character. Characters nobody can see must not keep it from being reported."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class RevealedFile(Exact):
    attachment_id: uuid.UUID
    plaintext_sha256: Sha256Hex
    ciphertext_sha256: Sha256Hex
    file_key_b64: Annotated[str, Field(pattern=r"^[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=$")]
    file_iv_b64: Annotated[str, Field(pattern=r"^[A-Za-z0-9+/]{16}$")]


class RevealedMessage(Exact):
    room_id: uuid.UUID
    epoch: int = Field(ge=0)
    sender_user_id: uuid.UUID
    sender_device_id: uuid.UUID
    text: Annotated[str, Field(max_length=rules.MAX_TEXT)]
    attachments: Annotated[list[RevealedFile], Field(max_length=rules.MAX_LINKED_ATTACHMENTS)]


class ReportProof(Exact):
    envelope_id: uuid.UUID
    franking_key: Digest
    message: RevealedMessage


class ReportCreate(Exact):
    id: uuid.UUID
    room_id: uuid.UUID | None = None
    proof: ReportProof | None = Field(default=None, description="Leave out for a concern without a message.")
    reported_user_id: uuid.UUID | None = Field(
        default=None,
        description="For a concern without a message: someone who is or was in the conversation, or a custodian. "
        "They can never read it.",
    )
    notes: Notes = ""


class CustodianResponse(Strict):
    user_id: uuid.UUID
    name: str


class CustodianList(Strict):
    items: list[CustodianResponse]


class ReportReceipt(Strict):
    id: uuid.UUID
    message_was_proven: bool
    has_custodian: bool = Field(description="Whether anyone the report cannot be about is able to handle it.")


class ReportQuery(CursorQuery):
    status: ReportStatus | None = None


class ReportSummary(Exact):
    id: uuid.UUID
    kind: ReportKind
    status: ReportStatus
    room_id: uuid.UUID | None
    reported_user_id: uuid.UUID | None
    beneficiary_id: uuid.UUID | None
    message_was_proven: bool
    created_at: datetime


class ReportPage(CursorResponse):
    items: list[ReportSummary]


class EvidenceResponse(Strict):
    id: uuid.UUID
    verdict: ScanVerdict
    size: int | None


class ReportResponse(ReportSummary):
    reporter_id: uuid.UUID
    reporter_name: str
    reported_name: str
    text: str
    notes: str
    outcome: str
    files: list[EvidenceResponse]


class ReportMove(Strict):
    status: ReportStatus
    outcome: Annotated[str, text(4000)] = ""


class ReferralCreate(Strict):
    recipient: Annotated[str, text(200, required=True)]
    takes_unscanned_files: bool = Field(
        default=False, description="Hand the case over at once, with files nobody scanned marked as such."
    )


class ReferralResponse(Strict):
    id: uuid.UUID
    report_id: uuid.UUID
    recipient: str
    takes_unscanned_files: bool
    status: str
    proposed_by_id: uuid.UUID
    decided_by_id: uuid.UUID | None
    created_at: datetime


class ReferralList(Strict):
    items: list[ReferralResponse]


class Decision(Strict):
    approve: bool


class PolicyCreate(Strict):
    choice: MinorPolicy
    assessment: Annotated[str, text(120, required=True)] = Field(
        description="Where the data protection impact assessment is kept."
    )


class PolicyResponse(Strict):
    id: uuid.UUID
    choice: MinorPolicy
    assessment: str
    status: str
    proposed_by_id: uuid.UUID
    decided_by_id: uuid.UUID | None
    created_at: datetime


class PolicyList(Strict):
    items: list[PolicyResponse]
