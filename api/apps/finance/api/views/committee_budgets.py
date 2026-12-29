from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import budget_presenters as show
from apps.finance.api import budget_schemas as s
from apps.finance.api.common import BUDGET_TAG, WRITES
from apps.finance.selectors import committee_budgets as pages
from apps.finance.services import committee_budgets
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _again(request: HttpRequest, budget_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.budget_response(pages.get_budget(current_user(request), budget_id, now=timezone.now()))


def _answer(request: HttpRequest, budget_id: uuid.UUID, status: int = 200) -> JsonResponse:
    view = pages.describe_budget(current_user(request), budget_id, now=timezone.now())
    return show.budget_response(view, status)


def _terms(body: s.BudgetTermsInput) -> committee_budgets.BudgetTerms:
    return committee_budgets.BudgetTerms(
        title=body.title,
        starts_on=body.starts_on,
        ends_on=body.ends_on,
        minor_virement_max_minor=body.minor_virement_max_minor,
        parent_id=body.parent_id,
        subject_id=body.subject_id,
    )


@reads(
    Action.FINANCE_BUDGET_VIEW,
    EndpointSpec(
        "listCommitteeBudgets",
        "Budgets of your committees and those another committee shares with you, newest first.",
        BUDGET_TAG,
        s.CommitteeBudgetPage,
        query=s.CommitteeBudgetQuery,
    ),
)
def list_budgets(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.CommitteeBudgetQuery)
    page = pages.list_budgets(
        current_user(request),
        workspace_id=query.workspace_id,
        status=query.status,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(
        s.CommitteeBudgetPage(items=[show.budget_summary(view) for view in page.items], next_cursor=page.next_cursor)
    )


@writes(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "createCommitteeBudget",
        "Draft a budget for a committee whose treasurer you are. Its level and currency never change.",
        BUDGET_TAG,
        s.CommitteeBudgetResponse,
        status=201,
        request=s.CommitteeBudgetCreate,
        errors=(404, 409, 429),
    ),
    recall=_again,
    limit=WRITES,
)
def create_budget(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.CommitteeBudgetCreate)
    budget = committee_budgets.create_budget(
        current_user(request),
        body.workspace_id,
        _terms(body),
        level=body.hierarchy_level,
        currency=body.currency,
        now=timezone.now(),
    )
    return _answer(request, budget.pk, 201)


@reads(
    Action.FINANCE_BUDGET_VIEW,
    EndpointSpec(
        "getCommitteeBudget",
        "One budget with its lines and what is left under each.",
        BUDGET_TAG,
        s.CommitteeBudgetResponse,
        errors=(404,),
    ),
    etag=True,
)
def get_budget(request: HttpRequest, budget_id: uuid.UUID) -> JsonResponse:
    return _again(request, budget_id)


@writes(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "updateCommitteeBudget",
        "Replace the terms of a draft budget.",
        BUDGET_TAG,
        s.CommitteeBudgetResponse,
        request=s.CommitteeBudgetPut,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
)
def update_budget(request: HttpRequest, budget_id: uuid.UUID) -> JsonResponse:
    terms = _terms(parse_body(request, s.CommitteeBudgetPut))
    committee_budgets.update_budget(
        current_user(request), budget_id, terms, expected=if_match(request), now=timezone.now()
    )
    return _answer(request, budget_id)


@writes(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "replaceCommitteeBudgetLines",
        "Replace every line of a draft budget with the lines sent, in their order.",
        BUDGET_TAG,
        s.CommitteeBudgetResponse,
        request=s.BudgetLinesPut,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    limit=WRITES,
)
def replace_lines(request: HttpRequest, budget_id: uuid.UUID) -> JsonResponse:
    lines = [
        committee_budgets.PlannedLine(line.category, line.description, line.amount_minor, line.is_admin_overhead)
        for line in parse_body(request, s.BudgetLinesPut).lines
    ]
    committee_budgets.replace_lines(
        current_user(request), budget_id, lines, expected=if_match(request), now=timezone.now()
    )
    return _answer(request, budget_id)


@writes(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "submitCommitteeBudget",
        "Send a draft budget to be ratified. It cannot change while it waits.",
        BUDGET_TAG,
        s.CommitteeBudgetResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def submit_budget(request: HttpRequest, budget_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    committee_budgets.submit_budget(current_user(request), budget_id, expected=if_match(request), now=timezone.now())
    return _answer(request, budget_id)


@writes(
    # Either the treasurer who sent it or whoever would ratify it; the service asks for the seat.
    Action.FINANCE_BUDGET_VIEW,
    EndpointSpec(
        "returnCommitteeBudget",
        "Turn a budget that waits for its motion back into a draft.",
        BUDGET_TAG,
        s.CommitteeBudgetResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def return_budget(request: HttpRequest, budget_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    committee_budgets.return_budget(current_user(request), budget_id, expected=if_match(request), now=timezone.now())
    return _answer(request, budget_id)


@writes(
    Action.FINANCE_BUDGET_APPROVE,
    EndpointSpec(
        "ratifyCommitteeBudget",
        "Put a budget into effect with the motion that adopted it. That motion can authorize nothing else.",
        BUDGET_TAG,
        s.CommitteeBudgetResponse,
        request=s.BudgetRatify,
        errors=(404, 409, 429),
    ),
    recall=_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def ratify_budget(request: HttpRequest, budget_id: uuid.UUID) -> JsonResponse:
    motion_id = parse_body(request, s.BudgetRatify).motion_id
    committee_budgets.ratify_budget(
        current_user(request), budget_id, motion_id, expected=if_match(request), now=timezone.now()
    )
    return _answer(request, budget_id)


@reads(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "listUsablePools",
        "Fund pools this budget's committee may commit money from. It never says what they hold.",
        BUDGET_TAG,
        s.UsablePools,
        errors=(404,),
    ),
    sensitive=False,
)
def list_usable_pools(request: HttpRequest, budget_id: uuid.UUID) -> JsonResponse:
    rows = pages.list_usable_pools(current_user(request), budget_id, now=timezone.now())
    return respond(s.UsablePools(items=[show.usable_pool(row) for row in rows]))


@reads(
    Action.FINANCE_BUDGET_KEEP,
    EndpointSpec(
        "listBudgetSubjects",
        "Cycles, events or schools a budget can be for, by name.",
        BUDGET_TAG,
        s.NamedChoices,
        query=s.SubjectQuery,
        errors=(404,),
    ),
    sensitive=False,
)
def list_subjects(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.SubjectQuery)
    return respond(
        show.choices(
            pages.list_subjects(
                current_user(request), query.workspace_id, query.level, query.search, now=timezone.now()
            )
        )
    )


@reads(
    Action.FINANCE_BUDGET_APPROVE,
    EndpointSpec(
        "listUnusedMotions",
        "Finance motions a committee adopted that have not authorized anything yet, newest first.",
        BUDGET_TAG,
        s.UnusedMotions,
        query=s.UnusedMotionQuery,
        errors=(404,),
    ),
)
def list_unused_motions(request: HttpRequest) -> JsonResponse:
    workspace_id = parse_query(request, s.UnusedMotionQuery).workspace_id
    rows = pages.list_unused_motions(current_user(request), workspace_id, now=timezone.now())
    return respond(s.UnusedMotions(items=[show.unused_motion(row) for row in rows]))


@reads(
    Action.FINANCE_VIEW,
    EndpointSpec(
        "listEventCeilings",
        "Committee budget lines for this event that its own budget lines can count against.",
        BUDGET_TAG,
        s.EventCeilings,
        errors=(404,),
    ),
    sensitive=False,
)
def list_event_ceilings(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    rows = pages.list_event_ceilings(current_user(request), event_id, now=timezone.now())
    return respond(s.EventCeilings(items=[show.ceiling(view) for view in rows]))
