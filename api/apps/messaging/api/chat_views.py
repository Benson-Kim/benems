"""Encrypted chat.

Every write that a device may have to repeat names its own id, so a repeated one answers like the first and needs no
key of its own. Rooms, messages and reports count towards reading limits in their services.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from django.http import HttpRequest, HttpResponse, HttpResponseBase, JsonResponse
from django.utils import timezone

from apps.documents.domain.errors import UnsupportedFileError
from apps.documents.services.uploads import declared_size
from apps.filestore.responses import attachment
from apps.filestore.storage import OPAQUE, object_storage
from apps.identity.api.decorators import (
    current_user,
    rate_limited,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.endpoints import RateLimit, View, reads
from apps.identity.api.routing import DISCLOSES, EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.api.views.common import requester_key
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import SensitivityTier
from apps.identity.services.passkeys import PasskeyStatement
from apps.identity.services.sessions import session_key_hash
from apps.messaging.api import chat_schemas as s
from apps.messaging.domain.chat_rules import (
    AttachmentStatus,
    Capacity,
    EnvelopeKind,
    KdfProfile,
    KeyEvent,
    MinorPolicy,
    ReportKind,
    ReportStatus,
    ScanVerdict,
)
from apps.messaging.domain.franking import RevealedAttachment, RevealedPayload
from apps.messaging.models import (
    ChatAttachment,
    ChatDevice,
    ChatEnvelope,
    ChatSafeguardingReport,
    EncryptedKeyVault,
    SafeguardingChannelPolicy,
    SafeguardingReferralExport,
    SafeguardingReferralRequest,
)
from apps.messaging.services.chat import (
    attachments,
    channel_policy,
    devices,
    evidence,
    key_log,
    messages,
    people,
    referrals,
    reports,
    rooms,
    vault,
)
from apps.messaging.services.chat.access import reading
from apps.platform.domain.errors import AuthRequiredError
from apps.platform.http.etag import sends_etag, with_etag

TAG = "Encrypted chat"
SAFEGUARDING_TAG = "Chat safeguarding"
HOUR = 3600


def acts(
    spec: EndpointSpec, limit: RateLimit, *, action: Action = Action.CHAT_USE, step_up: bool = False
) -> Callable[[View], View]:
    """A write that is safe to repeat as it is."""

    def decorate(view: View) -> View:
        checked: View = rate_limited(limit.scope, limit.attempts, limit.window_seconds, requester_key)(view)
        if spec.response is not None and "version" in spec.response.model_fields:
            checked = sends_etag(checked)
        if step_up:
            checked = require_step_up_mfa()(checked)
        checked = require_authenticated(require_policy(action)(checked))
        setattr(checked, DISCLOSES, False)
        return endpoint(spec)(checked)

    return decorate


def shows(spec: EndpointSpec, *, action: Action = Action.CHAT_USE) -> Callable[[View], View]:
    return reads(action, spec, sensitive=False)


def _session_hash(request: HttpRequest) -> str:
    if not request.session.session_key:
        raise AuthRequiredError
    return session_key_hash(request.session.session_key)


# Devices


def _device(device: ChatDevice, left: int = 0) -> s.DeviceResponse:
    return s.DeviceResponse(
        id=device.pk,
        label=device.label,
        public_key=bytes(device.identity_public_key_p256),
        enrolled_at=device.enrolled_at,
        approved_by_passkey=device.passkey_credential_id is not None,
        confirmed_by_device_id=device.cross_signed_by_id,
        one_time_keys_left=left,
        last_resort_used_at=device.last_resort_used_at,
        revoked_at=device.revoked_at,
    )


@shows(EndpointSpec("listChatDevices", "Your chat devices", TAG, s.DeviceList))
def list_devices(request: HttpRequest) -> JsonResponse:
    found = devices.list_own_devices(current_user(request), now=timezone.now())
    return respond(s.DeviceList(items=[_device(device, left) for device, left in found]))


@acts(
    EndpointSpec(
        "createChatDevice",
        "Register this browser's chat key",
        TAG,
        s.DeviceResponse,
        status=201,
        request=s.DeviceCreate,
        errors=(400, 403, 409, 429),
    ),
    RateLimit("chat-device", 20, HOUR),
    step_up=True,
)
def create_device(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.DeviceCreate)
    proof = None
    if body.passkey is not None:
        proof = PasskeyStatement(
            body.passkey.credential_id,
            body.passkey.signature,
            body.passkey.authenticator_data,
            body.passkey.client_data,
        )
    device = devices.enroll_device(
        current_user(request),
        devices.NewDevice(body.id, body.public_key, body.label, proof),
        now=timezone.now(),
    )
    return respond(_device(device), 201)


@acts(
    EndpointSpec(
        "confirmChatDevice",
        "Confirm one of your devices from another",
        TAG,
        s.DeviceResponse,
        request=s.VouchRequest,
        errors=(400, 403, 404, 409),
    ),
    RateLimit("chat-device", 20, HOUR),
)
def confirm_device(request: HttpRequest, device_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.VouchRequest)
    device = devices.vouch_for_device(
        current_user(request), device_id, body.by_device_id, body.signature, now=timezone.now()
    )
    return respond(_device(device))


@acts(
    EndpointSpec(
        "revokeChatDevice",
        "Stop using one of your devices for chat",
        TAG,
        s.DeviceResponse,
        request=EmptyRequest,
        errors=(403, 404, 409),
    ),
    RateLimit("chat-device", 20, HOUR),
)
def revoke_device(request: HttpRequest, device_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    return respond(_device(devices.revoke_device(current_user(request), device_id, now=timezone.now())))


@acts(
    EndpointSpec(
        "addChatKeyPackages",
        "Store one-time keys that let others add this device",
        TAG,
        s.KeyPackagesLeft,
        status=201,
        request=s.KeyPackagesCreate,
        errors=(400, 403, 404, 409, 429),
        body_limit=s.KEY_PACKAGES_BODY,
    ),
    RateLimit("chat-key-packages", 60, HOUR),
)
def add_key_packages(request: HttpRequest, device_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.KeyPackagesCreate)
    left = devices.add_key_packages(
        current_user(request), device_id, body.packages, body.last_resort, now=timezone.now()
    )
    return respond(s.KeyPackagesLeft(one_time_keys_left=left), 201)


@shows(EndpointSpec("listChatWelcomes", "Rooms this device was added to", TAG, s.WelcomeList, errors=(403, 404)))
def list_welcomes(request: HttpRequest, device_id: uuid.UUID) -> JsonResponse:
    found = messages.list_welcomes(current_user(request), device_id, now=timezone.now())
    return respond(
        s.WelcomeList(
            items=[
                s.WelcomeResponse(
                    id=item.pk,
                    room_id=item.room_id,
                    epoch=item.epoch,
                    welcome=bytes(item.welcome),
                    created_at=item.created_at,
                )
                for item in found
            ]
        )
    )


@acts(
    EndpointSpec("deleteChatWelcome", "Discard a welcome that was used", TAG, None, status=204, errors=(403, 404)),
    RateLimit("chat-welcome", 600, HOUR),
)
def delete_welcome(request: HttpRequest, device_id: uuid.UUID, welcome_id: uuid.UUID) -> HttpResponseBase:
    messages.drop_welcome(current_user(request), device_id, welcome_id, now=timezone.now())
    return _nothing()


def _nothing() -> HttpResponseBase:
    return HttpResponse(status=204)


@shows(EndpointSpec("listChatKeyLog", "The public log of device keys", TAG, s.KeyLogPage, query=s.KeyLogQuery))
def list_key_log(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.KeyLogQuery)
    with reading(current_user(request), timezone.now()) as caller:
        caller.decision()
        items = key_log.entries_after(query.after_sequence, query.limit)
        head = key_log.log_head()
    return respond(
        s.KeyLogPage(
            head_sequence=head.sequence,
            head_hash=head.entry_hash,
            items=[
                s.KeyLogEntry(
                    sequence=item.sequence,
                    event=KeyEvent(item.event),
                    user_id=item.user_id,
                    device_id=item.device_id,
                    public_key_hex=item.public_key_hex,
                    prev_entry_hash=bytes(item.prev_entry_hash),
                    entry_hash=bytes(item.entry_hash),
                    created_at=item.created_at,
                )
                for item in items
            ],
        )
    )


# Rooms


def _people(view: rooms.RoomView) -> list[s.ChatParticipantResponse]:
    return [
        s.ChatParticipantResponse(
            user_id=member.user_id,
            name=view.names.get(member.user_id, ""),
            capacity=Capacity(member.capacity),
            is_manager=member.is_manager,
            joined_at=member.joined_at,
        )
        for member in view.members
    ]


def _summary(view: rooms.RoomView) -> s.RoomSummary:
    room = view.room
    return s.RoomSummary(
        id=room.pk,
        kind=room.kind,
        title=view.title,
        beneficiary_id=room.beneficiary_id,
        is_safeguarding=room.sensitivity_tier == SensitivityTier.SAFEGUARDING,
        is_open_to_donors=room.is_open_to_donors,
        current_epoch=room.current_epoch,
        last_seq=room.last_room_seq,
        last_read_seq=view.membership.last_read_seq,
        is_manager=view.membership.is_manager,
        needs_removal=room.heal_required,
        is_paused=room.is_frozen_pending_supervisor,
        last_activity_at=room.last_activity_at,
        people=_people(view),
    )


def _room(view: rooms.RoomView) -> s.RoomResponse:
    return s.RoomResponse(
        **dict(_summary(view)),
        group_id=bytes(view.room.mls_group_id),
        devices=[
            s.RoomDevice(
                id=device.pk,
                user_id=device.user_id,
                public_key=bytes(device.identity_public_key_p256),
                approved_by_passkey=device.passkey_credential_id is not None,
                confirmed_by_device_id=device.cross_signed_by_id,
                is_revoked=not device.is_active,
            )
            for device in view.devices
        ],
        leaves=[s.RoomLeaf(leaf_index=leaf.leaf_index, device_id=leaf.device_id) for leaf in view.leaves],
        removals=[s.RoomRemoval(user_id=item.user_id, device_id=item.device_id) for item in view.removals],
    )


@shows(
    EndpointSpec("listChatPeople", "People you can start a conversation with", TAG, s.PeopleList, query=s.PeopleQuery),
    action=Action.CHAT_ROOM_OPEN,
)
def list_people(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.PeopleQuery)
    found = people.find_people(
        current_user(request),
        query.search,
        beneficiary_id=query.beneficiary_id,
        only_cleared=query.only_cleared,
        now=timezone.now(),
    )
    return respond(
        s.PeopleList(
            items=[s.PersonResponse(user_id=item.user_id, name=item.name, capacity=item.capacity) for item in found]
        )
    )


@shows(EndpointSpec("listChatRooms", "Your conversations", TAG, s.RoomList, query=s.RoomQuery, errors=(403, 429)))
def list_rooms(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.RoomQuery)
    found = rooms.list_rooms(current_user(request), now=timezone.now(), before=query.before, limit=query.limit)
    return respond(s.RoomList(items=[_summary(view) for view in found]))


@acts(
    EndpointSpec(
        "createChatRoom",
        "Start a conversation; sending the same group id again returns the same room",
        TAG,
        s.RoomResponse,
        status=201,
        request=s.RoomCreate,
        errors=(400, 403, 404, 409, 429),
    ),
    RateLimit("chat-room", 60, HOUR),
    action=Action.CHAT_ROOM_OPEN,
)
def create_room(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.RoomCreate)
    new = rooms.NewRoom(
        kind=body.kind,
        group_id=body.group_id,
        group_info=body.group_info,
        device_id=body.device_id,
        title=body.title,
        people=tuple(rooms.Invitee(item.user_id, item.capacity) for item in body.people),
        own_capacity=body.own_capacity,
        scope_id=body.scope_id,
        beneficiary_id=body.beneficiary_id,
        collaboration_link_id=body.collaboration_link_id,
    )
    return respond(_room(rooms.open_room(current_user(request), new, now=timezone.now())), 201)


@shows(EndpointSpec("getChatRoom", "One conversation and its devices", TAG, s.RoomResponse, errors=(403, 404, 429)))
def read_room(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    return respond(_room(rooms.get_room(current_user(request), room_id, now=timezone.now())))


@acts(
    EndpointSpec(
        "renameChatRoom",
        "Change a conversation's title",
        TAG,
        s.RoomResponse,
        request=s.RoomRename,
        errors=(400, 403, 404),
    ),
    RateLimit("chat-room-change", 240, HOUR),
)
def rename_room(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.RoomRename)
    return respond(_room(rooms.rename_room(current_user(request), room_id, body.title, now=timezone.now())))


@shows(
    EndpointSpec(
        "getChatGroupInfo", "What a device needs to rejoin the encryption", TAG, s.GroupInfoResponse, errors=(403, 404)
    )
)
def read_group_info(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    room = rooms.get_room(current_user(request), room_id, now=timezone.now()).room
    return respond(s.GroupInfoResponse(epoch=room.group_info_epoch or 0, group_info=bytes(room.group_info or b"")))


@acts(
    EndpointSpec(
        "addChatParticipant",
        "Let someone into a conversation",
        TAG,
        s.RoomResponse,
        status=201,
        request=s.ChatParticipantCreate,
        errors=(400, 403, 404, 409),
    ),
    RateLimit("chat-room-change", 240, HOUR),
)
def add_participant(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ChatParticipantCreate)
    invitee = rooms.Invitee(body.user_id, body.capacity)
    return respond(_room(rooms.add_participant(current_user(request), room_id, invitee, now=timezone.now())), 201)


@acts(
    EndpointSpec(
        "removeChatParticipant",
        "Leave a conversation, or take someone out of it",
        TAG,
        None,
        status=204,
        errors=(403, 404),
    ),
    RateLimit("chat-room-change", 240, HOUR),
)
def remove_participant(request: HttpRequest, room_id: uuid.UUID, user_id: uuid.UUID) -> HttpResponseBase:
    rooms.remove_participant(current_user(request), room_id, user_id, now=timezone.now())
    return _nothing()


@acts(
    EndpointSpec(
        "claimChatKeyPackages",
        "Take one key for each device of a participant that still has to be added",
        TAG,
        s.ClaimedKeys,
        request=s.ClaimRequest,
        errors=(403, 404, 429),
    ),
    RateLimit("chat-key-claim", 300, HOUR),
)
def claim_keys(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ClaimRequest)
    found = devices.claim_key_packages(current_user(request), room_id, body.user_id, now=timezone.now())
    return respond(
        s.ClaimedKeys(
            items=[
                s.ClaimedKey(
                    device_id=item.device.pk,
                    public_key=bytes(item.device.identity_public_key_p256),
                    package=item.package,
                    is_last_resort=item.is_last_resort,
                )
                for item in found
            ]
        )
    )


# Messages


def shown_envelope(item: ChatEnvelope) -> s.EnvelopeResponse:
    return s.EnvelopeResponse(
        id=item.id,
        room_id=item.room_id,
        seq=item.room_seq,
        kind=EnvelopeKind(item.kind),
        epoch=item.epoch,
        sender_user_id=item.sender_user_id,
        sender_device_id=item.sender_device_id,
        wire=bytes(item.mls_wire_bytes),
        attachment_ids=list(item.linked_attachment_ids),
        commitment=bytes(item.franking_commitment) if item.franking_commitment is not None else None,
        created_at=item.server_created_at,
    )


@shows(
    EndpointSpec(
        "listChatEnvelopes",
        "Messages and key changes after a number",
        TAG,
        s.EnvelopeList,
        query=s.EnvelopeQuery,
        errors=(403, 404),
    )
)
def list_envelopes(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.EnvelopeQuery)
    found = messages.list_envelopes(
        current_user(request), room_id, after_seq=query.after_seq, limit=query.limit, now=timezone.now()
    )
    return respond(s.EnvelopeList(items=[shown_envelope(item) for item in found.items], has_more=found.has_more))


@acts(
    EndpointSpec(
        "sendChatMessage",
        "Send an encrypted message; the same id again returns the first one",
        TAG,
        s.EnvelopeResponse,
        status=201,
        request=s.MessageSend,
        errors=(400, 403, 404, 409, 429),
        body_limit=s.MESSAGE_BODY,
    ),
    RateLimit("chat-message", 120, 60),
)
def send_message(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MessageSend)
    new = messages.NewMessage(body.id, body.device_id, body.wire, body.commitment, body.attachment_ids)
    return respond(shown_envelope(messages.send_message(current_user(request), room_id, new, now=timezone.now())), 201)


@acts(
    EndpointSpec(
        "sendChatCommit",
        "Change a room's keys; the same id again returns the first change",
        TAG,
        s.EnvelopeResponse,
        status=201,
        request=s.CommitSend,
        errors=(400, 403, 404, 409, 429),
        body_limit=s.COMMIT_BODY,
    ),
    RateLimit("chat-commit", 60, 60),
)
def send_commit(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.CommitSend)
    new = messages.NewCommit(body.id, body.device_id, body.wire, body.group_info, body.welcome)
    return respond(shown_envelope(messages.post_commit(current_user(request), room_id, new, now=timezone.now())), 201)


@acts(
    EndpointSpec(
        "markChatRead", "Remember how far you have read", TAG, s.ReadState, request=s.ReadMarker, errors=(403, 404)
    ),
    RateLimit("chat-read", 240, 60),
)
def mark_read(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ReadMarker)
    seen = rooms.mark_read(current_user(request), room_id, body.up_to_seq, now=timezone.now())
    return respond(s.ReadState(last_read_seq=seen))


# Files


def _attachment(item: ChatAttachment) -> s.AttachmentResponse:
    return s.AttachmentResponse(
        id=item.pk,
        room_id=item.room_id,
        status=AttachmentStatus(item.status),
        size=item.ciphertext_size,
        sha256=item.ciphertext_sha256,
    )


@acts(
    EndpointSpec(
        "createChatAttachment",
        "Announce an encrypted file before sending it",
        TAG,
        s.AttachmentResponse,
        status=201,
        request=s.AttachmentCreate,
        errors=(400, 403, 404, 429),
    ),
    RateLimit("chat-attachment", 240, HOUR),
)
def create_attachment(request: HttpRequest, room_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.AttachmentCreate)
    found = attachments.register_attachment(current_user(request), room_id, body.size, body.sha256, now=timezone.now())
    return respond(_attachment(found), 201)


@acts(
    EndpointSpec(
        "uploadChatAttachment",
        "Send the encrypted bytes of a file",
        TAG,
        s.AttachmentResponse,
        request_media=OPAQUE,
        errors=(400, 403, 404, 409, 411, 413, 415, 503),
    ),
    RateLimit("chat-attachment-bytes", 480, HOUR),
)
def upload_attachment(request: HttpRequest, attachment_id: uuid.UUID) -> JsonResponse:
    size = declared_size(request.META.get("CONTENT_LENGTH") or "")
    if request.content_type != OPAQUE:
        raise UnsupportedFileError(f"Send the file as {OPAQUE}.")
    return respond(_attachment(attachments.receive_bytes(current_user(request), attachment_id, request, size)))


@acts(
    EndpointSpec(
        "createChatAttachmentToken",
        "Get a token that fetches the file once, in this session, within a minute",
        TAG,
        s.TokenResponse,
        status=201,
        request=EmptyRequest,
        errors=(403, 404, 409, 429),
    ),
    RateLimit("chat-attachment-token", 600, HOUR),
)
def create_attachment_token(request: HttpRequest, attachment_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    issued = attachments.issue_token(current_user(request), _session_hash(request), attachment_id, now=timezone.now())
    return respond(s.TokenResponse(token=issued.token, expires_at=issued.expires_at), 201)


@acts(
    EndpointSpec(
        "downloadChatAttachment",
        "Fetch an encrypted file with its token",
        TAG,
        None,
        request=s.TokenUse,
        response_media=(OPAQUE,),
        errors=(403, 428, 429),
    ),
    RateLimit("chat-attachment-fetch", 600, HOUR),
)
def download_attachment(request: HttpRequest, attachment_id: uuid.UUID) -> HttpResponseBase:
    body = parse_body(request, s.TokenUse)
    found = attachments.redeem_token(
        current_user(request), _session_hash(request), attachment_id, body.token, now=timezone.now()
    )
    return _file(found.object_key, f"{found.pk}.bin", found.ciphertext_size)


def _file(key: str, name: str, size: int, content_type: str = OPAQUE) -> HttpResponseBase:
    return attachment(object_storage(), key, file_name=name, content_type=content_type, size=size)


# Key backup


def _vault(item: EncryptedKeyVault) -> s.VaultResponse:
    return s.VaultResponse(
        kdf_profile=KdfProfile(item.kdf_profile),
        salt=bytes(item.salt),
        nonce=bytes(item.nonce),
        ciphertext=bytes(item.ciphertext),
        key_commit_tag=bytes(item.key_commit_tag),
        version=item.version,
        updated_at=item.updated_at,
    )


def _sealed(item: EncryptedKeyVault) -> JsonResponse:
    return with_etag(respond(_vault(item)), item.version)


@acts(
    EndpointSpec("getChatKeyBackup", "Your encrypted key backup", TAG, s.VaultResponse, errors=(403, 404)),
    RateLimit("chat-vault", 30, HOUR),
    step_up=True,
)
def read_vault(request: HttpRequest) -> JsonResponse:
    return _sealed(vault.read_vault(current_user(request), now=timezone.now()))


@acts(
    EndpointSpec(
        "storeChatKeyBackup",
        "Store your encrypted key backup",
        TAG,
        s.VaultResponse,
        request=s.VaultStore,
        errors=(400, 403, 409),
        body_limit=s.VAULT_BODY,
    ),
    RateLimit("chat-vault", 30, HOUR),
    step_up=True,
)
def store_vault(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.VaultStore)
    sealed = vault.SealedKeys(body.kdf_profile, body.salt, body.nonce, body.ciphertext, body.key_commit_tag)
    return _sealed(vault.store_vault(current_user(request), sealed, body.expected_version, now=timezone.now()))


@acts(
    EndpointSpec("deleteChatKeyBackup", "Delete your key backup", TAG, None, status=204, errors=(403, 404)),
    RateLimit("chat-vault", 30, HOUR),
    step_up=True,
)
def delete_vault(request: HttpRequest) -> HttpResponseBase:
    vault.delete_vault(current_user(request), now=timezone.now())
    return _nothing()


# Safeguarding


def _report_fields(report: ChatSafeguardingReport) -> s.ReportSummary:
    return s.ReportSummary(
        id=report.pk,
        kind=ReportKind(report.kind),
        status=ReportStatus(report.status),
        room_id=report.room_id,
        reported_user_id=report.reported_sender_id,
        beneficiary_id=report.beneficiary_id,
        message_was_proven=report.franking_verified,
        created_at=report.created_at,
    )


def _report(view: reports.ReportView) -> s.ReportResponse:
    return s.ReportResponse(
        **dict(_report_fields(view.report)),
        reporter_id=view.report.reporter_id,
        reporter_name=view.reporter_name,
        reported_name=view.reported_name,
        text=view.text,
        notes=view.notes,
        outcome=view.outcome,
        files=[
            s.EvidenceResponse(id=item.pk, verdict=ScanVerdict(item.verdict), size=item.size) for item in view.evidence
        ],
    )


def _revealed(proof: s.ReportProof) -> reports.RevealedMessage:
    message = proof.message
    return reports.RevealedMessage(
        envelope_id=proof.envelope_id,
        franking_key=proof.franking_key,
        payload=RevealedPayload(
            room_id=message.room_id,
            epoch=message.epoch,
            sender_user_id=message.sender_user_id,
            sender_device_id=message.sender_device_id,
            text=message.text,
            attachments=tuple(RevealedAttachment(**item.model_dump()) for item in message.attachments),
        ),
    )


@shows(
    EndpointSpec(
        "listChatCustodians", "People who handle reports, so a concern can name one", SAFEGUARDING_TAG, s.CustodianList
    )
)
def list_custodians(request: HttpRequest) -> JsonResponse:
    found = reports.custodians_to_name(current_user(request), now=timezone.now())
    return respond(s.CustodianList(items=[s.CustodianResponse(user_id=pk, name=name) for pk, name in found]))


@acts(
    EndpointSpec(
        "createChatReport",
        "Report a message or a concern to safeguarding",
        SAFEGUARDING_TAG,
        s.ReportReceipt,
        status=201,
        request=s.ReportCreate,
        errors=(400, 403, 404, 409, 429),
        body_limit=s.REPORT_BODY,
    ),
    RateLimit("chat-report", 30, HOUR),
)
def create_report(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ReportCreate)
    now = timezone.now()
    report = reports.submit_report(
        current_user(request),
        reports.NewReport(
            report_id=body.id,
            notes=body.notes,
            room_id=body.room_id,
            revealed=_revealed(body.proof) if body.proof else None,
            reported_user_id=body.reported_user_id,
        ),
        now=now,
    )
    receipt = s.ReportReceipt(
        id=report.pk, message_was_proven=report.franking_verified, has_custodian=reports.has_custodian(report, now)
    )
    return respond(receipt, 201)


@shows(
    EndpointSpec(
        "listChatReports",
        "Reported conversations",
        SAFEGUARDING_TAG,
        s.ReportPage,
        query=s.ReportQuery,
        errors=(403, 429),
    ),
    action=Action.CHAT_SAFEGUARD,
)
def list_reports(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.ReportQuery)
    page = reports.list_reports(
        current_user(request), status=query.status, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(s.ReportPage(items=[_report_fields(item) for item in page.items], next_cursor=page.next_cursor))


@acts(
    EndpointSpec("getChatReport", "One report and its message", SAFEGUARDING_TAG, s.ReportResponse, errors=(403, 404)),
    RateLimit("chat-report-read", 240, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def read_report(request: HttpRequest, report_id: uuid.UUID) -> JsonResponse:
    return respond(_report(reports.read_report(current_user(request), report_id, now=timezone.now())))


@acts(
    EndpointSpec(
        "moveChatReport",
        "Take a report into review, or close it with an outcome",
        SAFEGUARDING_TAG,
        s.ReportResponse,
        request=s.ReportMove,
        errors=(400, 403, 404, 409),
    ),
    RateLimit("chat-report-change", 120, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def move_report(request: HttpRequest, report_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ReportMove)
    return respond(
        _report(reports.move_report(current_user(request), report_id, body.status, body.outcome, now=timezone.now()))
    )


@acts(
    EndpointSpec(
        "downloadChatEvidence",
        "Open a checked file of a report",
        SAFEGUARDING_TAG,
        None,
        request=EmptyRequest,
        response_media=(OPAQUE,),
        errors=(403, 404, 409),
    ),
    RateLimit("chat-report-read", 240, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def download_evidence(request: HttpRequest, report_id: uuid.UUID, evidence_id: uuid.UUID) -> HttpResponseBase:
    parse_body(request, EmptyRequest)
    found = evidence.open_evidence(current_user(request), report_id, evidence_id, now=timezone.now())
    return _file(found.output_key, f"{found.pk}.bin", found.size or 0)


def _referral(item: SafeguardingReferralRequest) -> s.ReferralResponse:
    return s.ReferralResponse(
        id=item.pk,
        report_id=item.report_id,
        recipient=item.recipient,
        takes_unscanned_files=item.takes_unscanned_files,
        status=item.status,
        proposed_by_id=item.proposed_by_id,
        decided_by_id=item.decided_by_id,
        created_at=item.created_at,
    )


@shows(
    EndpointSpec("listChatReferrals", "Referrals of a report", SAFEGUARDING_TAG, s.ReferralList, errors=(403, 404)),
    action=Action.CHAT_SAFEGUARD,
)
def list_referrals(request: HttpRequest, report_id: uuid.UUID) -> JsonResponse:
    found = referrals.list_referrals(current_user(request), report_id, now=timezone.now())
    return respond(s.ReferralList(items=[_referral(item) for item in found]))


@acts(
    EndpointSpec(
        "createChatReferral",
        "Propose handing a report to an authority",
        SAFEGUARDING_TAG,
        s.ReferralResponse,
        status=201,
        request=s.ReferralCreate,
        errors=(400, 403, 404, 409),
    ),
    RateLimit("chat-referral", 30, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def create_referral(request: HttpRequest, report_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ReferralCreate)
    found = referrals.propose_referral(
        current_user(request),
        report_id,
        body.recipient,
        takes_unscanned_files=body.takes_unscanned_files,
        now=timezone.now(),
    )
    return respond(_referral(found), 201)


@acts(
    EndpointSpec(
        "decideChatReferral",
        "Approve or reject a referral someone else proposed",
        SAFEGUARDING_TAG,
        s.ReferralResponse,
        request=s.Decision,
        errors=(403, 404, 409),
    ),
    RateLimit("chat-referral", 30, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def decide_referral(request: HttpRequest, referral_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.Decision)
    found = referrals.decide_referral(current_user(request), referral_id, approve=body.approve, now=timezone.now())
    return respond(_referral(found))


@acts(
    EndpointSpec(
        "createChatReferralToken",
        "Get a token that collects the archive once, within a minute",
        SAFEGUARDING_TAG,
        s.TokenResponse,
        status=201,
        request=EmptyRequest,
        errors=(403, 404, 409, 410),
    ),
    RateLimit("chat-referral", 30, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def create_referral_token(request: HttpRequest, referral_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    issued = referrals.issue_archive_token(
        current_user(request), _session_hash(request), referral_id, now=timezone.now()
    )
    return respond(s.TokenResponse(token=issued.token, expires_at=issued.expires_at), 201)


@acts(
    EndpointSpec(
        "downloadChatReferral",
        "Collect the signed archive, once",
        SAFEGUARDING_TAG,
        None,
        request=s.TokenUse,
        response_media=(referrals.ARCHIVE_TYPE,),
        errors=(403, 404, 409, 410, 428),
    ),
    RateLimit("chat-referral", 30, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def download_referral(request: HttpRequest, referral_id: uuid.UUID) -> HttpResponseBase:
    body = parse_body(request, s.TokenUse)

    def deliver(found: SafeguardingReferralExport) -> HttpResponseBase:
        return _file(found.object_key, f"referral-{referral_id}.zip", found.archive_size, referrals.ARCHIVE_TYPE)

    return referrals.collect_archive(
        current_user(request), _session_hash(request), referral_id, body.token, deliver, now=timezone.now()
    )


def _policy(item: SafeguardingChannelPolicy) -> s.PolicyResponse:
    return s.PolicyResponse(
        id=item.pk,
        choice=MinorPolicy(item.minor_channel_policy),
        assessment=item.dpia_reference,
        status=item.status,
        proposed_by_id=item.proposed_by_id,
        decided_by_id=item.decided_by_id,
        created_at=item.created_at,
    )


@shows(
    EndpointSpec("listChatChannelPolicies", "How people under eighteen may take part", SAFEGUARDING_TAG, s.PolicyList),
    action=Action.CHAT_SAFEGUARD,
)
def list_policies(request: HttpRequest) -> JsonResponse:
    found = channel_policy.list_policies(current_user(request), now=timezone.now())
    return respond(s.PolicyList(items=[_policy(item) for item in found]))


@acts(
    EndpointSpec(
        "proposeChatChannelPolicy",
        "Propose how people under eighteen may take part",
        SAFEGUARDING_TAG,
        s.PolicyResponse,
        status=201,
        request=s.PolicyCreate,
        errors=(400, 403, 409),
    ),
    RateLimit("chat-policy", 20, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def propose_policy(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.PolicyCreate)
    found = channel_policy.propose_policy(current_user(request), body.choice, body.assessment, now=timezone.now())
    return respond(_policy(found), 201)


@acts(
    EndpointSpec(
        "decideChatChannelPolicy",
        "Approve or reject a change someone else proposed",
        SAFEGUARDING_TAG,
        s.PolicyResponse,
        request=s.Decision,
        errors=(403, 404, 409),
    ),
    RateLimit("chat-policy", 20, HOUR),
    action=Action.CHAT_SAFEGUARD,
    step_up=True,
)
def decide_policy(request: HttpRequest, policy_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.Decision)
    found = channel_policy.decide_policy(current_user(request), policy_id, approve=body.approve, now=timezone.now())
    return respond(_policy(found))
