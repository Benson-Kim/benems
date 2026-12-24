from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import (
    ArchiveRequest,
    disclose,
    in_actor_transaction,
    reads,
    versioned_response,
    writes,
)
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.teams.api import schemas as s
from apps.teams.api.presenters import member_response
from apps.teams.selectors import members as selectors
from apps.teams.services import members


@in_actor_transaction
def _read_member(request: HttpRequest, member_id: uuid.UUID, /, **_: object) -> JsonResponse:
    member = selectors.get_member(current_user(request), member_id)
    disclose(request, "team_member", [member.pk])
    return versioned_response(member_response(member), member.version)


@reads(
    Action.TEAM_MANAGE,
    EndpointSpec(
        "listTeamMembers", "Team profiles, by name.", "team", s.TeamMemberListResponse, query=s.TeamMemberQuery
    ),
)
@in_actor_transaction
def list_members(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.TeamMemberQuery)
    page = selectors.list_members(
        current_user(request), cursor=query.cursor, limit=query.limit, archived=query.archived
    )
    disclose(request, "team_member", [item.pk for item in page.items])
    return respond(
        s.TeamMemberListResponse(items=[member_response(item) for item in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.TEAM_MANAGE,
    EndpointSpec(
        "createTeamMember",
        "Add a team profile. Link a sign-in account to it separately.",
        "team",
        s.TeamMemberResponse,
        status=201,
        request=s.TeamMemberCreate,
    ),
    recall=_read_member,
)
def create_member(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.TeamMemberCreate)
    draft = members.MemberDraft(name=body.name, active_until=body.active_until)
    member = members.create_member(current_user(request), draft)
    return versioned_response(member_response(member), member.version, status=201)


@reads(
    Action.TEAM_MANAGE,
    EndpointSpec("getTeamMember", "One team profile.", "team", s.TeamMemberResponse, errors=(404,)),
    etag=True,
)
def get_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    return _read_member(request, member_id)


@writes(
    Action.TEAM_MANAGE,
    EndpointSpec(
        "updateTeamMember",
        "Change a team profile.",
        "team",
        s.TeamMemberResponse,
        request=s.TeamMemberUpdate,
        errors=(404,),
    ),
    recall=_read_member,
    versioned=True,
)
def update_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TeamMemberUpdate)
    member = members.update_member(current_user(request), member_id, body.sent(), if_match(request))
    return versioned_response(member_response(member), member.version)


@writes(
    Action.TEAM_LINK_ACCOUNT,
    EndpointSpec(
        "linkTeamMemberAccount",
        "Link a sign-in account to a profile, or remove it. Refused once other records name the linked person.",
        "team",
        s.TeamMemberResponse,
        request=s.TeamMemberAccount,
        errors=(404,),
    ),
    recall=_read_member,
    versioned=True,
    step_up=True,
)
def link_account(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TeamMemberAccount)
    member = members.link_account(current_user(request), member_id, body.user_id, if_match(request))
    return versioned_response(member_response(member), member.version)


@writes(
    Action.TEAM_DELETE,
    EndpointSpec(
        "deleteTeamMember",
        "Permanently delete an archived profile that no other record names.",
        "team",
        None,
        status=204,
        errors=(404, 409),
    ),
    versioned=True,
    step_up=True,
    sensitive=False,
)
def delete_member(request: HttpRequest, member_id: uuid.UUID) -> HttpResponse:
    members.delete_member(current_user(request), member_id, if_match(request))
    return HttpResponse(status=204)


@writes(
    Action.TEAM_MANAGE,
    EndpointSpec(
        "archiveTeamMember",
        "Archive a profile. The person's sign-in account is not changed.",
        "team",
        s.TeamMemberResponse,
        request=ArchiveRequest,
        errors=(404,),
    ),
    recall=_read_member,
    versioned=True,
)
def archive_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, ArchiveRequest)
    member = members.archive_member(current_user(request), member_id, body.reason, if_match(request))
    return versioned_response(member_response(member), member.version)


@writes(
    Action.TEAM_MANAGE,
    EndpointSpec(
        "restoreTeamMember",
        "Restore an archived profile.",
        "team",
        s.TeamMemberResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    recall=_read_member,
    versioned=True,
)
def restore_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    member = members.restore_member(current_user(request), member_id, if_match(request))
    return versioned_response(member_response(member), member.version)
