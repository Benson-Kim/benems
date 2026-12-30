from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import (
    current_user,
    idempotent_endpoint,
    require_authenticated,
    require_policy,
    require_step_up_mfa,
)
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.identity.http.compartment import own_account_only
from apps.platform.http.etag import if_match, require_if_match, sends_etag, with_etag
from apps.teams.api import presenters
from apps.teams.api.common import (
    TAG,
    deletion_replay,
    privileged_writes,
    team_reads,
    team_writes,
)
from apps.teams.api.schemas import members as s
from apps.teams.services import members, queries
from apps.teams.services.queries import MemberView


def _receipt(view: MemberView, status: int = 200) -> JsonResponse:
    return with_etag(respond(presenters.member(view), status), view.member.version)


def _read(request: HttpRequest, member_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _receipt(queries.get_member(current_user(request), member_id, now=timezone.now()))


@own_account_only
@endpoint(
    EndpointSpec("getMyTeamMember", "The team member who uses the caller's account.", TAG, s.MyTeamMemberResponse)
)
@require_authenticated
@team_reads
def get_my_member(request: HttpRequest) -> JsonResponse:
    own = queries.get_my_member(current_user(request), now=timezone.now())
    return respond(s.MyTeamMemberResponse(member=presenters.member(own) if own else None))


@endpoint(
    EndpointSpec("listCaseOwners", "Names a student's case can be given to.", TAG, s.CaseOwnersResponse, errors=(429,))
)
@require_authenticated
@team_reads
@require_policy(Action.BENEFICIARY_EDIT)
def list_case_owners(request: HttpRequest) -> JsonResponse:
    return respond(s.CaseOwnersResponse(names=queries.list_case_owners(current_user(request), now=timezone.now())))


@endpoint(EndpointSpec("getTeamSummary", "Counts over the records the caller may see.", TAG, s.TeamSummaryResponse))
@require_authenticated
@team_reads
@require_policy(Action.TEAM_VIEW)
def get_summary(request: HttpRequest) -> JsonResponse:
    return respond(presenters.summary(queries.summary(current_user(request), now=timezone.now())))


@endpoint(
    EndpointSpec(
        "listTeamMembers",
        "Team members, volunteers included.",
        TAG,
        s.TeamMemberListResponse,
        query=s.TeamMemberQuery,
        errors=(428,),
    )
)
@require_authenticated
@team_reads
@require_policy(Action.TEAM_VIEW)
def list_members(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.TeamMemberQuery)
    page = queries.list_members(
        current_user(request),
        queries.MemberFilters(**query.model_dump(exclude={"cursor", "limit"})),
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(presenters.members(page))


@endpoint(
    EndpointSpec(
        "createTeamMember",
        "Add a team member. They need no account.",
        TAG,
        s.TeamMemberResponse,
        status=201,
        request=s.TeamMemberCreate,
        errors=(404, 428),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@sends_etag
@idempotent_endpoint(recall=_read)
def create_member(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.TeamMemberCreate)
    new = members.NewMember(**dict(body))
    return _receipt(members.create_member(current_user(request), new, now=timezone.now()), status=201)


@endpoint(EndpointSpec("getTeamMember", "One team member.", TAG, s.TeamMemberResponse, errors=(404, 428)))
@require_authenticated
@team_reads
@require_policy(Action.TEAM_VIEW)
@sends_etag
def get_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    return _receipt(queries.get_member(current_user(request), member_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "updateTeamMember",
        "Change a team member's details or volunteer roles.",
        TAG,
        s.TeamMemberResponse,
        request=s.TeamMemberPatch,
        errors=(404,),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@require_if_match
@idempotent_endpoint(recall=_read)
def update_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TeamMemberPatch)
    return _receipt(
        members.update_member(
            current_user(request), member_id, body.changes(), expected=if_match(request), now=timezone.now()
        )
    )


@endpoint(
    EndpointSpec(
        "archiveTeamMember",
        "Take a team member off the current list. Their duties and tasks stay in their name.",
        TAG,
        s.TeamMemberResponse,
        request=s.TeamMemberArchive,
        errors=(404,),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@require_if_match
@idempotent_endpoint(recall=_read)
def archive_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TeamMemberArchive)
    return _receipt(
        members.archive_member(
            current_user(request), member_id, body.reason, expected=if_match(request), now=timezone.now()
        )
    )


@endpoint(
    EndpointSpec(
        "restoreTeamMember",
        "Put an archived team member back on the current list.",
        TAG,
        s.TeamMemberResponse,
        errors=(404,),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@require_if_match
@idempotent_endpoint(recall=_read)
def restore_member(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    return _receipt(
        members.restore_member(current_user(request), member_id, expected=if_match(request), now=timezone.now())
    )


@endpoint(
    EndpointSpec(
        "deleteTeamMember",
        "Permanently delete an archived team member who has no account and never had a duty or a task.",
        TAG,
        None,
        status=204,
        errors=(404,),
    )
)
@require_authenticated
@privileged_writes
@require_policy(Action.TEAM_DELETE)
@require_step_up_mfa()
@require_if_match
@idempotent_endpoint(replay_guard=deletion_replay)
def delete_member(request: HttpRequest, member_id: uuid.UUID) -> HttpResponse:
    members.delete_member(current_user(request), member_id, expected=if_match(request), now=timezone.now())
    return HttpResponse(status=204)


@endpoint(
    EndpointSpec(
        "linkTeamMemberAccount",
        "Say which account a team member uses. It gives the account no access.",
        TAG,
        s.TeamMemberResponse,
        request=s.TeamMemberAccountLink,
        errors=(404,),
    )
)
@require_authenticated
@privileged_writes
@require_policy(Action.ACCESS_GRANT)
@require_step_up_mfa()
@require_if_match
@idempotent_endpoint(recall=_read)
def link_account(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TeamMemberAccountLink)
    return _receipt(
        members.link_account(
            current_user(request), member_id, body.user_id, expected=if_match(request), now=timezone.now()
        )
    )


@endpoint(
    EndpointSpec(
        "unlinkTeamMemberAccount",
        "Take the account off a team member. The account keeps its access.",
        TAG,
        s.TeamMemberResponse,
        errors=(404,),
    )
)
@require_authenticated
@privileged_writes
@require_policy(Action.ACCESS_GRANT)
@require_step_up_mfa()
@require_if_match
@idempotent_endpoint(recall=_read)
def unlink_account(request: HttpRequest, member_id: uuid.UUID) -> JsonResponse:
    return _receipt(
        members.unlink_account(current_user(request), member_id, expected=if_match(request), now=timezone.now())
    )
