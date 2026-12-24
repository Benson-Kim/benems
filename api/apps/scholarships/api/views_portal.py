"""A graduate's own applications. Someone who may preview the portal can read these pages and change nothing."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, idempotent_endpoint, require_authenticated, require_policy
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match, require_if_match, sends_etag, with_etag
from apps.scholarships.api.common import PORTAL_TAG, case_replay, portal_reads, portal_writes
from apps.scholarships.api.presenters_portal import portal_application, portal_receipt
from apps.scholarships.api.schemas import portal as s
from apps.scholarships.api.schemas.cycles import ScholarshipOpenCycle
from apps.scholarships.domain.enums import ApplicationCommand
from apps.scholarships.services import applications, queries


@endpoint(
    EndpointSpec(
        "listMyScholarshipApplications",
        "The caller's own applications, or a previewed graduate's.",
        PORTAL_TAG,
        s.PortalScholarshipApplicationListResponse,
        query=s.PortalScholarshipApplicationQuery,
        errors=(403, 428, 429),
    )
)
@require_authenticated
@portal_reads
def list_applications(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.PortalScholarshipApplicationQuery)
    page = queries.list_portal_applications(
        current_user(request),
        graduate_id=query.graduate_id,
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(
        s.PortalScholarshipApplicationListResponse(
            items=[portal_application(item) for item in page.items],
            next_cursor=page.next_cursor,
            graduates=[
                s.PortalScholarshipGraduate(id=item.graduate_id, name=item.display_name) for item in page.graduates
            ],
            open_cycles=[ScholarshipOpenCycle.model_validate(cycle) for cycle in page.open_cycles],
            is_preview=page.is_preview,
        )
    )


@endpoint(
    EndpointSpec(
        "createMyScholarshipApplication",
        "Start an application in an open cycle.",
        PORTAL_TAG,
        s.PortalScholarshipApplicationReceipt,
        status=201,
        request=s.PortalScholarshipApplicationCreate,
        errors=(404, 428, 429),
    )
)
@require_authenticated
@portal_writes
@require_policy(Action.PORTAL_SCHOLARSHIP_WRITE)
@sends_etag
@idempotent_endpoint(replay_guard=case_replay(as_graduate=True))
def create_application(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.PortalScholarshipApplicationCreate)
    app = applications.create_application(
        current_user(request),
        as_graduate=True,
        cycle_id=body.cycle_id,
        graduate_id=body.graduate_id,
        course_label=body.course_label,
        enrollment_id=body.enrollment_id,
        predecessor_id=body.predecessor_application_id,
        now=timezone.now(),
    )
    return with_etag(respond(portal_receipt(app), status=201), app.portal_version)


@endpoint(
    EndpointSpec(
        "getMyScholarshipApplication",
        "One of the caller's own applications, or a previewed graduate's.",
        PORTAL_TAG,
        s.PortalScholarshipApplicationResponse,
        errors=(404, 428, 429),
    )
)
@require_authenticated
@portal_reads
@sends_etag
def get_application(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    view = queries.get_portal_application(current_user(request), application_id, now=timezone.now())
    return with_etag(respond(portal_application(view)), view.application.portal_version)


@endpoint(
    EndpointSpec(
        "updateMyScholarshipApplication",
        "Change an application that is a draft or waiting for information.",
        PORTAL_TAG,
        s.PortalScholarshipApplicationReceipt,
        request=s.PortalScholarshipApplicationPatch,
        errors=(404, 429),
    )
)
@require_authenticated
@portal_writes
@require_policy(Action.PORTAL_SCHOLARSHIP_WRITE)
@require_if_match
@idempotent_endpoint(replay_guard=case_replay(as_graduate=True))
def update_application(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.PortalScholarshipApplicationPatch)
    app = applications.revise_application(
        current_user(request),
        application_id,
        body.changes(),
        as_graduate=True,
        summary=body.summary,
        declared_material=body.is_material,
        expected=if_match(request),
        now=timezone.now(),
    )
    return with_etag(respond(portal_receipt(app)), app.portal_version)


@endpoint(
    EndpointSpec(
        "transitionMyScholarshipApplication",
        "Submit an application, or withdraw it for good.",
        PORTAL_TAG,
        s.PortalScholarshipApplicationReceipt,
        request=s.PortalScholarshipApplicationTransition,
        errors=(404, 429),
    )
)
@require_authenticated
@portal_writes
@require_policy(Action.PORTAL_SCHOLARSHIP_WRITE)
@require_if_match
@idempotent_endpoint(replay_guard=case_replay(as_graduate=True))
def transition_application(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.PortalScholarshipApplicationTransition)
    app = applications.transition_application(
        current_user(request),
        application_id,
        ApplicationCommand(body.action),
        as_graduate=True,
        reason=body.reason or "",
        expected=if_match(request),
        now=timezone.now(),
    )
    return with_etag(respond(portal_receipt(app)), app.portal_version)


@endpoint(
    EndpointSpec(
        "listMyScholarshipAwardHistory",
        "The steps an award has taken, oldest first.",
        PORTAL_TAG,
        s.PortalScholarshipAwardHistoryResponse,
        query=CursorQuery,
        errors=(404, 428, 429),
    )
)
@require_authenticated
@portal_reads
def list_award_history(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    steps, next_cursor = queries.list_award_history(
        current_user(request), application_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(
        s.PortalScholarshipAwardHistoryResponse(
            items=[s.PortalScholarshipAwardStep.model_validate(step) for step in steps], next_cursor=next_cursor
        )
    )
