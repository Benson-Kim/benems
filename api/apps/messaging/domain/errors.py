from __future__ import annotations

from apps.platform.domain.errors import ConflictError, DomainError, ValidationError


class MemberRemovalRequiredError(ConflictError):
    code = "member_removal_commit_required"
    default_message = "Someone who lost access must be removed from this room before anyone writes in it."


class StaleEpochError(ConflictError):
    code = "stale_epoch"
    default_message = "The room's keys changed. Catch up, then try again."


class RoomFrozenError(ConflictError):
    code = "room_frozen"
    default_message = "This room is paused until two vetted adults are watching over it."


class NotInEncryptionError(ConflictError):
    code = "device_not_in_room"
    default_message = "This device has no place in the room's encryption. Join it again first."


class InvalidWireError(ValidationError):
    code = "invalid_chat_message"
    default_message = "The encrypted message is not valid."


class FrankingMismatchError(ValidationError):
    code = "franking_mismatch"
    default_message = "What was sent does not match the message on record."


class DownloadUsedError(DomainError):
    status_code = 428
    code = "download_refused"
    default_message = "This download link was used or has expired. Ask for a new one."


class ArchiveDeliveredError(DomainError):
    status_code = 410
    code = "already_delivered"
    default_message = "This archive was already delivered. Agree a new referral to make another."
