from __future__ import annotations

from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route
from apps.messaging.api import chat_views as chat
from apps.messaging.api import views

ROUTES: tuple[Route, ...] = (
    route("threads", "threads", GET=views.list_threads, POST=views.open_thread),
    route("threads/{thread_id}", "thread", GET=views.read_thread),
    route("threads/{thread_id}/messages", "thread-messages", POST=views.reply),
    route("me/threads", "own-threads", GET=views.list_own_threads, POST=views.open_own_thread),
    route("me/threads/{thread_id}", "own-thread", GET=views.read_own_thread, PATCH=views.change_own_inbox),
    route("me/threads/{thread_id}/messages", "own-thread-messages", POST=views.post_in_own_thread),
    route("chat/devices", "chat-devices", GET=chat.list_devices, POST=chat.create_device),
    route("chat/devices/{device_id}/confirm", "chat-device-confirm", POST=chat.confirm_device),
    route("chat/devices/{device_id}/revoke", "chat-device-revoke", POST=chat.revoke_device),
    route("chat/devices/{device_id}/key-packages", "chat-key-packages", POST=chat.add_key_packages),
    route("chat/devices/{device_id}/welcomes", "chat-welcomes", GET=chat.list_welcomes),
    route("chat/devices/{device_id}/welcomes/{welcome_id}", "chat-welcome", DELETE=chat.delete_welcome),
    route("chat/key-log", "chat-key-log", GET=chat.list_key_log),
    route("chat/people", "chat-people", GET=chat.list_people),
    route("chat/custodians", "chat-custodians", GET=chat.list_custodians),
    route("chat/rooms", "chat-rooms", GET=chat.list_rooms, POST=chat.create_room),
    route("chat/rooms/{room_id}", "chat-room", GET=chat.read_room, PATCH=chat.rename_room),
    route("chat/rooms/{room_id}/group-info", "chat-group-info", GET=chat.read_group_info),
    route("chat/rooms/{room_id}/participants", "chat-participants", POST=chat.add_participant),
    route("chat/rooms/{room_id}/participants/{user_id}", "chat-participant", DELETE=chat.remove_participant),
    route("chat/rooms/{room_id}/key-packages", "chat-key-claims", POST=chat.claim_keys),
    route("chat/rooms/{room_id}/envelopes", "chat-envelopes", GET=chat.list_envelopes),
    route("chat/rooms/{room_id}/messages", "chat-messages", POST=chat.send_message),
    route("chat/rooms/{room_id}/commits", "chat-commits", POST=chat.send_commit),
    route("chat/rooms/{room_id}/read", "chat-read", POST=chat.mark_read),
    route("chat/rooms/{room_id}/attachments", "chat-attachments", POST=chat.create_attachment),
    route("chat/attachments/{attachment_id}/bytes", "chat-attachment-bytes", PUT=chat.upload_attachment),
    route("chat/attachments/{attachment_id}/tokens", "chat-attachment-tokens", POST=chat.create_attachment_token),
    route("chat/attachments/{attachment_id}/download", "chat-attachment-download", POST=chat.download_attachment),
    route("chat/key-backup", "chat-key-backup", GET=chat.read_vault, PUT=chat.store_vault, DELETE=chat.delete_vault),
    route("chat/reports", "chat-reports", GET=chat.list_reports, POST=chat.create_report),
    route("chat/reports/{report_id}", "chat-report", GET=chat.read_report, PATCH=chat.move_report),
    route(
        "chat/reports/{report_id}/files/{evidence_id}/download", "chat-evidence-download", POST=chat.download_evidence
    ),
    route("chat/reports/{report_id}/referrals", "chat-referrals", GET=chat.list_referrals, POST=chat.create_referral),
    route("chat/referrals/{referral_id}/decision", "chat-referral-decision", POST=chat.decide_referral),
    route("chat/referrals/{referral_id}/tokens", "chat-referral-tokens", POST=chat.create_referral_token),
    route("chat/referrals/{referral_id}/download", "chat-referral-download", POST=chat.download_referral),
    route("chat/channel-policies", "chat-channel-policies", GET=chat.list_policies, POST=chat.propose_policy),
    route("chat/channel-policies/{policy_id}/decision", "chat-channel-policy-decision", POST=chat.decide_policy),
)
