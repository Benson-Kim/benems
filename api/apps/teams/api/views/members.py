from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.api.compose import reads, respond_versioned, writes
from apps.platform.http.etag import if_match
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.teams.api import schemas as s
from apps.teams.api.presenters import member_response
from apps.teams.models import TeamMember
from apps.teams.selectors import members as selectors
from apps.teams.services import members


def _guard_profiles(user: AppUser, shown: list[TeamMember]) -> None:
    if shown:
        guard_sensitive_read(actor_id=user.pk, resource_type="team_member", record_ids=[item.pk for item in shown])


@reads(
    EndpointSpec(
        "listTeamMembers", "Team profiles, by name.", "team", s.TeamMemberListResponse, query=s.TeamMemberQuery
    ),
    Action.TEAM_MANAGE,
)
def list_members(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.TeamMemberQuery)
    user = current_user(request)
    page = selectors.list_members(user, cursor=query.cursor, limit=query.limit, archived=query.archived)
    _guard_profiles(user, page.items)
    return respond(
        s.TeamMemberListResponse(items=[member_response(item) for item in page.items], next_cursor=page.next_cursor)
    )


@writes(
    EndpointSpec(
        "createTeamMember",
        "Add a team profile. Link a sign-in account to it separately.",
        "team",
        s.TeamMemberResponse,
        status=201,
        request=s.TeamMemberCreate,
    ),
    Action.TEAM_MANAGE,
    find=selectors.get_member,
)
def create_member(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.TeamMemberCreate)
    draft = members.MemberDraft(name=body.name, active_until=body.active_until)
    member = members.create_member(current_user(request), draft)
    return respond_versioned(member_response(member), member.version, status=201)


@reads(
    EndpointSpec("getTeamMember", "One team profile.", "team", s.TeamMemberResponse, errors=(404,)),
    Action.TEAM_MANAGE,
    etag=True,
)
def get_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    user = current_user(request)
    member = selectors.get_member(user, member_id)
    _guard_profiles(user, [member])
    return respond_versioned(member_response(member), member.version)


@writes(
    EndpointSpec(
        "updateTeamMember",
        "Change a team profile.",
        "team",
        s.TeamMemberResponse,
        request=s.TeamMemberUpdate,
        errors=(404,),
    ),
    Action.TEAM_MANAGE,
    find=selectors.get_member,
    if_match=True,
)
def update_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TeamMemberUpdate)
    member = members.update_member(current_user(request), member_id, body.changes(), if_match(request))
    return respond_versioned(member_response(member), member.version)


@writes(
    EndpointSpec(
        "linkTeamMemberAccount",
        "Link a sign-in account to a profile, or remove it. Refused once other records name the linked person.",
        "team",
        s.TeamMemberResponse,
        request=s.TeamMemberAccount,
        errors=(404,),
    ),
    Action.TEAM_LINK_ACCOUNT,
    find=selectors.get_member,
    if_match=True,
    step_up=True,
)
def link_account(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TeamMemberAccount)
    member = members.link_account(current_user(request), member_id, body.user_id, if_match(request))
    return respond_versioned(member_response(member), member.version)


@writes(
    EndpointSpec(
        "deleteTeamMember",
        "Permanently delete an archived profile that no other record names.",
        "team",
        None,
        status=204,
        errors=(404, 409),
    ),
    Action.TEAM_DELETE,
    if_match=True,
    step_up=True,
)
def delete_member(request: HttpRequest, member_id: uuid.UUID) -> HttpResponse:
    members.delete_member(current_user(request), member_id, if_match(request))
    return HttpResponse(status=204)


@writes(
    EndpointSpec(
        "archiveTeamMember",
        "Archive a profile. The person's sign-in account is not changed.",
        "team",
        s.TeamMemberResponse,
        request=s.ArchiveRequest,
        errors=(404,),
    ),
    Action.TEAM_MANAGE,
    find=selectors.get_member,
    if_match=True,
)
def archive_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ArchiveRequest)
    member = members.archive_member(current_user(request), member_id, body.reason, if_match(request))
    return respond_versioned(member_response(member), member.version)


@writes(
    EndpointSpec(
        "restoreTeamMember",
        "Restore an archived profile.",
        "team",
        s.TeamMemberResponse,
        request=EmptyRequest,
        errors=(404,),
    ),
    Action.TEAM_MANAGE,
    find=selectors.get_member,
    if_match=True,
)
def restore_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    member = members.restore_member(current_user(request), member_id, if_match(request))
    return respond_versioned(member_response(member), member.version)
