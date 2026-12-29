from __future__ import annotations

import uuid

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone

from apps.finance.api import presenters as show
from apps.finance.api import schemas as s
from apps.finance.api.common import TAG, WRITES
from apps.finance.selectors import pages
from apps.finance.services import budget_lines, records
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import ArchiveRequest, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery, EmptyRequest
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match


def _line_again(request: HttpRequest, line_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.line_response(pages.get_line(current_user(request), line_id, now=timezone.now()))


def _record_again(request: HttpRequest, record_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return show.record_response(pages.get_record(current_user(request), record_id, now=timezone.now()))


@reads(
    Action.FINANCE_VIEW,
    EndpointSpec(
        "listEventBudgetLines",
        "An event's budget lines, oldest first.",
        TAG,
        s.BudgetLinePage,
        query=s.ArchivableQuery,
        errors=(404,),
    ),
)
def list_lines(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.ArchivableQuery)
    page = pages.list_lines(
        current_user(request),
        event_id,
        archived=query.archived,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.BudgetLinePage(items=[show.line(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "createEventBudgetLine",
        "Add a budget line to an event. Its currency never changes.",
        TAG,
        s.BudgetLineResponse,
        status=201,
        request=s.BudgetLineCreate,
        errors=(404, 409, 429),
    ),
    recall=_line_again,
    limit=WRITES,
)
def create_line(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.BudgetLineCreate)
    row = budget_lines.create_line(
        current_user(request),
        event_id,
        category=body.category,
        description=body.description,
        currency=body.currency,
        planned_minor=body.planned_minor,
        governance_line_id=body.governance_line_id,
        now=timezone.now(),
    )
    return show.line_response(row, 201)


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "updateEventBudgetLine",
        "Change a budget line, or which committee ceiling payments on it count against.",
        TAG,
        s.BudgetLineResponse,
        request=s.BudgetLinePatch,
        errors=(404, 409, 429),
    ),
    recall=_line_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def update_line(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.BudgetLinePatch).sent()
    row = budget_lines.update_line(
        current_user(request), line_id, changes, expected=if_match(request), now=timezone.now()
    )
    return show.line_response(row)


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "archiveEventBudgetLine",
        "Archive a budget line that nothing active is charged to.",
        TAG,
        s.BudgetLineResponse,
        request=ArchiveRequest,
        errors=(404, 409, 429),
    ),
    recall=_line_again,
    versioned=True,
    limit=WRITES,
)
def archive_line(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    row = budget_lines.archive_line(
        current_user(request), line_id, reason, expected=if_match(request), now=timezone.now()
    )
    return show.line_response(row)


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "restoreEventBudgetLine",
        "Restore an archived budget line.",
        TAG,
        s.BudgetLineResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_line_again,
    versioned=True,
    limit=WRITES,
)
def restore_line(request: HttpRequest, line_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    row = budget_lines.restore_line(current_user(request), line_id, expected=if_match(request), now=timezone.now())
    return show.line_response(row)


@writes(
    Action.BUDGET_DELETE,
    EndpointSpec(
        "deleteEventBudgetLine",
        "Permanently delete an archived budget line that nothing was ever charged to.",
        TAG,
        None,
        status=204,
        errors=(404, 409, 429),
    ),
    recall=_line_again,
    versioned=True,
    step_up=True,
    limit=WRITES,
)
def delete_line(request: HttpRequest, line_id: uuid.UUID) -> HttpResponse:
    budget_lines.delete_line(current_user(request), line_id, expected=if_match(request), now=timezone.now())
    return HttpResponse(status=204)


@reads(
    Action.FINANCE_VIEW,
    EndpointSpec(
        "listEventFinancialRecords",
        "An event's expenses and income, newest first.",
        TAG,
        s.FinancialRecordPage,
        query=s.ArchivableQuery,
        errors=(404,),
    ),
)
def list_records(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, s.ArchivableQuery)
    page = pages.list_records(
        current_user(request),
        event_id,
        archived=query.archived,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(s.FinancialRecordPage(items=[show.record(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "createEventFinancialRecord",
        "Record an expense or income on an event, with its receipt when there is one.",
        TAG,
        s.FinancialRecordResponse,
        status=201,
        request=s.FinancialRecordCreate,
        errors=(404, 409, 429),
    ),
    recall=_record_again,
    limit=WRITES,
)
def create_record(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.FinancialRecordCreate)
    row = records.create_record(
        current_user(request), event_id, records.RecordDetails(**dict(body)), now=timezone.now()
    )
    return show.record_response(row, 201)


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "updateFinancialRecord",
        "Change an expense or income, or attach its receipt.",
        TAG,
        s.FinancialRecordResponse,
        request=s.FinancialRecordPatch,
        errors=(404, 409, 429),
    ),
    recall=_record_again,
    versioned=True,
    limit=WRITES,
)
def update_record(request: HttpRequest, record_id: uuid.UUID) -> JsonResponse:
    changes = parse_body(request, s.FinancialRecordPatch).sent()
    row = records.update_record(
        current_user(request), record_id, changes, expected=if_match(request), now=timezone.now()
    )
    return show.record_response(row)


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "archiveFinancialRecord",
        "Archive an expense or income. Its receipt stays attached to it.",
        TAG,
        s.FinancialRecordResponse,
        request=ArchiveRequest,
        errors=(404, 409, 429),
    ),
    recall=_record_again,
    versioned=True,
    limit=WRITES,
)
def archive_record(request: HttpRequest, record_id: uuid.UUID) -> JsonResponse:
    reason = parse_body(request, ArchiveRequest).reason
    row = records.archive_record(
        current_user(request), record_id, reason, expected=if_match(request), now=timezone.now()
    )
    return show.record_response(row)


@writes(
    Action.BUDGET_EDIT,
    EndpointSpec(
        "restoreFinancialRecord",
        "Restore an archived expense or income.",
        TAG,
        s.FinancialRecordResponse,
        request=EmptyRequest,
        errors=(404, 409, 429),
    ),
    recall=_record_again,
    versioned=True,
    limit=WRITES,
)
def restore_record(request: HttpRequest, record_id: uuid.UUID) -> JsonResponse:
    parse_body(request, EmptyRequest)
    row = records.restore_record(current_user(request), record_id, expected=if_match(request), now=timezone.now())
    return show.record_response(row)


@reads(
    Action.FINANCE_VIEW,
    EndpointSpec(
        "listEventFundMovements",
        "Money paid to an event's allocations, newest first. It never names the fund pool.",
        TAG,
        s.EventMovementPage,
        query=CursorQuery,
        errors=(404,),
    ),
)
def list_event_movements(request: HttpRequest, event_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = pages.list_event_movements(
        current_user(request), event_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(
        s.EventMovementPage(items=[show.event_movement(row) for row in page.items], next_cursor=page.next_cursor)
    )
