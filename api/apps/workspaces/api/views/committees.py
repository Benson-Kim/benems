from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, require_authenticated
from apps.identity.api.endpoints import ArchiveRequest, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import Role, SensitivityTier
from apps.identity.http.compartment import bootstrap_self_only
from apps.platform.http.etag import if_match
from apps.workspaces.api import schemas as s
from apps.workspaces.domain.offices import GovernanceKind, Office
from apps.workspaces.models import CommitteeWorkspace
from apps.workspaces.services import committees, memberships

TAG = "workspaces"


def _workspace(row: CommitteeWorkspace) -> s.WorkspaceResponse:
    return s.WorkspaceResponse(
        id=row.id,
        version=row.version,
        code=row.code,
        slug=row.slug,
        name=row.name,
        governance_kind=GovernanceKind(row.governance_kind),
        parent_workspace_id=row.parent_workspace_id,
        charter_summary=row.charter_summary,
        quorum_count=row.quorum_count,
        requires_dual_control_finance=row.requires_dual_control_finance,
        is_safeguarding_compartment=row.is_safeguarding_compartment,
        default_sensitivity_tier=SensitivityTier(row.default_sensitivity_tier),
        mandate_valid_until=row.mandate_valid_until,
        archived_at=row.archived_at,
        archive_reason=row.archive_reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _respond(row: CommitteeWorkspace, status: int = 200) -> JsonResponse:
    return versioned_response(_workspace(row), row.version, status)


def _read(request: HttpRequest, workspace_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _respond(committees.get_workspace(current_user(request), workspace_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "listOwnWorkspaces",
        "The committees you can open, with the access to choose for each. Needs no chosen access.",
        TAG,
        s.OwnWorkspaceList,
    )
)
@bootstrap_self_only
@require_authenticated
def list_own(request: HttpRequest) -> JsonResponse:
    found = committees.own_workspaces(current_user(request), now=timezone.now())
    return respond(
        s.OwnWorkspaceList(
            items=[
                s.OwnWorkspaceResponse(
                    grant_id=item.grant.pk,
                    role=Role(item.grant.role),
                    workspace_id=item.workspace.pk,
                    code=item.workspace.code,
                    slug=item.workspace.slug,
                    name=item.workspace.name,
                    governance_kind=GovernanceKind(item.workspace.governance_kind),
                    is_safeguarding_compartment=item.workspace.is_safeguarding_compartment,
                    office=Office(item.seat.office) if item.seat else None,
                    voting_member=item.seat is not None and item.seat.voting_member,
                    is_guest=item.grant.is_resource_pinned,
                    valid_until=item.grant.valid_until,
                    archived_at=item.workspace.archived_at,
                )
                for item in found
            ]
        )
    )


@reads(
    Action.WORKSPACE_VIEW,
    EndpointSpec(
        "listWorkspaces", "Committees you may know of, by name.", TAG, s.WorkspacePage, query=s.WorkspaceQuery
    ),
    sensitive=False,
)
def list_workspaces(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.WorkspaceQuery)
    page = committees.list_workspaces(current_user(request), cursor=query.cursor, limit=query.limit, now=timezone.now())
    return respond(s.WorkspacePage(items=[_workspace(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.WORKSPACE_CREATE,
    EndpointSpec(
        "createWorkspace",
        "Set up a committee. Nobody sits on it yet, not even you.",
        TAG,
        s.WorkspaceResponse,
        status=201,
        request=s.WorkspaceCreate,
        errors=(404, 409),
    ),
    recall=_read,
    step_up=True,
)
def create_workspace(request: HttpRequest) -> JsonResponse:
    details = committees.WorkspaceDetails(**dict(parse_body(request, s.WorkspaceCreate)))
    return _respond(committees.create_workspace(current_user(request), details, now=timezone.now()), 201)


@reads(
    Action.WORKSPACE_VIEW,
    EndpointSpec("getWorkspace", "One committee and its charter.", TAG, s.WorkspaceResponse, errors=(404,)),
    etag=True,
    sensitive=False,
)
def get_workspace(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    return _read(request, workspace_id)


@writes(
    Action.WORKSPACE_CREATE,
    EndpointSpec(
        "archiveWorkspace",
        "Close a committee. Its records stay readable and nothing in it can change.",
        TAG,
        s.WorkspaceResponse,
        request=ArchiveRequest,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def archive_workspace(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    row = committees.archive_workspace(
        current_user(request), workspace_id, reason, expected=if_match(request), now=timezone.now()
    )
    return _respond(row)


def _member(seat: memberships.Seat) -> s.MemberResponse:
    row = seat.membership
    return s.MemberResponse(
        id=row.id,
        workspace_id=row.workspace_id,
        user_id=row.user_id,
        name=seat.name,
        office=Office(row.office),
        role=Role(row.role_grant.role),
        voting_member=row.voting_member,
        valid_until=row.role_grant.valid_until,
        created_at=row.created_at,
        ended_at=row.ended_at,
    )


def _read_member(request: HttpRequest, seat_id: uuid.UUID, /, workspace_id: uuid.UUID, **_: object) -> JsonResponse:
    seat = memberships.get_seat(current_user(request), workspace_id, seat_id, now=timezone.now())
    return respond(_member(seat))


@reads(
    Action.WORKSPACE_VIEW,
    EndpointSpec(
        "listWorkspaceMembers",
        "Who sits on a committee now, and how many others can open it.",
        TAG,
        s.RosterResponse,
        errors=(404,),
    ),
)
def list_members(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    roster = memberships.list_members(current_user(request), workspace_id, now=timezone.now())
    return respond(
        s.RosterResponse(items=[_member(seat) for seat in roster.seats], others_with_access=roster.others_with_access)
    )


@writes(
    Action.WORKSPACE_APPOINT,
    EndpointSpec(
        "appointWorkspaceMember",
        "Give someone a seat and the access that comes with it. The chair can fill every seat but their own.",
        TAG,
        s.MemberResponse,
        status=201,
        request=s.MemberAppoint,
        errors=(404, 409),
    ),
    recall=_read_member,
    step_up=True,
)
def appoint_member(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    wanted = memberships.Appointment(**dict(parse_body(request, s.MemberAppoint)))
    seat = memberships.appoint(current_user(request), workspace_id, wanted, now=timezone.now())
    return respond(_member(seat), status=201)


@writes(
    Action.WORKSPACE_APPOINT,
    EndpointSpec(
        "removeWorkspaceMember",
        "End a seat and the access that came with it, and sign the person out.",
        TAG,
        s.MemberResponse,
        request=s.MemberRemove,
        errors=(404, 409),
    ),
    recall=_read_member,
    step_up=True,
)
def remove_member(request: HttpRequest, workspace_id: uuid.UUID, membership_id: uuid.UUID) -> JsonResponse:
    note = parse_body(request, s.MemberRemove).note
    seat = memberships.remove(current_user(request), workspace_id, membership_id, note, now=timezone.now())
    return respond(_member(seat))
