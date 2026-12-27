import datetime
import uuid

import django.db.models.deletion
import django.db.models.expressions
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("messaging", "0004_encrypted_chat_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CallSession",
            fields=[
                ("id", models.UUIDField(primary_key=True, serialize=False)),
                (
                    "scope_type",
                    models.CharField(
                        choices=[
                            ("ORGANIZATION", "Organization"),
                            ("EVENT", "Event"),
                            ("SCHOOL", "School"),
                            ("RETREAT_DAY", "Retreat day"),
                            ("RETREAT_SESSION", "Retreat session"),
                            ("GRADUATE", "Graduate"),
                            ("COMMITTEE", "Committee"),
                            ("DONOR_PARTNER", "Donor partner"),
                        ],
                        max_length=32,
                    ),
                ),
                ("scope_id", models.UUIDField(null=True)),
                (
                    "meeting_kind",
                    models.CharField(
                        choices=[
                            ("direct_1to1", "Direct 1to1"),
                            ("committee_meeting", "Committee meeting"),
                            ("school_liaison", "School liaison"),
                            ("donor_briefing", "Donor briefing"),
                            ("safeguarded_minor", "Safeguarded minor"),
                            ("board_governance", "Board governance"),
                        ],
                        max_length=24,
                    ),
                ),
                ("livekit_room_name", models.CharField(max_length=41, unique=True)),
                ("sealed_topic", models.TextField(blank=True)),
                (
                    "encryption_mode",
                    models.CharField(
                        choices=[
                            ("sframe_e2ee", "Sframe e2ee"),
                            ("board_governance_recorded", "Board governance recorded"),
                        ],
                        default="sframe_e2ee",
                        max_length=32,
                    ),
                ),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("scheduled", "Scheduled"),
                            ("ringing", "Ringing"),
                            ("live", "Live"),
                            ("safeguarding_paused", "Safeguarding paused"),
                            ("ended", "Ended"),
                        ],
                        default="ringing",
                        max_length=24,
                    ),
                ),
                ("waiting_room_enabled", models.BooleanField(default=False)),
                ("is_locked", models.BooleanField(default=False)),
                ("stage_mode", models.BooleanField(default=False)),
                ("camera_allowed", models.BooleanField(default=True)),
                ("screen_share_allowed", models.BooleanField(default=True)),
                ("required_min_mls_epoch", models.BigIntegerField(default=0)),
                ("safeguarding_pause_count", models.PositiveSmallIntegerField(default=0)),
                ("safeguarding_pause_total_seconds", models.PositiveSmallIntegerField(default=0)),
                ("safeguarding_grace_deadline_at", models.DateTimeField(null=True)),
                ("unreachable_checks", models.PositiveSmallIntegerField(default=0)),
                ("empty_since", models.DateTimeField(null=True)),
                (
                    "recording_status",
                    models.CharField(
                        choices=[
                            ("off", "Off"),
                            ("starting", "Starting"),
                            ("running", "Running"),
                            ("stopped", "Stopped"),
                        ],
                        default="off",
                        max_length=16,
                    ),
                ),
                ("recording_job_id", models.CharField(blank=True, max_length=64)),
                ("recording_storage_key", models.CharField(blank=True, max_length=64)),
                ("recording_sha256", models.CharField(blank=True, max_length=64)),
                (
                    "ended_reason",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("ended_by_host", "Ended by host"),
                            ("everyone_left", "Everyone left"),
                            ("not_answered", "Not answered"),
                            ("chaperone_minimum_lost", "Chaperone minimum lost"),
                            ("media_server_unreachable", "Media server unreachable"),
                            ("removal_failed", "Removal failed"),
                            ("cancelled", "Cancelled"),
                        ],
                        max_length=32,
                    ),
                ),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("scheduled_for", models.DateTimeField(null=True)),
                ("started_at", models.DateTimeField(null=True)),
                ("ended_at", models.DateTimeField(null=True)),
                ("room_closed_at", models.DateTimeField(null=True)),
                (
                    "chat_room",
                    models.ForeignKey(
                        db_constraint=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="calls",
                        to="messaging.chatroom",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="CallParticipant",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("session_id", models.UUIDField(null=True)),
                (
                    "call_role",
                    models.CharField(
                        choices=[
                            ("host", "Host"),
                            ("co_host", "Co host"),
                            ("supervisor", "Supervisor"),
                            ("participant", "Participant"),
                            ("guest", "Guest"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("waiting_room", "Waiting room"),
                            ("waiting_for_supervisors", "Waiting for supervisors"),
                            ("admitted", "Admitted"),
                            ("connected", "Connected"),
                            ("left", "Left"),
                            ("kicked", "Kicked"),
                            ("evicted", "Evicted"),
                        ],
                        max_length=24,
                    ),
                ),
                ("rejoin_seq", models.PositiveIntegerField(default=0)),
                ("media_session", models.CharField(blank=True, max_length=64)),
                ("ended_media_session", models.CharField(blank=True, max_length=64)),
                ("hand_raised", models.BooleanField(default=False)),
                ("is_muted_by_host", models.BooleanField(default=False)),
                ("is_on_stage", models.BooleanField(default=False)),
                ("ip_hash", models.CharField(blank=True, max_length=64)),
                ("joined_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("admitted_at", models.DateTimeField(null=True)),
                ("connected_at", models.DateTimeField(null=True)),
                ("left_at", models.DateTimeField(null=True)),
                (
                    "device",
                    models.ForeignKey(
                        db_constraint=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="messaging.chatdevice",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "call",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="participants", to="calls.callsession"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="JoinTokenIssue",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("mls_epoch", models.BigIntegerField()),
                ("rejoin_seq", models.PositiveIntegerField()),
                ("token_jti_sha256", models.CharField(max_length=64, unique=True)),
                ("grants_code", models.CharField(max_length=64)),
                ("nbf", models.DateTimeField()),
                ("exp", models.DateTimeField()),
                (
                    "call",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="calls.callsession"
                    ),
                ),
                (
                    "participant",
                    models.ForeignKey(
                        db_constraint=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="tokens",
                        to="calls.callparticipant",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RecordingActivation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "call",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="activations", to="calls.callsession"
                    ),
                ),
                (
                    "officer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RecordingConsent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "consent_action",
                    models.CharField(choices=[("GRANTED", "Granted"), ("WITHDRAWN", "Withdrawn")], max_length=16),
                ),
                ("policy_version_code", models.CharField(max_length=64)),
                ("client_attestation_sha256", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "call",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="consents", to="calls.callsession"
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="WebhookReceipt",
            fields=[
                ("webhook_id", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("event_type_code", models.CharField(max_length=64)),
                ("room_sid_sha256", models.CharField(blank=True, max_length=64)),
                ("payload_sha256", models.CharField(max_length=64)),
                ("received_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("webhook_id__regex", "^[A-Za-z0-9_-]{4,64}$")), name="calls_receipt_id"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("event_type_code__regex", "^[a-z0-9][a-z0-9._-]{0,63}$")),
                        name="calls_receipt_event",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("payload_sha256__regex", "^[0-9a-f]{64}$"),
                            models.Q(
                                ("room_sid_sha256", ""), ("room_sid_sha256__regex", "^[0-9a-f]{64}$"), _connector="OR"
                            ),
                        ),
                        name="calls_receipt_digests",
                    ),
                ],
            },
        ),
        migrations.AddIndex(
            model_name="callsession",
            index=models.Index(
                condition=models.Q(("state__in", ["live", "ringing", "safeguarding_paused"])),
                fields=["created_at"],
                name="calls_session_active_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="callsession",
            index=models.Index(
                condition=models.Q(("room_closed_at__isnull", True), ("state", "ended")),
                fields=["ended_at"],
                name="calls_session_unclosed_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="callsession",
            index=models.Index(
                condition=models.Q(("recording_storage_key", ""), _negated=True),
                fields=["ended_at"],
                name="calls_session_recorded_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.UniqueConstraint(
                condition=models.Q(("state__in", ["live", "ringing", "safeguarding_paused"])),
                fields=("chat_room",),
                name="calls_session_one_active",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "scope_type__in",
                        [
                            "COMMITTEE",
                            "DONOR_PARTNER",
                            "EVENT",
                            "GRADUATE",
                            "ORGANIZATION",
                            "RETREAT_DAY",
                            "RETREAT_SESSION",
                            "SCHOOL",
                        ],
                    )
                ),
                name="calls_session_known_scope_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_id__isnull", True), ("scope_type", "ORGANIZATION")),
                    models.Q(models.Q(("scope_type", "ORGANIZATION"), _negated=True), ("scope_id__isnull", False)),
                    _connector="OR",
                ),
                name="calls_session_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "meeting_kind__in",
                        [
                            "board_governance",
                            "committee_meeting",
                            "direct_1to1",
                            "donor_briefing",
                            "safeguarded_minor",
                            "school_liaison",
                        ],
                    )
                ),
                name="calls_session_known_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("encryption_mode__in", ["board_governance_recorded", "sframe_e2ee"])),
                name="calls_session_known_mode",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("state__in", ["ended", "live", "ringing", "safeguarding_paused", "scheduled"])),
                name="calls_session_known_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("recording_status__in", ["off", "running", "starting", "stopped"])),
                name="calls_session_known_recording",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("livekit_room_name__regex", "^call-[0-9a-f-]{36}$")), name="calls_session_room_name"
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("sealed_topic", ""), ("sealed_topic__startswith", "gAAAA"), _connector="OR"),
                name="calls_session_topic_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("meeting_kind", "board_governance"),
                    models.Q(("encryption_mode", "sframe_e2ee"), ("recording_storage_key", "")),
                    _connector="OR",
                ),
                name="calls_session_only_boards_record",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("encryption_mode", "board_governance_recorded"),
                    models.Q(
                        ("recording_job_id", ""),
                        ("recording_sha256", ""),
                        ("recording_status", "off"),
                        ("recording_storage_key", ""),
                    ),
                    _connector="OR",
                ),
                name="calls_session_private_never_records",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("recording_sha256", ""), ("recording_sha256__regex", "^[0-9a-f]{64}$"), _connector="OR"
                ),
                name="calls_session_recording_digest",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("safeguarding_pause_count__lte", 2)), name="calls_session_pause_count"
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("safeguarding_pause_total_seconds__lte", 20)), name="calls_session_pause_seconds"
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("safeguarding_grace_deadline_at__isnull", False), ("state", "safeguarding_paused")),
                    models.Q(
                        models.Q(("state", "safeguarding_paused"), _negated=True),
                        ("safeguarding_grace_deadline_at__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="calls_session_pause_has_deadline",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("ended_at__isnull", False), ("state", "ended"), models.Q(("ended_reason", ""), _negated=True)
                    ),
                    models.Q(
                        models.Q(("state", "ended"), _negated=True), ("ended_at__isnull", True), ("ended_reason", "")
                    ),
                    _connector="OR",
                ),
                name="calls_session_end_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("state", "scheduled"), _negated=True), ("scheduled_for__isnull", False), _connector="OR"
                ),
                name="calls_session_scheduled_has_time",
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("required_min_mls_epoch__gte", 0)), name="calls_session_epoch_counts_up"
            ),
        ),
        migrations.AddConstraint(
            model_name="callsession",
            constraint=models.CheckConstraint(
                condition=models.Q(("room_closed_at__isnull", True), ("state", "ended"), _connector="OR"),
                name="calls_session_room_closes_last",
            ),
        ),
        migrations.AddIndex(
            model_name="callparticipant",
            index=models.Index(
                condition=models.Q(("state__in", ["left", "kicked", "evicted"]), _negated=True),
                fields=["user"],
                name="calls_participant_present_idx",
            ),
        ),
        migrations.AddConstraint(
            model_name="callparticipant",
            constraint=models.UniqueConstraint(fields=("call", "user"), name="calls_participant_once"),
        ),
        migrations.AddConstraint(
            model_name="callparticipant",
            constraint=models.UniqueConstraint(fields=("id", "call"), name="calls_participant_id_call_unique"),
        ),
        migrations.AddConstraint(
            model_name="callparticipant",
            constraint=models.UniqueConstraint(
                condition=models.Q(("call_role", "host")), fields=("call",), name="calls_participant_one_host"
            ),
        ),
        migrations.AddConstraint(
            model_name="callparticipant",
            constraint=models.CheckConstraint(
                condition=models.Q(("call_role__in", ["co_host", "guest", "host", "participant", "supervisor"])),
                name="calls_participant_known_role",
            ),
        ),
        migrations.AddConstraint(
            model_name="callparticipant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "state__in",
                        [
                            "admitted",
                            "connected",
                            "evicted",
                            "kicked",
                            "left",
                            "waiting_for_supervisors",
                            "waiting_room",
                        ],
                    )
                ),
                name="calls_participant_known_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="jointokenissue",
            constraint=models.UniqueConstraint(fields=("participant", "rejoin_seq"), name="calls_token_new_sequence"),
        ),
        migrations.AddConstraint(
            model_name="jointokenissue",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("exp__gt", models.F("nbf")),
                    (
                        "exp__lte",
                        django.db.models.expressions.CombinedExpression(
                            models.F("nbf"), "+", models.Value(datetime.timedelta(seconds=60))
                        ),
                    ),
                ),
                name="calls_token_short_lived",
            ),
        ),
        migrations.AddConstraint(
            model_name="jointokenissue",
            constraint=models.CheckConstraint(
                condition=models.Q(("token_jti_sha256__regex", "^[0-9a-f]{64}$")), name="calls_token_digest"
            ),
        ),
        migrations.AddConstraint(
            model_name="jointokenissue",
            constraint=models.CheckConstraint(
                condition=models.Q(("grants_code__regex", "^[a-z0-9][a-z0-9._-]{0,63}$")),
                name="calls_token_grants_code",
            ),
        ),
        migrations.AddConstraint(
            model_name="recordingactivation",
            constraint=models.UniqueConstraint(fields=("call", "officer"), name="calls_activation_once_each"),
        ),
        migrations.AddIndex(
            model_name="recordingconsent",
            index=models.Index(fields=["call", "user", "-created_at"], name="calls_consent_latest_idx"),
        ),
        migrations.AddConstraint(
            model_name="recordingconsent",
            constraint=models.CheckConstraint(
                condition=models.Q(("consent_action__in", ["GRANTED", "WITHDRAWN"])), name="calls_consent_known_action"
            ),
        ),
        migrations.AddConstraint(
            model_name="recordingconsent",
            constraint=models.CheckConstraint(
                condition=models.Q(("policy_version_code__regex", "^[a-z0-9][a-z0-9._-]{0,63}$")),
                name="calls_consent_policy_code",
            ),
        ),
        migrations.AddConstraint(
            model_name="recordingconsent",
            constraint=models.CheckConstraint(
                condition=models.Q(("client_attestation_sha256__regex", "^[0-9a-f]{64}$")), name="calls_consent_digest"
            ),
        ),
    ]
