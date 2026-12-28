from __future__ import annotations

import uuid

from django.db.models import QuerySet

from apps.beneficiaries.personal_data import SEALED, named_by_id_alone
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.donors.personal_data import DONOR_PARTNER
from apps.identity.domain.roles import ScopeType
from apps.messaging.models import ChatDevice, ChatRoom, ChatRoomParticipant, EncryptedKeyVault, MessageThread
from apps.platform.services.personal_data import ERASED_TEXT, PersonalData, Subject, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

CHAT_ROOM = "chat_room"
_USER = "user"
_DIGEST = "A one-way digest"
_PUBLIC_KEY = "A public key and what proves it; it names nobody and others rely on it"
_CIPHERTEXT = "Only the people in the room can open it; it goes once its time to be kept is over"
_CODES = "Fixed codes and random names"
_CASE = "Sealed under the report's own key. A case outlives the erasure of the people it is about"
_CASE_FILE = "Part of a safeguarding case, which outlives the erasure of the people it is about"


def _load_room(room_id: uuid.UUID) -> Subject | None:
    with rls_transaction(SYSTEM_CONTEXT):
        return Subject(CHAT_ROOM, room_id) if ChatRoom.objects.filter(pk=room_id).exists() else None


def _rooms_with_donor(subject: Subject) -> QuerySet[ChatRoom]:
    return ChatRoom.objects.filter(scope_type=ScopeType.DONOR_PARTNER.value, scope_id=subject.subject_id)


def _rooms_of_account(user_id: uuid.UUID) -> frozenset[uuid.UUID]:
    """The rooms someone is or was in, so that a hold on one is never shown to them."""
    with rls_transaction(SYSTEM_CONTEXT):
        return frozenset(ChatRoomParticipant.objects.filter(user=user_id).values_list("room_id", flat=True))


named_by_id_alone(MessageThread, ChatRoom)
registry.subject_kind(CHAT_ROOM, _load_room, ids_of_account=_rooms_of_account)
registry.declare(
    PersonalData(
        "messaging.MessageThread",
        rows={SUBJECT_KIND: lambda subject: MessageThread.objects.filter(beneficiary_id=subject.subject_id)},
        erase={"subject": ERASED_TEXT},
    ),
    PersonalData("messaging.ThreadMessage", keep={"body": SEALED}),
    PersonalData(
        "messaging.ChatDevice",
        rows={_USER: lambda subject: ChatDevice.objects.filter(user_id=subject.subject_id)},
        erase={"label": ""},
        keep=dict.fromkeys(
            (
                "identity_public_key_p256",
                "passkey_credential_id",
                "passkey_binding_signature",
                "passkey_authenticator_data",
                "passkey_client_data",
                "cross_signature",
            ),
            _PUBLIC_KEY,
        ),
    ),
    PersonalData("messaging.DeviceKeyPackage", keep={"package": _PUBLIC_KEY, "package_sha256": _DIGEST}),
    PersonalData(
        "messaging.ChatKeyTransparencyEntry",
        keep={"public_key_hex": _PUBLIC_KEY, "prev_entry_hash": _DIGEST, "entry_hash": _DIGEST},
    ),
    PersonalData(
        "messaging.ChatRoom",
        rows={
            SUBJECT_KIND: lambda subject: ChatRoom.objects.filter(beneficiary_id=subject.subject_id),
            DONOR_PARTNER: _rooms_with_donor,
        },
        erase={"sealed_title": ""},
        keep={"mls_group_id": _CODES, "group_info": _PUBLIC_KEY},
    ),
    PersonalData(
        "messaging.ChatEnvelope",
        keep={"mls_wire_bytes": _CIPHERTEXT, "franking_commitment": _DIGEST, "server_franking_tag": _DIGEST},
    ),
    PersonalData("messaging.ChatWelcome", keep={"welcome": _CIPHERTEXT}),
    PersonalData("messaging.ChatAttachment", keep={"object_key": _CODES, "ciphertext_sha256": _DIGEST}),
    PersonalData("messaging.ChatAttachmentToken", keep={"token_hash": _DIGEST, "session_key_hash": _DIGEST}),
    PersonalData(
        "messaging.EncryptedKeyVault",
        rows={_USER: lambda subject: EncryptedKeyVault.objects.filter(user_id=subject.subject_id)},
        delete_rows=True,
    ),
    PersonalData(
        "messaging.SafeguardingChannelPolicy", keep={"dpia_reference": "Names an assessment document, not a person"}
    ),
    PersonalData(
        "messaging.ChatSafeguardingReport",
        keep={"sealed_transcript": _CASE, "sealed_notes": _CASE, "sealed_outcome": _CASE},
    ),
    PersonalData(
        "messaging.ChatReportEvidence",
        keep={"status": _CODES, "output_key": _CASE_FILE, "plaintext_sha256": _DIGEST},
    ),
    PersonalData(
        "messaging.SafeguardingReferralRequest",
        keep={"status": _CODES, "output_key": _CASE_FILE, "recipient": "The authority a case was handed to"},
    ),
    PersonalData(
        "messaging.SafeguardingReferralExport",
        keep={
            "object_key": _CASE_FILE,
            "archive_sha256": _DIGEST,
            "signature": "Proves the archive is unchanged",
            "signing_key": _CODES,
        },
    ),
    PersonalData("messaging.SafeguardingReferralToken", keep={"token_hash": _DIGEST, "session_key_hash": _DIGEST}),
)
