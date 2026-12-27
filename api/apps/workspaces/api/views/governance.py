from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.workspaces.api import schemas as s
from apps.workspaces.domain.quorum import MotionCategory, MotionStatus, Threshold
from apps.workspaces.models import CommitteeConflictRecusal
from apps.workspaces.services import governance

TAG = "committee-motions"


def motion_response(view: governance.MotionView) -> s.MotionResponse:
    row = view.motion
    return s.MotionResponse(
        id=row.id,
        version=row.version,
        workspace_id=row.workspace_id,
        title=row.title,
        body=row.body,
        category=MotionCategory(row.category),
        threshold=Threshold(row.threshold),
        status=MotionStatus(row.status),
        tally=s.TallyResponse(
            in_favour=view.tally.in_favour, against=view.tally.against, abstained=view.tally.abstained
        ),
        is_shared=view.is_shared,
        moved_by_id=None if view.is_shared else row.moved_by_id,
        moved_by_name=view.names.get(row.moved_by_id),
        finalized_by_name=view.names.get(row.finalized_by_id) if row.finalized_by_id else None,
        finalized_at=row.finalized_at,
        own_choice=view.own_choice,
        recused_ids=sorted(view.recused_ids),
        created_at=row.created_at,
    )


def _respond(view: governance.MotionView, status: int = 200) -> JsonResponse:
    return versioned_response(motion_response(view), view.motion.version, status)


def _read(request: HttpRequest, motion_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _respond(governance.get_motion(current_user(request), motion_id, now=timezone.now()))


@reads(
    Action.WORKSPACE_VIEW,
    EndpointSpec(
        "listMotions",
        "A committee's motions, newest first. Only its own people can open them.",
        TAG,
        s.MotionPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_motions(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = governance.list_motions(
        current_user(request), workspace_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(s.MotionPage(items=[motion_response(view) for view in page.items], next_cursor=page.next_cursor))


@writes(
    Action.WORKSPACE_TAKE_PART,
    EndpointSpec(
        "createMotion",
        "Put a motion to the committee.",
        TAG,
        s.MotionResponse,
        status=201,
        request=s.MotionCreate,
        errors=(404, 409),
    ),
    recall=_read,
)
def create_motion(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MotionCreate)
    return _respond(
        governance.move_motion(
            current_user(request),
            workspace_id,
            title=body.title,
            body=body.body,
            category=body.category,
            threshold=body.threshold,
            now=timezone.now(),
        ),
        201,
    )


@reads(
    Action.WORKSPACE_VIEW,
    EndpointSpec(
        "getMotion", "One motion, with the votes so far or the outcome.", TAG, s.MotionResponse, errors=(404,)
    ),
    etag=True,
)
def get_motion(request: HttpRequest, workspace_id: uuid.UUID, motion_id: uuid.UUID) -> JsonResponse:
    return _read(request, motion_id)


@writes(
    Action.WORKSPACE_TAKE_PART,
    EndpointSpec(
        "voteOnMotion",
        "Cast your vote. It cannot be changed.",
        TAG,
        s.MotionResponse,
        status=201,
        request=s.VoteCreate,
        errors=(404, 409),
    ),
    recall=_read,
)
def vote(request: HttpRequest, workspace_id: uuid.UUID, motion_id: uuid.UUID) -> JsonResponse:
    choice = parse_body(request, s.VoteCreate).choice
    return _respond(
        governance.cast_vote(current_user(request), workspace_id, motion_id, choice, now=timezone.now()), 201
    )


@writes(
    Action.WORKSPACE_TAKE_PART,
    EndpointSpec(
        "finalizeMotion",
        "Close the vote. The votes decide the outcome.",
        TAG,
        s.MotionResponse,
        request=s.MotionClose,
        errors=(404, 409),
    ),
    recall=_read,
    versioned=True,
    step_up=True,
)
def finalize(request: HttpRequest, workspace_id: uuid.UUID, motion_id: uuid.UUID) -> JsonResponse:
    withdraw = parse_body(request, s.MotionClose).outcome == "withdraw"
    return _respond(
        governance.close_motion(
            current_user(request),
            workspace_id,
            motion_id,
            withdraw=withdraw,
            expected=if_match(request),
            now=timezone.now(),
        )
    )


def _recusal(row: CommitteeConflictRecusal) -> s.RecusalResponse:
    return s.RecusalResponse(
        id=row.id,
        motion_id=row.motion_id,
        user_id=row.user_id,
        declared_by_id=row.declared_by_id,
        reason=row.reason,
        created_at=row.created_at,
    )


def _read_recusal(request: HttpRequest, recusal_id: uuid.UUID, /, workspace_id: uuid.UUID, **_: object) -> JsonResponse:
    row = governance.get_recusal(current_user(request), workspace_id, recusal_id, now=timezone.now())
    return respond(_recusal(row))


@writes(
    Action.WORKSPACE_TAKE_PART,
    EndpointSpec(
        "recordRecusal",
        "Stand aside from a motion because of a conflict. A vote already cast stops counting.",
        TAG,
        s.RecusalResponse,
        status=201,
        request=s.RecusalCreate,
        errors=(404, 409),
    ),
    recall=_read_recusal,
)
def record_recusal(request: HttpRequest, workspace_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.RecusalCreate)
    row = governance.stand_aside(
        current_user(request),
        workspace_id,
        body.motion_id,
        member_id=body.user_id,
        reason=body.reason,
        now=timezone.now(),
    )
    return respond(_recusal(row), status=201)
