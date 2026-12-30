from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import budget_presenters as show
from apps.finance.api import budget_schemas as s
from apps.finance.api.common import BUDGET_TAG, WRITES
from apps.finance.selectors import committee_budgets as pages
from apps.finance.services import ceilings
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _override(request: HttpRequest, override_id: uuid.UUID, status: int = 200) -> JsonResponse:
    view = pages.describe_override(current_user(request), override_id, now=timezone.now())
    return show.override_response(view, status)


def _override_again(request: HttpRequest, override_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _override(request, override_id)


def _virement(request: HttpRequest, virement_id: uuid.UUID, status: int = 200) -> JsonResponse:
    view = pages.describe_virement(current_user(request), virement_id, now=timezone.now())
    return show.virement_response(view, status)


def _virement_again(request: HttpRequest, virement_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _virement(request, virement_id)


@reads(
    Action.FINANCE_BUDGET_VIEW,
    EndpointSpec(
        "listVarianceOverrides",
        "Leave asked for and given to pass a line's ceiling, newest first.",
        BUDGET_TAG,
        s.OverridePage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_overrides(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = pages.list_overrides(
        current_user(request), line_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(s.OverridePage(items=[show.override(view) for view in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "requestVarianceOverride",
        "Ask to pass a line's ceiling, by no more than 15% of what was approved for it in all.",
        BUDGET_TAG,
        s.OverrideResponse,
        status=201,
        request=s.OverrideCreate,
        errors=(404, 409, 429),
    ),
    recall=_override_again,
    step_up=True,
    limit=WRITES,
)
def request_override(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.OverrideCreate)
    row = ceilings.request_override(
        current_user(request), line_id, amount_minor=body.amount_minor, reason=body.reason, now=timezone.now()
    )
    return _override(request, row.pk, 201)


@writes(
    Action.FINANCE_BUDGET_APPROVE,
    EndpointSpec(
        "approveVarianceOverride",
        "Raise a line's ceiling as the treasurer asked. A motion can be named, and is then used up.",
        BUDGET_TAG,
        s.OverrideResponse,
        request=s.MotionChoice,
        errors=(404, 409, 429),
    ),
    recall=_override_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_override(request: HttpRequest, override_id: uuid.UUID) -> JsonResponse:
    motion_id = parse_body(request, s.MotionChoice).motion_id
    ceilings.approve_override(
        current_user(request), override_id, motion_id, expected=if_match(request), now=timezone.now()
    )
    return _override(request, override_id)


@reads(
    Action.FINANCE_BUDGET_VIEW,
    EndpointSpec(
        "listVirements",
        "Moves of approved money between budget lines, newest first.",
        BUDGET_TAG,
        s.VirementPage,
        query=s.VirementQuery,
    ),
)
def list_virements(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.VirementQuery)
    page = pages.list_virements(
        current_user(request),
        budget_id=query.budget_id,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.VirementPage(items=[show.virement(view) for view in page.items], next_cursor=page.next_cursor))


@writes(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "proposeVirement",
        "Propose moving approved money from a line of your committee to another line.",
        BUDGET_TAG,
        s.VirementResponse,
        status=201,
        request=s.VirementCreate,
        errors=(404, 409, 429),
    ),
    recall=_virement_again,
    step_up=True,
    limit=WRITES,
)
def propose_virement(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.VirementCreate)
    row = ceilings.propose_virement(
        current_user(request),
        source_line_id=body.source_line_id,
        target_line_id=body.target_line_id,
        amount_minor=body.amount_minor,
        reason=body.reason,
        now=timezone.now(),
    )
    return _virement(request, row.pk, 201)


@writes(
    Action.FINANCE_BUDGET_APPROVE,
    EndpointSpec(
        "approveVirement",
        "Give the agreement a move is waiting for. The last one needed lowers one ceiling and raises the other.",
        BUDGET_TAG,
        s.VirementResponse,
        request=s.MotionChoice,
        errors=(404, 409, 429),
    ),
    recall=_virement_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def approve_virement(request: HttpRequest, virement_id: uuid.UUID) -> JsonResponse:
    motion_id = parse_body(request, s.MotionChoice).motion_id
    ceilings.approve_virement(
        current_user(request), virement_id, motion_id, expected=if_match(request), now=timezone.now()
    )
    return _virement(request, virement_id)
