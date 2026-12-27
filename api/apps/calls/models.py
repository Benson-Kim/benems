"""Records of calls. The server keeps who, where and when. What is said and shown passes through the media server
encrypted and is never stored, except a recording of a board meeting that everyone in it agreed to."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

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
from apps.identity.domain.roles import SCOPE_CHOICES, ScopeType
from apps.messaging.models import ChatDevice, ChatRoom
from apps.platform.db.model_checks import choices, one_of, sealed
from apps.platform.records import VersionGuard

SUBJECT = "call_session"
_HEX_DIGEST = r"^[0-9a-f]{64}$"
_CODE = r"^[a-z0-9][a-z0-9._-]{0,63}$"


def _person(*, null: bool = False) -> models.ForeignKey[Any, Any]:
    return models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=null, related_name="+")


def _values(states: frozenset[CallState]) -> list[str]:
    return sorted(state.value for state in states)


class CallSession(models.Model):
    # Chosen by whoever starts the call, so that asking twice starts one.
    id = models.UUIDField(primary_key=True)
    # The migration that adds the rules makes these keys, which refuse at once instead of when a transaction ends.
    chat_room = models.ForeignKey(ChatRoom, on_delete=models.PROTECT, related_name="calls", db_constraint=False)
    scope_type = models.CharField(max_length=32, choices=SCOPE_CHOICES)
    scope_id = models.UUIDField(null=True)
    meeting_kind = models.CharField(max_length=24, choices=choices(MeetingKind))
    # Random, so the media server learns nothing of the call from its name.
    livekit_room_name = models.CharField(max_length=41, unique=True)
    sealed_topic = models.TextField(blank=True)
    encryption_mode = models.CharField(
        max_length=32, choices=choices(EncryptionMode), default=EncryptionMode.END_TO_END.value
    )
    state = models.CharField(max_length=24, choices=choices(CallState), default=CallState.RINGING.value)
    waiting_room_enabled = models.BooleanField(default=False)
    is_locked = models.BooleanField(default=False)
    stage_mode = models.BooleanField(default=False)
    camera_allowed = models.BooleanField(default=True)
    screen_share_allowed = models.BooleanField(default=True)
    # The keys everyone must have reached. Whoever holds older ones stops sending.
    required_min_mls_epoch = models.BigIntegerField(default=0)
    safeguarding_pause_count = models.PositiveSmallIntegerField(default=0)
    safeguarding_pause_total_seconds = models.PositiveSmallIntegerField(default=0)
    safeguarding_grace_deadline_at = models.DateTimeField(null=True)
    # Checks in a row that the media server did not answer.
    unreachable_checks = models.PositiveSmallIntegerField(default=0)
    empty_since = models.DateTimeField(null=True)
    recording_status = models.CharField(
        max_length=16, choices=choices(RecordingStatus), default=RecordingStatus.OFF.value
    )
    recording_job_id = models.CharField(max_length=64, blank=True)
    recording_storage_key = models.CharField(max_length=64, blank=True)
    recording_sha256 = models.CharField(max_length=rules.DIGEST_HEX, blank=True)
    ended_reason = models.CharField(max_length=32, choices=choices(EndedReason), blank=True)
    version = models.PositiveIntegerField(default=1)
    created_by = _person()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    scheduled_for = models.DateTimeField(null=True)
    started_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)
    # When the media server confirmed that the room is gone. Until then people may still hear each other in it.
    room_closed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["chat_room"],
                condition=Q(state__in=_values(rules.ACTIVE_STATES)),
                name="calls_session_one_active",
            ),
            models.CheckConstraint(condition=one_of("scope_type", ScopeType), name="calls_session_known_scope_type"),
            models.CheckConstraint(
                condition=Q(scope_type=ScopeType.ORGANIZATION.value, scope_id__isnull=True)
                | (~Q(scope_type=ScopeType.ORGANIZATION.value) & Q(scope_id__isnull=False)),
                name="calls_session_scope_registered",
            ),
            models.CheckConstraint(condition=one_of("meeting_kind", MeetingKind), name="calls_session_known_kind"),
            models.CheckConstraint(
                condition=one_of("encryption_mode", EncryptionMode), name="calls_session_known_mode"
            ),
            models.CheckConstraint(condition=one_of("state", CallState), name="calls_session_known_state"),
            models.CheckConstraint(
                condition=one_of("recording_status", RecordingStatus), name="calls_session_known_recording"
            ),
            models.CheckConstraint(
                condition=Q(livekit_room_name__regex=r"^call-[0-9a-f-]{36}$"), name="calls_session_room_name"
            ),
            models.CheckConstraint(condition=sealed("sealed_topic"), name="calls_session_topic_sealed"),
            models.CheckConstraint(
                condition=Q(meeting_kind=MeetingKind.BOARD.value)
                | Q(encryption_mode=EncryptionMode.END_TO_END.value, recording_storage_key=""),
                name="calls_session_only_boards_record",
            ),
            models.CheckConstraint(
                condition=Q(encryption_mode=EncryptionMode.RECORDED.value)
                | Q(
                    recording_status=RecordingStatus.OFF.value,
                    recording_job_id="",
                    recording_storage_key="",
                    recording_sha256="",
                ),
                name="calls_session_private_never_records",
            ),
            models.CheckConstraint(
                condition=Q(recording_sha256="") | Q(recording_sha256__regex=_HEX_DIGEST),
                name="calls_session_recording_digest",
            ),
            models.CheckConstraint(
                condition=Q(safeguarding_pause_count__lte=rules.MAX_PAUSES), name="calls_session_pause_count"
            ),
            models.CheckConstraint(
                condition=Q(safeguarding_pause_total_seconds__lte=rules.MAX_PAUSE_SECONDS),
                name="calls_session_pause_seconds",
            ),
            models.CheckConstraint(
                condition=Q(state=CallState.PAUSED.value, safeguarding_grace_deadline_at__isnull=False)
                | (~Q(state=CallState.PAUSED.value) & Q(safeguarding_grace_deadline_at__isnull=True)),
                name="calls_session_pause_has_deadline",
            ),
            models.CheckConstraint(
                condition=(Q(state=CallState.ENDED.value, ended_at__isnull=False) & ~Q(ended_reason=""))
                | (~Q(state=CallState.ENDED.value) & Q(ended_at__isnull=True, ended_reason="")),
                name="calls_session_end_complete",
            ),
            models.CheckConstraint(
                condition=~Q(state=CallState.SCHEDULED.value) | Q(scheduled_for__isnull=False),
                name="calls_session_scheduled_has_time",
            ),
            models.CheckConstraint(condition=Q(required_min_mls_epoch__gte=0), name="calls_session_epoch_counts_up"),
            models.CheckConstraint(
                condition=Q(room_closed_at__isnull=True) | Q(state=CallState.ENDED.value),
                name="calls_session_room_closes_last",
            ),
        ]
        indexes = [
            models.Index(
                fields=["created_at"],
                condition=Q(state__in=_values(rules.ACTIVE_STATES)),
                name="calls_session_active_idx",
            ),
            models.Index(
                fields=["ended_at"],
                condition=Q(state=CallState.ENDED.value, room_closed_at__isnull=True),
                name="calls_session_unclosed_idx",
            ),
            models.Index(
                fields=["ended_at"], condition=~Q(recording_storage_key=""), name="calls_session_recorded_idx"
            ),
        ]

    def __str__(self) -> str:
        return str(self.pk)

    @property
    def kind(self) -> MeetingKind:
        return MeetingKind(self.meeting_kind)

    @property
    def is_active(self) -> bool:
        return self.state in rules.ACTIVE_STATES

    @property
    def topic_key(self) -> tuple[str, uuid.UUID]:
        """Whose key seals the topic: one about a person goes when that person is erased."""
        beneficiary_id = self.chat_room.beneficiary_id
        return ("beneficiary", beneficiary_id) if beneficiary_id else (SUBJECT, self.pk)

    def save_change(self, *fields: str, guard: VersionGuard | None = None) -> None:
        """Every change counts, so that whoever hears of two of them knows which is the later."""
        if guard is not None:
            guard.check(self.version)
        self.version += 1
        self.save(update_fields=[*fields, "version"])

    def pause(self, now: datetime) -> None:
        self.state = CallState.PAUSED.value
        self.safeguarding_pause_count += 1
        self.safeguarding_grace_deadline_at = rules.pause_deadline(self.safeguarding_pause_total_seconds, now)
        self.save_change("state", "safeguarding_pause_count", "safeguarding_grace_deadline_at")

    def _stop_the_clock(self, now: datetime) -> None:
        if self.safeguarding_grace_deadline_at is not None:
            used = rules.pause_seconds_used(self.safeguarding_grace_deadline_at, now)
            self.safeguarding_pause_total_seconds = max(used, self.safeguarding_pause_total_seconds)
            self.safeguarding_grace_deadline_at = None

    def go_live(self, now: datetime) -> None:
        self._stop_the_clock(now)
        self.state = CallState.LIVE.value
        self.started_at = self.started_at or now
        self.save_change("state", "started_at", "safeguarding_pause_total_seconds", "safeguarding_grace_deadline_at")

    def end(self, reason: EndedReason, now: datetime) -> None:
        self._stop_the_clock(now)
        self.state = CallState.ENDED.value
        self.ended_reason = reason.value
        self.ended_at = now
        self.save_change(
            "state", "ended_reason", "ended_at", "safeguarding_pause_total_seconds", "safeguarding_grace_deadline_at"
        )

    def require_epoch(self, epoch: int) -> None:
        self.required_min_mls_epoch = max(self.required_min_mls_epoch, epoch)
        self.save_change("required_min_mls_epoch")


class CallParticipant(models.Model):
    """One person in one call, from the moment they ask to come in."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    call = models.ForeignKey(CallSession, on_delete=models.PROTECT, related_name="participants")
    user = _person()
    device = models.ForeignKey(ChatDevice, on_delete=models.PROTECT, related_name="+", db_constraint=False)
    # The sign-in they called from. When it ends, so does their part in the call.
    session_id = models.UUIDField(null=True)
    call_role = models.CharField(max_length=16, choices=choices(CallRole))
    state = models.CharField(max_length=24, choices=choices(ParticipantState))
    # Goes into the keys a device sends with, and rises with every token, so no two connections share a key.
    rejoin_seq = models.PositiveIntegerField(default=0)
    # Which of the media server's connections counts. News of an earlier one arrives late.
    media_session = models.CharField(max_length=64, blank=True)
    # The last one that ended. News that it opened can arrive after that.
    ended_media_session = models.CharField(max_length=64, blank=True)
    hand_raised = models.BooleanField(default=False)
    is_muted_by_host = models.BooleanField(default=False)
    is_on_stage = models.BooleanField(default=False)
    ip_hash = models.CharField(max_length=64, blank=True)
    joined_at = models.DateTimeField(default=timezone.now, editable=False)
    admitted_at = models.DateTimeField(null=True)
    connected_at = models.DateTimeField(null=True)
    # Also set while they are expected back after losing the connection.
    left_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["call", "user"], name="calls_participant_once"),
            models.UniqueConstraint(fields=["id", "call"], name="calls_participant_id_call_unique"),
            models.UniqueConstraint(
                fields=["call"], condition=Q(call_role=CallRole.HOST.value), name="calls_participant_one_host"
            ),
            models.CheckConstraint(condition=one_of("call_role", CallRole), name="calls_participant_known_role"),
            models.CheckConstraint(condition=one_of("state", ParticipantState), name="calls_participant_known_state"),
        ]
        indexes = [
            models.Index(
                fields=["user"],
                condition=~Q(state__in=["left", "kicked", "evicted"]),
                name="calls_participant_present_idx",
            )
        ]

    def __str__(self) -> str:
        return str(self.pk)

    @property
    def role(self) -> CallRole:
        return CallRole(self.call_role)

    @property
    def is_inside(self) -> bool:
        return self.state in rules.INSIDE

    @property
    def is_moderator(self) -> bool:
        return self.role in rules.MODERATORS and self.is_inside

    @property
    def is_expected_back(self) -> bool:
        return self.state == ParticipantState.ADMITTED and self.left_at is not None

    @property
    def identity(self) -> str:
        """How the media server knows this device. It carries ids only."""
        return f"{self.user_id}:{self.device_id}"

    def let_in(self, now: datetime) -> None:
        self.state = ParticipantState.ADMITTED.value
        self.admitted_at = self.admitted_at or now
        self.left_at = None
        self.save(update_fields=["state", "admitted_at", "left_at"])

    def connect(self, media_session: str, now: datetime) -> None:
        self.state = ParticipantState.CONNECTED.value
        self.media_session = media_session
        self.connected_at = now
        self.left_at = None
        self.save(update_fields=["state", "media_session", "connected_at", "left_at"])

    def _end_connection(self) -> None:
        self.ended_media_session = self.media_session or self.ended_media_session
        self.media_session = ""

    def lose_connection(self, now: datetime) -> None:
        """A device that has taken another token since is on its way back, so its place is kept while
        that token lasts."""
        if not self.tokens.filter(nbf__gt=self.connected_at, exp__gt=now).exists():
            self.leave(ParticipantState.LEFT, now)
            return
        self._end_connection()
        self.state = ParticipantState.ADMITTED.value
        self.left_at = now
        self.save(update_fields=["state", "left_at", "media_session", "ended_media_session"])

    def leave(self, state: ParticipantState, now: datetime) -> None:
        self._end_connection()
        self.state = state.value
        self.left_at = now
        self.hand_raised = False
        self.save(update_fields=["state", "left_at", "hand_raised", "media_session", "ended_media_session"])


class JoinTokenIssue(models.Model):
    """That a token was given out, never the token."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    call = models.ForeignKey(CallSession, on_delete=models.PROTECT, related_name="+")
    participant = models.ForeignKey(
        CallParticipant, on_delete=models.PROTECT, related_name="tokens", db_constraint=False
    )
    mls_epoch = models.BigIntegerField()
    rejoin_seq = models.PositiveIntegerField()
    token_jti_sha256 = models.CharField(max_length=rules.DIGEST_HEX, unique=True)
    grants_code = models.CharField(max_length=64)
    nbf = models.DateTimeField()
    exp = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["participant", "rejoin_seq"], name="calls_token_new_sequence"),
            models.CheckConstraint(
                condition=Q(exp__gt=F("nbf")) & Q(exp__lte=F("nbf") + rules.MAX_TOKEN_SPAN),
                name="calls_token_short_lived",
            ),
            models.CheckConstraint(condition=Q(token_jti_sha256__regex=_HEX_DIGEST), name="calls_token_digest"),
            models.CheckConstraint(condition=Q(grants_code__regex=_CODE), name="calls_token_grants_code"),
        ]

    def __str__(self) -> str:
        return str(self.pk)


class RecordingActivation(models.Model):
    """One of the officers who agreed that a board meeting may be recorded."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    call = models.ForeignKey(CallSession, on_delete=models.PROTECT, related_name="activations")
    officer = _person()
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["call", "officer"], name="calls_activation_once_each")]

    def __str__(self) -> str:
        return str(self.pk)


class RecordingConsent(models.Model):
    """What someone answered when asked to be recorded. Their latest answer counts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    call = models.ForeignKey(CallSession, on_delete=models.PROTECT, related_name="consents")
    user = _person()
    consent_action = models.CharField(max_length=16, choices=choices(ConsentAction))
    policy_version_code = models.CharField(max_length=64)
    client_attestation_sha256 = models.CharField(max_length=rules.DIGEST_HEX)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=one_of("consent_action", ConsentAction), name="calls_consent_known_action"
            ),
            models.CheckConstraint(condition=Q(policy_version_code__regex=_CODE), name="calls_consent_policy_code"),
            models.CheckConstraint(
                condition=Q(client_attestation_sha256__regex=_HEX_DIGEST), name="calls_consent_digest"
            ),
        ]
        indexes = [models.Index(fields=["call", "user", "-created_at"], name="calls_consent_latest_idx")]

    def __str__(self) -> str:
        return str(self.pk)


class WebhookReceipt(models.Model):
    """That the media server told us something, so that the same message is never acted on twice."""

    webhook_id = models.CharField(max_length=64, primary_key=True)
    event_type_code = models.CharField(max_length=64)
    room_sid_sha256 = models.CharField(max_length=rules.DIGEST_HEX, blank=True)
    payload_sha256 = models.CharField(max_length=rules.DIGEST_HEX)
    received_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(webhook_id__regex=r"^[A-Za-z0-9_-]{4,64}$"), name="calls_receipt_id"),
            models.CheckConstraint(condition=Q(event_type_code__regex=_CODE), name="calls_receipt_event"),
            models.CheckConstraint(
                condition=Q(payload_sha256__regex=_HEX_DIGEST)
                & (Q(room_sid_sha256="") | Q(room_sid_sha256__regex=_HEX_DIGEST)),
                name="calls_receipt_digests",
            ),
        ]

    def __str__(self) -> str:
        return self.webhook_id
