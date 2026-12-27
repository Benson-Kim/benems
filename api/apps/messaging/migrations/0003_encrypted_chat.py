import datetime
import uuid

import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.text
import django.db.models.lookups
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import apps.messaging.db.fields
import apps.messaging.domain.chat_rules
from apps.messaging.db.envelope_table import SplitByMonth


class Migration(migrations.Migration):
    dependencies = [
        ("beneficiaries", "0006_adult_transition_rules"),
        ("identity", "0018_grant_delegation_guard"),
        ("messaging", "0002_row_access_and_guards"),
        ("workspaces", "0002_committee_rules"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ChatDevice",
            fields=[
                ("id", models.UUIDField(primary_key=True, serialize=False)),
                ("slot", models.PositiveSmallIntegerField(null=True)),
                ("label", models.CharField(blank=True, max_length=60)),
                ("identity_public_key_p256", models.BinaryField()),
                ("passkey_credential_id", models.BinaryField(null=True)),
                ("passkey_binding_signature", models.BinaryField(null=True)),
                ("passkey_authenticator_data", models.BinaryField(null=True)),
                ("passkey_client_data", models.BinaryField(null=True)),
                ("cross_signature", models.BinaryField(null=True)),
                ("cross_signed_at", models.DateTimeField(null=True)),
                ("enrolled_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("last_resort_used_at", models.DateTimeField(null=True)),
                ("revoked_at", models.DateTimeField(null=True)),
                (
                    "cross_signed_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="messaging.chatdevice",
                    ),
                ),
                (
                    "revoked_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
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
            name="ChatKeyTransparencyEntry",
            fields=[
                ("sequence", models.BigIntegerField(primary_key=True, serialize=False)),
                (
                    "event",
                    models.CharField(
                        choices=[
                            ("device_enrolled", "Device enrolled"),
                            ("device_vouched", "Device vouched"),
                            ("device_revoked", "Device revoked"),
                        ],
                        max_length=24,
                    ),
                ),
                ("user_id", models.UUIDField()),
                ("device_id", models.UUIDField()),
                ("public_key_hex", models.CharField(max_length=130)),
                ("prev_entry_hash", models.BinaryField()),
                ("entry_hash", models.BinaryField(unique=True)),
                ("created_at", models.DateTimeField()),
            ],
            options={
                "indexes": [models.Index(fields=["user_id", "sequence"], name="messaging_keylog_person_idx")],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("sequence__gte", 1)), name="messaging_keylog_starts_at_one"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("event__in", ["device_enrolled", "device_revoked", "device_vouched"])),
                        name="messaging_keylog_known_event",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("public_key_hex__regex", "^04[0-9a-f]{128}$")),
                        name="messaging_keylog_key_shape",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Length("prev_entry_hash"), 32
                            ),
                            django.db.models.lookups.Exact(django.db.models.functions.text.Length("entry_hash"), 32),
                        ),
                        name="messaging_keylog_hash_size",
                    ),
                    models.UniqueConstraint(fields=("prev_entry_hash",), name="messaging_keylog_never_forks"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ChatRoom",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("mls_group_id", models.BinaryField(unique=True)),
                (
                    "room_kind",
                    models.CharField(
                        choices=[
                            ("direct", "Direct"),
                            ("graduate_support", "Graduate support"),
                            ("safeguarded_beneficiary", "Safeguarded beneficiary"),
                            ("committee", "Committee"),
                            ("stakeholder", "Stakeholder"),
                        ],
                        max_length=32,
                    ),
                ),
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
                    "sensitivity_tier",
                    models.CharField(
                        choices=[
                            ("standard", "Standard"),
                            ("restricted", "Restricted"),
                            ("safeguarding", "Safeguarding"),
                        ],
                        default="standard",
                        max_length=16,
                    ),
                ),
                ("sealed_title", models.TextField(blank=True)),
                ("current_epoch", models.BigIntegerField(default=0)),
                ("last_room_seq", models.BigIntegerField(default=0)),
                ("heal_required", models.BooleanField(default=False)),
                ("is_frozen_pending_supervisor", models.BooleanField(default=False)),
                ("group_info", models.BinaryField(null=True)),
                ("group_info_epoch", models.BigIntegerField(null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("last_activity_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "beneficiary",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "collaboration_link",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="workspaces.crosscommitteecollaborationlink",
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
            name="ChatAttachment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("awaiting_upload", "Awaiting upload"),
                            ("uploading", "Uploading"),
                            ("stored", "Stored"),
                            ("removed", "Removed"),
                        ],
                        default="awaiting_upload",
                        max_length=16,
                    ),
                ),
                ("object_key", models.CharField(blank=True, max_length=64)),
                ("ciphertext_size", models.PositiveIntegerField()),
                ("ciphertext_sha256", models.CharField(max_length=64)),
                ("upload_token", models.UUIDField(null=True)),
                ("upload_started_at", models.DateTimeField(null=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("stored_at", models.DateTimeField(null=True)),
                ("sent_at", models.DateTimeField(null=True)),
                (
                    "uploaded_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="attachments", to="messaging.chatroom"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ChatRoomDeviceLeaf",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("leaf_index", models.PositiveIntegerField()),
                ("added_epoch", models.BigIntegerField()),
                ("removed_epoch", models.BigIntegerField(null=True)),
                (
                    "device",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="leaves", to="messaging.chatdevice"
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="leaves", to="messaging.chatroom"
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
            name="ChatRoomParticipant",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "capacity",
                    models.CharField(
                        choices=[
                            ("member", "Member"),
                            ("beneficiary", "Beneficiary"),
                            ("guardian", "Guardian"),
                            ("supervisor", "Supervisor"),
                        ],
                        default="member",
                        max_length=16,
                    ),
                ),
                (
                    "via_scope_type",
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
                ("via_scope_id", models.UUIDField(null=True)),
                ("is_manager", models.BooleanField(default=False)),
                ("joined_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("left_at", models.DateTimeField(null=True)),
                ("last_read_seq", models.BigIntegerField(default=0)),
                (
                    "added_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="participants",
                        to="messaging.chatroom",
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
            name="ChatSafeguardingReport",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "kind",
                    models.CharField(
                        choices=[("message", "Message"), ("narrative_only", "Narrative only")], max_length=16
                    ),
                ),
                ("reported_envelope_id", models.UUIDField(null=True)),
                ("reported_envelope_created_at", models.DateTimeField(null=True)),
                ("franking_verified", models.BooleanField(default=False)),
                ("sealed_transcript", models.TextField(blank=True)),
                ("sealed_notes", models.TextField(blank=True)),
                (
                    "status",
                    models.CharField(
                        choices=[("open", "Open"), ("under_review", "Under review"), ("closed", "Closed")],
                        default="open",
                        max_length=16,
                    ),
                ),
                ("sealed_outcome", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("closed_at", models.DateTimeField(null=True)),
                (
                    "beneficiary",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="beneficiaries.beneficiary",
                    ),
                ),
                (
                    "handled_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reported_sender",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reporter",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="messaging.chatroom",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ChatReportEvidence",
            fields=[
                ("status", models.CharField(max_length=24)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("queued_at", models.DateTimeField(blank=True, null=True)),
                ("next_attempt_at", models.DateTimeField(blank=True, null=True)),
                ("waiting_since", models.DateTimeField(blank=True, null=True)),
                ("lease_token", models.UUIDField(blank=True, null=True)),
                ("lease_expires_at", models.DateTimeField(blank=True, null=True)),
                ("output_key", models.CharField(blank=True, max_length=64)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "verdict",
                    models.CharField(
                        choices=[
                            ("pending_av_scan", "Pending av scan"),
                            ("clean", "Clean"),
                            ("infected", "Infected"),
                            ("manifest_mismatch", "Manifest mismatch"),
                            ("missing", "Missing"),
                            ("could_not_check", "Could not check"),
                        ],
                        default="pending_av_scan",
                        max_length=24,
                    ),
                ),
                ("plaintext_sha256", models.CharField(max_length=64)),
                ("size", models.PositiveIntegerField(null=True)),
                ("finished_at", models.DateTimeField(null=True)),
                (
                    "attachment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="messaging.chatattachment"
                    ),
                ),
                (
                    "report",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="evidence",
                        to="messaging.chatsafeguardingreport",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ChatWelcome",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("welcome", models.BinaryField()),
                ("epoch", models.BigIntegerField()),
                ("commit_envelope_id", models.UUIDField()),
                ("commit_envelope_created_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "device",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="messaging.chatdevice"
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="messaging.chatroom"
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
            name="DeviceKeyPackage",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("package", models.BinaryField()),
                ("package_sha256", models.BinaryField()),
                ("is_last_resort", models.BooleanField(default=False)),
                ("uploaded_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("not_after", models.DateTimeField()),
                ("claimed_at", models.DateTimeField(null=True)),
                (
                    "claimed_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "device",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="key_packages",
                        to="messaging.chatdevice",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="EncryptedKeyVault",
            fields=[
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        primary_key=True,
                        related_name="+",
                        serialize=False,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "kdf_profile",
                    models.CharField(
                        choices=[
                            ("recovery_code_hkdf_v1", "Recovery code hkdf v1"),
                            ("argon2id_v1_19mib_t2_p1", "Argon2id v1 19mib t2 p1"),
                        ],
                        max_length=32,
                    ),
                ),
                ("salt", models.BinaryField()),
                ("nonce", models.BinaryField()),
                ("ciphertext", models.BinaryField()),
                ("key_commit_tag", models.BinaryField()),
                ("version", models.PositiveIntegerField(default=1)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("kdf_profile__in", ["argon2id_v1_19mib_t2_p1", "recovery_code_hkdf_v1"])),
                        name="messaging_vault_known_kdf",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.Exact(django.db.models.functions.text.Length("salt"), 32),
                            django.db.models.lookups.Exact(django.db.models.functions.text.Length("nonce"), 12),
                            django.db.models.lookups.Exact(
                                django.db.models.functions.text.Length("key_commit_tag"), 32
                            ),
                            django.db.models.lookups.IntegerGreaterThanOrEqual(
                                django.db.models.functions.text.Length("ciphertext"), 17
                            ),
                            django.db.models.lookups.IntegerLessThanOrEqual(
                                django.db.models.functions.text.Length("ciphertext"), 262144
                            ),
                        ),
                        name="messaging_vault_sizes",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="PendingMemberRemoval",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "reason",
                    models.CharField(
                        choices=[
                            ("left", "Left"),
                            ("removed", "Removed"),
                            ("access_ended", "Access ended"),
                            ("device_revoked", "Device revoked"),
                        ],
                        max_length=16,
                    ),
                ),
                ("opened_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("closed_at", models.DateTimeField(null=True)),
                ("closed_epoch", models.BigIntegerField(null=True)),
                (
                    "device",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="messaging.chatdevice",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="pending_removals",
                        to="messaging.chatroom",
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
            name="SafeguardingChannelPolicy",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                (
                    "minor_channel_policy",
                    models.CharField(
                        choices=[
                            ("guardian_only", "Guardian only"),
                            ("two_adult_franked_e2ee", "Two adult franked e2ee"),
                            ("two_adult_server_audited", "Two adult server audited"),
                        ],
                        max_length=32,
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("proposed", "Proposed"),
                            ("active", "In force"),
                            ("replaced", "Replaced"),
                            ("rejected", "Rejected"),
                        ],
                        default="proposed",
                        max_length=16,
                    ),
                ),
                ("dpia_reference", models.CharField(max_length=120)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("decided_at", models.DateTimeField(null=True)),
                (
                    "decided_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "proposed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SafeguardingReferralRequest",
            fields=[
                ("status", models.CharField(max_length=24)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("queued_at", models.DateTimeField(blank=True, null=True)),
                ("next_attempt_at", models.DateTimeField(blank=True, null=True)),
                ("waiting_since", models.DateTimeField(blank=True, null=True)),
                ("lease_token", models.UUIDField(blank=True, null=True)),
                ("lease_expires_at", models.DateTimeField(blank=True, null=True)),
                ("output_key", models.CharField(blank=True, max_length=64)),
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("recipient", models.CharField(max_length=200)),
                ("takes_unscanned_files", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("decided_at", models.DateTimeField(null=True)),
                (
                    "decided_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "proposed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "report",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="referrals",
                        to="messaging.chatsafeguardingreport",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SafeguardingReferralExport",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("object_key", models.CharField(max_length=64)),
                ("archive_size", models.PositiveBigIntegerField()),
                ("archive_sha256", models.CharField(max_length=64)),
                ("signature", models.BinaryField()),
                ("signing_key", models.CharField(max_length=200)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                (
                    "approved_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "proposed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "report",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="exports",
                        to="messaging.chatsafeguardingreport",
                    ),
                ),
                (
                    "request",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="export",
                        to="messaging.safeguardingreferralrequest",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SafeguardingReferralToken",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("token_hash", models.CharField(max_length=64, unique=True)),
                ("session_key_hash", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("expires_at", models.DateTimeField()),
                ("consumed_at", models.DateTimeField(null=True)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "export",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="tokens",
                        to="messaging.safeguardingreferralexport",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="ChatAttachmentToken",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("token_hash", models.CharField(max_length=64, unique=True)),
                ("session_key_hash", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("expires_at", models.DateTimeField()),
                ("consumed_at", models.DateTimeField(null=True)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "attachment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="+", to="messaging.chatattachment"
                    ),
                ),
            ],
            options={
                "indexes": [models.Index(fields=["expires_at"], name="messaging_token_expiry_idx")],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("expires_at__gt", models.F("created_at")),
                            (
                                "expires_at__lte",
                                django.db.models.expressions.CombinedExpression(
                                    models.F("created_at"), "+", models.Value(datetime.timedelta(seconds=60))
                                ),
                            ),
                        ),
                        name="messaging_token_short_lived",
                    )
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="chatdevice",
            constraint=models.UniqueConstraint(
                condition=models.Q(("revoked_at__isnull", True)),
                fields=("user", "slot"),
                name="messaging_device_slot_free",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatdevice",
            constraint=models.UniqueConstraint(
                fields=("identity_public_key_p256",), name="messaging_device_key_unique"
            ),
        ),
        migrations.AddConstraint(
            model_name="chatdevice",
            constraint=models.UniqueConstraint(fields=("id", "user"), name="messaging_device_id_holder_unique"),
        ),
        migrations.AddConstraint(
            model_name="chatdevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("revoked_at__isnull", False), ("revoked_by__isnull", False), ("slot__isnull", True)),
                    models.Q(
                        ("revoked_at__isnull", True), ("revoked_by__isnull", True), ("slot__gte", 1), ("slot__lte", 5)
                    ),
                    _connector="OR",
                ),
                name="messaging_device_active_has_slot",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatdevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Length("identity_public_key_p256"), 65
                    )
                ),
                name="messaging_device_key_size",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatdevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("passkey_authenticator_data__isnull", True),
                        ("passkey_binding_signature__isnull", True),
                        ("passkey_client_data__isnull", True),
                        ("passkey_credential_id__isnull", True),
                    ),
                    models.Q(
                        ("passkey_authenticator_data__isnull", False),
                        ("passkey_binding_signature__isnull", False),
                        ("passkey_client_data__isnull", False),
                        ("passkey_credential_id__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="messaging_device_passkey_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatdevice",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("cross_signature__isnull", True),
                        ("cross_signed_at__isnull", True),
                        ("cross_signed_by__isnull", True),
                    ),
                    models.Q(
                        ("cross_signature__isnull", False),
                        ("cross_signed_at__isnull", False),
                        ("cross_signed_by__isnull", False),
                        models.Q(("cross_signed_by", models.F("id")), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="messaging_device_vouching_complete",
            ),
        ),
        migrations.AddIndex(
            model_name="chatroom",
            index=models.Index(fields=["scope_type", "scope_id"], name="messaging_room_scope_idx"),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Length("mls_group_id"), 32)
                ),
                name="messaging_room_group_id_size",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "room_kind__in",
                        ["committee", "direct", "graduate_support", "safeguarded_beneficiary", "stakeholder"],
                    )
                ),
                name="messaging_room_known_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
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
                name="messaging_room_known_scope_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("scope_id__isnull", True), ("scope_type", "ORGANIZATION")),
                    models.Q(models.Q(("scope_type", "ORGANIZATION"), _negated=True), ("scope_id__isnull", False)),
                    _connector="OR",
                ),
                name="messaging_room_scope_registered",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(("sensitivity_tier__in", ["restricted", "safeguarding", "standard"])),
                name="messaging_room_known_tier",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("beneficiary__isnull", False),
                        (
                            "room_kind__in",
                            [
                                apps.messaging.domain.chat_rules.RoomKind["GRADUATE_SUPPORT"],
                                apps.messaging.domain.chat_rules.RoomKind["SAFEGUARDED_BENEFICIARY"],
                            ],
                        ),
                        ("scope_id", models.F("beneficiary_id")),
                        ("scope_type", "GRADUATE"),
                    ),
                    models.Q(
                        models.Q(
                            (
                                "room_kind__in",
                                [
                                    apps.messaging.domain.chat_rules.RoomKind["GRADUATE_SUPPORT"],
                                    apps.messaging.domain.chat_rules.RoomKind["SAFEGUARDED_BENEFICIARY"],
                                ],
                            ),
                            _negated=True,
                        ),
                        ("beneficiary__isnull", True),
                    ),
                    _connector="OR",
                ),
                name="messaging_room_names_its_beneficiary",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        models.Q(("room_kind", "committee"), _negated=True),
                        ("scope_type", "COMMITTEE"),
                        _connector="OR",
                    ),
                    models.Q(
                        models.Q(("room_kind", "stakeholder"), _negated=True),
                        ("scope_type", "DONOR_PARTNER"),
                        _connector="OR",
                    ),
                ),
                name="messaging_room_kind_fits_scope",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(("collaboration_link__isnull", True), ("room_kind", "committee"), _connector="OR"),
                name="messaging_room_link_between_committees",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(("sealed_title", ""), ("sealed_title__startswith", "gAAAA"), _connector="OR"),
                name="messaging_room_title_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroom",
            constraint=models.CheckConstraint(
                condition=models.Q(("current_epoch__gte", 0), ("last_room_seq__gte", 0)),
                name="messaging_room_counts_up",
            ),
        ),
        migrations.AddIndex(
            model_name="chatattachment",
            index=models.Index(
                condition=models.Q(("sent_at__isnull", True)), fields=["created_at"], name="messaging_attach_unsent_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="chatattachment",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["awaiting_upload", "removed", "stored", "uploading"])),
                name="messaging_attachment_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatattachment",
            constraint=models.CheckConstraint(
                condition=models.Q(("ciphertext_size__gt", 16), ("ciphertext_size__lte", 16777232)),
                name="messaging_attachment_size",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatattachment",
            constraint=models.CheckConstraint(
                condition=models.Q(("ciphertext_sha256__regex", "^[0-9a-f]{64}$")), name="messaging_attachment_digest"
            ),
        ),
        migrations.AddConstraint(
            model_name="chatattachment",
            constraint=models.CheckConstraint(
                condition=models.Q(("object_key", ""), ("object_key__startswith", "e2ee/"), _connector="OR"),
                name="messaging_attachment_area",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatattachment",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("status", "stored"), _negated=True),
                    models.Q(("stored_at__isnull", False), models.Q(("object_key", ""), _negated=True)),
                    _connector="OR",
                ),
                name="messaging_attachment_stored_exists",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroomdeviceleaf",
            constraint=models.UniqueConstraint(
                condition=models.Q(("removed_epoch__isnull", True)),
                fields=("room", "leaf_index"),
                name="messaging_leaf_place_free",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroomdeviceleaf",
            constraint=models.UniqueConstraint(
                condition=models.Q(("removed_epoch__isnull", True)),
                fields=("room", "device"),
                name="messaging_leaf_device_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroomdeviceleaf",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("removed_epoch__isnull", True), ("removed_epoch__gt", models.F("added_epoch")), _connector="OR"
                ),
                name="messaging_leaf_removed_later",
            ),
        ),
        migrations.AddIndex(
            model_name="chatroomparticipant",
            index=models.Index(
                condition=models.Q(("left_at__isnull", True)), fields=["user"], name="messaging_member_rooms_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroomparticipant",
            constraint=models.UniqueConstraint(
                condition=models.Q(("left_at__isnull", True)),
                fields=("room", "user"),
                name="messaging_participant_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroomparticipant",
            constraint=models.CheckConstraint(
                condition=models.Q(("capacity__in", ["beneficiary", "guardian", "member", "supervisor"])),
                name="messaging_participant_capacity",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatroomparticipant",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("via_scope_id__isnull", True), ("via_scope_type", "ORGANIZATION")),
                    models.Q(
                        models.Q(("via_scope_type", "ORGANIZATION"), _negated=True), ("via_scope_id__isnull", False)
                    ),
                    _connector="OR",
                ),
                name="messaging_participant_scope_registered",
            ),
        ),
        migrations.AddIndex(
            model_name="chatsafeguardingreport",
            index=models.Index(fields=["-created_at", "-id"], name="messaging_report_newest_idx"),
        ),
        migrations.AddIndex(
            model_name="chatsafeguardingreport",
            index=models.Index(
                fields=["reported_envelope_id", "reported_envelope_created_at"], name="messaging_report_envelope_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="chatsafeguardingreport",
            constraint=models.CheckConstraint(
                condition=models.Q(("status__in", ["closed", "open", "under_review"])),
                name="messaging_report_known_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatsafeguardingreport",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("franking_verified", True),
                        ("kind", "message"),
                        ("reported_envelope_created_at__isnull", False),
                        ("reported_envelope_id__isnull", False),
                        ("reported_sender__isnull", False),
                        ("room__isnull", False),
                        models.Q(("sealed_transcript", ""), _negated=True),
                    ),
                    models.Q(
                        ("franking_verified", False),
                        ("kind", "narrative_only"),
                        ("reported_envelope_created_at__isnull", True),
                        ("reported_envelope_id__isnull", True),
                        models.Q(("sealed_notes", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="messaging_report_proof_fits_kind",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatsafeguardingreport",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("sealed_transcript", ""), ("sealed_transcript__startswith", "gAAAA"), _connector="OR"),
                    models.Q(("sealed_notes", ""), ("sealed_notes__startswith", "gAAAA"), _connector="OR"),
                    models.Q(("sealed_outcome", ""), ("sealed_outcome__startswith", "gAAAA"), _connector="OR"),
                ),
                name="messaging_report_text_sealed",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatsafeguardingreport",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("status", "closed"),
                        ("closed_at__isnull", False),
                        models.Q(("sealed_outcome", ""), _negated=True),
                    ),
                    models.Q(
                        models.Q(("status", "closed"), _negated=True),
                        ("closed_at__isnull", True),
                        ("sealed_outcome", ""),
                    ),
                    _connector="OR",
                ),
                name="messaging_report_outcome_recorded",
            ),
        ),
        migrations.AddIndex(
            model_name="chatreportevidence",
            index=models.Index(fields=["status", "next_attempt_at"], name="messaging_evidence_queue_idx"),
        ),
        migrations.AddConstraint(
            model_name="chatreportevidence",
            constraint=models.UniqueConstraint(fields=("report", "attachment"), name="messaging_evidence_once"),
        ),
        migrations.AddConstraint(
            model_name="chatreportevidence",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "verdict__in",
                        ["clean", "could_not_check", "infected", "manifest_mismatch", "missing", "pending_av_scan"],
                    )
                ),
                name="messaging_evidence_known_verdict",
            ),
        ),
        migrations.AddConstraint(
            model_name="chatreportevidence",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("output_key", ""), ("output_key__startswith", "safeguarding_evidence/"), _connector="OR"
                ),
                name="messaging_evidence_area",
            ),
        ),
        migrations.AddIndex(
            model_name="chatwelcome",
            index=models.Index(
                fields=["commit_envelope_id", "commit_envelope_created_at"], name="messaging_welcome_envelope_idx"
            ),
        ),
        migrations.AddConstraint(
            model_name="chatwelcome",
            constraint=models.UniqueConstraint(fields=("room", "device", "epoch"), name="messaging_welcome_once"),
        ),
        migrations.AddConstraint(
            model_name="chatwelcome",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.IntegerGreaterThanOrEqual(
                        django.db.models.functions.text.Length("welcome"), 64
                    ),
                    django.db.models.lookups.IntegerLessThanOrEqual(
                        django.db.models.functions.text.Length("welcome"), 524288
                    ),
                ),
                name="messaging_welcome_size",
            ),
        ),
        migrations.AddIndex(
            model_name="devicekeypackage",
            index=models.Index(
                condition=models.Q(("claimed_at__isnull", True)),
                fields=["device", "uploaded_at"],
                name="messaging_keypackage_free",
            ),
        ),
        migrations.AddConstraint(
            model_name="devicekeypackage",
            constraint=models.UniqueConstraint(fields=("package_sha256",), name="messaging_keypackage_once"),
        ),
        migrations.AddConstraint(
            model_name="devicekeypackage",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_last_resort", True)),
                fields=("device",),
                name="messaging_keypackage_one_last_resort",
            ),
        ),
        migrations.AddConstraint(
            model_name="devicekeypackage",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("not_after__gt", models.F("uploaded_at")),
                    (
                        "not_after__lte",
                        django.db.models.expressions.CombinedExpression(
                            models.F("uploaded_at"), "+", models.Value(datetime.timedelta(days=30))
                        ),
                    ),
                ),
                name="messaging_keypackage_short_lived",
            ),
        ),
        migrations.AddConstraint(
            model_name="devicekeypackage",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("claimed_at__isnull", True), ("claimed_by__isnull", True)),
                    models.Q(("claimed_at__isnull", False), ("claimed_by__isnull", False), ("is_last_resort", False)),
                    _connector="OR",
                ),
                name="messaging_keypackage_claim_complete",
            ),
        ),
        migrations.AddConstraint(
            model_name="pendingmemberremoval",
            constraint=models.UniqueConstraint(
                condition=models.Q(("closed_at__isnull", True), ("device__isnull", True)),
                fields=("room", "user"),
                name="messaging_removal_person_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="pendingmemberremoval",
            constraint=models.UniqueConstraint(
                condition=models.Q(("closed_at__isnull", True), ("device__isnull", False)),
                fields=("room", "device"),
                name="messaging_removal_device_once",
            ),
        ),
        migrations.AddConstraint(
            model_name="pendingmemberremoval",
            constraint=models.CheckConstraint(
                condition=models.Q(("reason__in", ["access_ended", "device_revoked", "left", "removed"])),
                name="messaging_removal_known_reason",
            ),
        ),
        migrations.AddConstraint(
            model_name="pendingmemberremoval",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("closed_at__isnull", True), ("closed_epoch__isnull", True)),
                    models.Q(("closed_at__isnull", False), ("closed_epoch__isnull", False)),
                    _connector="OR",
                ),
                name="messaging_removal_closed_by_epoch",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingchannelpolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "minor_channel_policy__in",
                        ["guardian_only", "two_adult_franked_e2ee", "two_adult_server_audited"],
                    )
                ),
                name="messaging_policy_known_choice",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingchannelpolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(
                        django.db.models.functions.text.Trim("dpia_reference"), models.Value("")
                    ),
                    _negated=True,
                ),
                name="messaging_policy_names_assessment",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingchannelpolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("decided_at__isnull", True), ("decided_by__isnull", True), ("status", "proposed")),
                    models.Q(
                        ("decided_at__isnull", False),
                        ("decided_by__isnull", False),
                        models.Q(("status", "proposed"), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="messaging_policy_decision_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingchannelpolicy",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status", "rejected"),
                    ("decided_by__isnull", True),
                    models.Q(("decided_by", models.F("proposed_by")), _negated=True),
                    _connector="OR",
                ),
                name="messaging_policy_two_people",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingchannelpolicy",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "active")), fields=("status",), name="messaging_policy_one_in_force"
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingchannelpolicy",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "proposed")), fields=("status",), name="messaging_policy_one_proposal"
            ),
        ),
        migrations.AddIndex(
            model_name="safeguardingreferralrequest",
            index=models.Index(fields=["status", "next_attempt_at"], name="messaging_referral_queue_idx"),
        ),
        migrations.AddConstraint(
            model_name="safeguardingreferralrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    django.db.models.lookups.Exact(django.db.models.functions.text.Trim("recipient"), models.Value("")),
                    _negated=True,
                ),
                name="messaging_referral_names_recipient",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingreferralrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("decided_by__isnull", True), ("status", "proposed")),
                    models.Q(
                        models.Q(("status", "proposed"), _negated=True),
                        ("decided_at__isnull", False),
                        ("decided_by__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="messaging_referral_decision_recorded",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingreferralrequest",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("status", "rejected"),
                    ("decided_by__isnull", True),
                    models.Q(("decided_by", models.F("proposed_by")), _negated=True),
                    _connector="OR",
                ),
                name="messaging_referral_two_people",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingreferralrequest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "proposed")), fields=("report",), name="messaging_referral_one_proposal"
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingreferralexport",
            constraint=models.CheckConstraint(
                condition=models.Q(("approved_by", models.F("proposed_by")), _negated=True),
                name="messaging_export_two_people",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingreferralexport",
            constraint=models.CheckConstraint(
                condition=models.Q(("object_key__startswith", "safeguarding_evidence/")), name="messaging_export_area"
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingreferraltoken",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("expires_at__gt", models.F("created_at")),
                    (
                        "expires_at__lte",
                        django.db.models.expressions.CombinedExpression(
                            models.F("created_at"), "+", models.Value(datetime.timedelta(seconds=60))
                        ),
                    ),
                ),
                name="messaging_referraltoken_short_lived",
            ),
        ),
        migrations.AddConstraint(
            model_name="safeguardingreferraltoken",
            constraint=models.UniqueConstraint(
                condition=models.Q(("consumed_at__isnull", False)),
                fields=("export",),
                name="messaging_referraltoken_used_once",
            ),
        ),
        SplitByMonth(
            [
                migrations.CreateModel(
                    name="ChatEnvelope",
                    fields=[
                        (
                            "pk",
                            models.CompositePrimaryKey(
                                "id", "server_created_at", blank=True, editable=False, primary_key=True, serialize=False
                            ),
                        ),
                        ("id", models.UUIDField()),
                        ("server_created_at", models.DateTimeField()),
                        ("room_seq", models.BigIntegerField()),
                        (
                            "kind",
                            models.CharField(
                                choices=[("commit", "Commit"), ("application", "Application")], max_length=16
                            ),
                        ),
                        ("epoch", models.BigIntegerField()),
                        ("committed_epoch", models.BigIntegerField(null=True)),
                        ("mls_wire_bytes", models.BinaryField()),
                        ("linked_attachment_ids", apps.messaging.db.fields.UuidListField(default=list)),
                        ("franking_commitment", models.BinaryField(null=True)),
                        ("server_franking_key_id", models.SmallIntegerField(null=True)),
                        ("server_franking_tag", models.BinaryField(null=True)),
                        (
                            "sender_device",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT, related_name="+", to="messaging.chatdevice"
                            ),
                        ),
                        (
                            "sender_user",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="+",
                                to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "room",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.PROTECT,
                                related_name="envelopes",
                                to="messaging.chatroom",
                            ),
                        ),
                    ],
                ),
                migrations.AddConstraint(
                    model_name="chatenvelope",
                    constraint=models.UniqueConstraint(
                        fields=("room", "room_seq", "server_created_at"), name="messaging_envelope_seq"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="chatenvelope",
                    constraint=models.UniqueConstraint(
                        fields=("room", "committed_epoch", "server_created_at"), name="messaging_envelope_epoch"
                    ),
                ),
                migrations.AddConstraint(
                    model_name="chatenvelope",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            django.db.models.lookups.IntegerGreaterThanOrEqual(
                                django.db.models.functions.text.Length("mls_wire_bytes"), 64
                            ),
                            django.db.models.lookups.IntegerLessThanOrEqual(
                                django.db.models.functions.text.Length("mls_wire_bytes"), 262144
                            ),
                        ),
                        name="messaging_envelope_wire_size",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="chatenvelope",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("committed_epoch__isnull", True),
                                ("franking_commitment__isnull", False),
                                ("kind", "application"),
                                ("server_franking_key_id__isnull", False),
                                ("server_franking_tag__isnull", False),
                            ),
                            models.Q(
                                (
                                    "committed_epoch",
                                    django.db.models.expressions.CombinedExpression(
                                        models.F("epoch"), "+", models.Value(1)
                                    ),
                                ),
                                ("franking_commitment__isnull", True),
                                ("kind", "commit"),
                                ("server_franking_key_id__isnull", True),
                                ("server_franking_tag__isnull", True),
                            ),
                            _connector="OR",
                        ),
                        name="messaging_envelope_fits_its_kind",
                    ),
                ),
                migrations.AddConstraint(
                    model_name="chatenvelope",
                    constraint=models.CheckConstraint(
                        condition=models.Q(
                            models.Q(
                                ("franking_commitment__isnull", True),
                                django.db.models.lookups.Exact(
                                    django.db.models.functions.text.Length("franking_commitment"), 32
                                ),
                                _connector="OR",
                            ),
                            models.Q(
                                ("server_franking_tag__isnull", True),
                                django.db.models.lookups.Exact(
                                    django.db.models.functions.text.Length("server_franking_tag"), 32
                                ),
                                _connector="OR",
                            ),
                        ),
                        name="messaging_envelope_franking_size",
                    ),
                ),
            ]
        ),
    ]
