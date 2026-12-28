from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AwareDatetime, Field, model_validator

from apps.calls.domain import call_rules as rules
from apps.calls.domain.call_rules import (
    CallRole,
    CallState,
    ConsentAction,
    EncryptionMode,
    EndedReason,
    MeetingKind,
    ParticipantState,
    RecordingStatus,
)
from apps.identity.api.endpoints import Changes, optional, text
from apps.identity.api.schemas import Strict


class CallQuery(Strict):
    room_id: uuid.UUID | None = None


class CallCreate(Strict):
    id: uuid.UUID = Field(description="Chosen by the device, so that starting the same call twice starts one.")
    room_id: uuid.UUID
    device_id: uuid.UUID
    kind: MeetingKind | None = Field(default=None, description="Needed only where the conversation holds several.")
    topic: Annotated[str, text(rules.MAX_TOPIC)] = ""
    scheduled_for: AwareDatetime | None = None
    waiting_room: bool = False
    recorded: bool = Field(default=False, description="Board meetings only. They are not end-to-end encrypted.")


class CallChanges(Changes):
    """What the host changes for everyone."""

    is_locked: bool = optional()
    waiting_room_enabled: bool = optional()
    camera_allowed: bool = optional()
    screen_share_allowed: bool = optional()
    stage_mode: bool = optional()


class CallDevice(Strict):
    device_id: uuid.UUID


class CallHand(Strict):
    raised: bool


class CallPersonChanges(Changes):
    """One change at a time."""

    is_muted_by_host: bool = optional()
    is_on_stage: bool = optional()
    is_co_host: bool = optional()

    @model_validator(mode="after")
    def _is_one(self) -> CallPersonChanges:
        if len(self.model_fields_set) > 1:
            raise ValueError("Send one change at a time.")
        return self


class CallConsentRequest(Strict):
    action: ConsentAction
    policy_version_code: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
    client_attestation_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] = Field(
        description="A digest of the words the person was shown before they answered."
    )


class CallPersonResponse(Strict):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    device_id: uuid.UUID
    leaf_index: int | None = Field(description="The device's place in the encryption. Compare it with your own copy.")
    role: CallRole
    state: ParticipantState
    hand_raised: bool
    is_muted_by_host: bool
    is_on_stage: bool
    joined_at: datetime


class CallSummary(Strict):
    id: uuid.UUID
    room_id: uuid.UUID
    kind: MeetingKind
    state: CallState
    topic: str
    created_by: uuid.UUID
    scheduled_for: datetime | None
    started_at: datetime | None
    is_recorded: bool


class CallList(Strict):
    items: list[CallSummary]
    takes_calls: bool = Field(
        description="False when no call can be started or planned in the conversation that was asked about."
    )


class CallRecording(Strict):
    status: RecordingStatus
    officers_agreed: int
    officers_needed: int
    own_answer: ConsentAction | None
    waiting_for: int = Field(description="People connected who have not agreed.")


class CallResponse(CallSummary):
    version: int
    encryption_mode: EncryptionMode
    is_locked: bool
    waiting_room_enabled: bool
    camera_allowed: bool
    screen_share_allowed: bool
    stage_mode: bool
    required_min_mls_epoch: int
    paused_until: datetime | None = Field(description="When the call ends unless a second supervisor is back.")
    ended_at: datetime | None
    ended_reason: EndedReason | None
    me: CallPersonResponse | None
    people: list[CallPersonResponse]
    recording: CallRecording | None


class JoinTokenResponse(Strict):
    url: str
    token: str
    expires_at: datetime
    epoch: int
    rejoin_seq: int
    leaf_index: int
    is_audio_only: bool
