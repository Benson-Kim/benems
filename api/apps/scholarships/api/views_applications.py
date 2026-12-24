from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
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
from apps.platform.http.etag import if_match, require_if_match, sends_etag, with_etag
from apps.scholarships.api.common import TAG, case_replay, staff_searches, staff_writes
from apps.scholarships.api.presenters import application_detail, application_item, application_receipt
from apps.scholarships.api.schemas import applications as s
from apps.scholarships.services import applications, queries


@endpoint(
    EndpointSpec(
        "listScholarshipApplications",
        "Scholarship applications the caller may see.",
        TAG,
        s.ScholarshipApplicationListResponse,
        query=s.ScholarshipApplicationQuery,
        errors=(428, 429),
    )
)
@require_authenticated
@staff_searches
@require_policy(Action.SCHOLARSHIP_VIEW)
def list_applications(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.ScholarshipApplicationQuery)
    rows, next_cursor = queries.list_applications(
        current_user(request),
        queries.ApplicationFilters(
            search=query.search,
            cycle_id=query.cycle_id,
            state=query.state,
            graduate_id=query.graduate_id,
            assigned_to_me=query.assigned_to_me,
            sort=query.sort,
        ),
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(
        s.ScholarshipApplicationListResponse(items=[application_item(row) for row in rows], next_cursor=next_cursor)
    )


@endpoint(
    EndpointSpec(
        "createScholarshipApplication",
        "Start an application for a graduate.",
        TAG,
        s.ScholarshipApplicationReceipt,
        status=201,
        request=s.ScholarshipApplicationCreate,
        errors=(404, 428, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_MANAGE)
@sends_etag
@idempotent_endpoint(replay_guard=case_replay())
def create_application(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ScholarshipApplicationCreate)
    app = applications.create_application(
        current_user(request),
        as_graduate=False,
        cycle_id=body.cycle_id,
        graduate_id=body.graduate_id,
        course_label=body.course_label,
        enrollment_id=body.enrollment_id,
        predecessor_id=body.predecessor_application_id,
        now=timezone.now(),
    )
    return with_etag(respond(application_receipt(app), status=201), app.version)


@endpoint(
    EndpointSpec(
        "getScholarshipApplication",
        "One application with its history, checklist, reviewers and recommendations.",
        TAG,
        s.ScholarshipApplicationDetailResponse,
        errors=(404, 428),
    )
)
@require_authenticated
@require_policy(Action.SCHOLARSHIP_VIEW)
@sends_etag
def get_application(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    detail = queries.get_application(current_user(request), application_id, now=timezone.now())
    return with_etag(respond(application_detail(detail)), detail.application.version)


@endpoint(
    EndpointSpec(
        "updateScholarshipApplication",
        "Change what an application says. A change to the case makes earlier recommendations out of date.",
        TAG,
        s.ScholarshipApplicationReceipt,
        request=s.ScholarshipApplicationPatch,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_MANAGE)
@require_if_match
@idempotent_endpoint(replay_guard=case_replay())
def update_application(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipApplicationPatch)
    app = applications.revise_application(
        current_user(request),
        application_id,
        body.changes(),
        as_graduate=False,
        summary=body.summary,
        declared_material=body.is_material,
        checklist=[
            applications.ChecklistChange(item.item_key, item.status, item.evidence_ref) for item in body.checklist or []
        ],
        expected=if_match(request),
        now=timezone.now(),
    )
    return with_etag(respond(application_receipt(app)), app.version)


@endpoint(
    EndpointSpec(
        "transitionScholarshipApplication",
        "Submit an application, ask for or record information, or withdraw it.",
        TAG,
        s.ScholarshipApplicationReceipt,
        request=s.ScholarshipApplicationTransition,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_MANAGE)
@require_if_match
@idempotent_endpoint(replay_guard=case_replay())
def transition_application(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipApplicationTransition)
    app = applications.transition_application(
        current_user(request),
        application_id,
        body.action,
        as_graduate=False,
        reason=body.reason or "",
        declared_material=body.is_material,
        expected=if_match(request),
        now=timezone.now(),
    )
    return with_etag(respond(application_receipt(app)), app.version)


@endpoint(
    EndpointSpec(
        "reconsiderScholarshipApplication",
        "Reopen a decided application. Its award is put on hold or cancelled.",
        TAG,
        s.ScholarshipApplicationReceipt,
        request=s.ScholarshipReconsideration,
        errors=(404, 429),
    )
)
@require_authenticated
@staff_writes
@require_policy(Action.SCHOLARSHIP_RECONSIDER)
@require_step_up_mfa()
@require_if_match
@idempotent_endpoint(replay_guard=case_replay())
def reconsider_application(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipReconsideration)
    app = applications.reconsider_application(
        current_user(request),
        application_id,
        reason=body.reason,
        award_action=body.award_action,
        expected=if_match(request),
        now=timezone.now(),
    )
    return with_etag(respond(application_receipt(app)), app.version)
