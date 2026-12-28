from __future__ import annotations

from apps.calls.api import views
from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route

ROUTES: tuple[Route, ...] = (
    route("calls", "calls", GET=views.list_calls, POST=views.create_call),
    route("calls/{call_id}", "call", GET=views.read_call, PATCH=views.change_call),
    route("calls/{call_id}/start", "call-start", POST=views.start_call),
    route("calls/{call_id}/join", "call-join", POST=views.join_call),
    route("calls/{call_id}/join-token", "call-join-token", POST=views.create_token),
    route("calls/{call_id}/leave", "call-leave", POST=views.leave_call),
    route("calls/{call_id}/end", "call-end", POST=views.end_call),
    route("calls/{call_id}/hand", "call-hand", POST=views.raise_hand),
    route("calls/{call_id}/mute-all", "call-mute-all", POST=views.mute_all),
    route("calls/{call_id}/participants/{participant_id}", "call-participant", PATCH=views.change_participant),
    route("calls/{call_id}/participants/{participant_id}/admit", "call-participant-admit", POST=views.admit),
    route("calls/{call_id}/participants/{participant_id}/kick", "call-participant-kick", POST=views.kick),
    route("calls/{call_id}/recording/officers", "call-recording-officers", POST=views.agree_to_recording),
    route("calls/{call_id}/recording/consents", "call-recording-consents", POST=views.answer_recording),
)
