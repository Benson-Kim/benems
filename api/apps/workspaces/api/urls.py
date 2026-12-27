from __future__ import annotations

from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route
from apps.workspaces.api.views import collaborations, committees, coordination, governance

_ONE = "workspaces/{workspace_id}"
_MOTION = f"{_ONE}/motions/{{motion_id}}"
_LINK = "collaboration-links/{link_id}"

ROUTES: tuple[Route, ...] = (
    route("workspaces/mine", "own-workspaces", GET=committees.list_own),
    route("workspaces", "workspaces", GET=committees.list_workspaces, POST=committees.create_workspace),
    route(_ONE, "workspace", GET=committees.get_workspace),
    route(f"{_ONE}/archive", "workspace-archive", POST=committees.archive_workspace),
    route(f"{_ONE}/members", "workspace-members", GET=committees.list_members, POST=committees.appoint_member),
    route(f"{_ONE}/members/{{membership_id}}/remove", "workspace-member-remove", POST=committees.remove_member),
    route(f"{_ONE}/recusals", "workspace-recusals", POST=governance.record_recusal),
    route(f"{_ONE}/motions", "workspace-motions", GET=governance.list_motions, POST=governance.create_motion),
    route(_MOTION, "workspace-motion", GET=governance.get_motion),
    route(f"{_MOTION}/votes", "workspace-motion-votes", POST=governance.vote),
    route(f"{_MOTION}/finalize", "workspace-motion-finalize", POST=governance.finalize),
    route(f"{_ONE}/guests", "workspace-guests", GET=collaborations.list_pins, POST=collaborations.create_pin),
    route(f"{_ONE}/guests/{{pin_id}}/revoke", "workspace-guest-revoke", POST=collaborations.revoke_pin),
    route("pinned-records", "pinned-records", GET=collaborations.list_pinned_records),
    route(
        "collaboration-links", "collaboration-links", GET=collaborations.list_links, POST=collaborations.propose_link
    ),
    route(_LINK, "collaboration-link", GET=collaborations.get_link),
    route(f"{_LINK}/approve-source", "collaboration-link-approve", POST=collaborations.approve_source),
    route(f"{_LINK}/accept-target", "collaboration-link-accept", POST=collaborations.accept_target),
    route(f"{_LINK}/revoke", "collaboration-link-revoke", POST=collaborations.revoke_link),
    route("coordination/schools", "coordination-schools", GET=coordination.list_schools),
    route(
        "coordination/schools/{school_id}/windows",
        "school-windows",
        GET=coordination.list_windows,
        POST=coordination.plan_window,
    ),
    route(
        "coordination/windows/{window_id}",
        "school-window",
        GET=coordination.get_window,
        PATCH=coordination.update_window,
    ),
    route("coordination/contacts", "beneficiary-contacts", POST=coordination.record_contacts),
    route("coordination/beneficiaries/check-load", "beneficiary-load", POST=coordination.check_load),
)
