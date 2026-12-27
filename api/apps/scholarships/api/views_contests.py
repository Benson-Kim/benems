"""An applicant's own result, their request that a person look again, and the answer to it."""

from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, require_authenticated
from apps.identity.api.endpoints import reads, writes
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.scholarships.api import presenters_rubrics as show
from apps.scholarships.api.common import PORTAL_TAG, PORTAL_WRITES, STAFF_WRITES, TAG, portal_reads
from apps.scholarships.api.schemas import contests as s
from apps.scholarships.domain.enums import ContestState
from apps.scholarships.services import contests, replays


def _own_again(request: HttpRequest, contest_id: uuid.UUID, /, **_: object) -> JsonResponse:
    row = replays.contest_again(current_user(request), contest_id, as_graduate=True, now=timezone.now())
    return show.contest_receipt(row)


def _answer_again(request: HttpRequest, contest_id: uuid.UUID, /, **_: object) -> JsonResponse:
    row = replays.contest_again(current_user(request), contest_id, as_graduate=False, now=timezone.now())
    return show.contest_receipt(row)


@endpoint(
    EndpointSpec(
        "getMyScholarshipEligibility",
        "How the rules judged the caller's own application, in kinds of facts and never in limits or points.",
        PORTAL_TAG,
        s.PortalScholarshipEligibilityResponse,
        errors=(404, 428, 429),
    )
)
@require_authenticated
@portal_reads
def get_eligibility(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    return respond(
        show.eligibility(contests.eligibility_summary(current_user(request), application_id, now=timezone.now()))
    )


@writes(
    Action.PORTAL_SCHOLARSHIP_WRITE,
    EndpointSpec(
        "contestMyScholarshipEligibility",
        "Ask that a person look at the result again. They have thirty days to answer.",
        PORTAL_TAG,
        s.ScholarshipContestReceipt,
        status=201,
        request=s.PortalScholarshipContestCreate,
        errors=(404, 429),
    ),
    recall=_own_again,
    limit=PORTAL_WRITES,
)
def submit_contest(request: HttpRequest, application_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.PortalScholarshipContestCreate)
    row = contests.submit_contest(
        current_user(request),
        application_id,
        evaluation_id=body.evaluation_id,
        reasons=[reason.value for reason in body.reasons],
        statement=body.statement,
        now=timezone.now(),
    )
    return show.contest_receipt(row, 201)


@reads(
    Action.SCHOLARSHIP_RECONSIDER,
    EndpointSpec(
        "listScholarshipContests",
        "Requests to look at a result again, the longest waiting first.",
        TAG,
        s.ScholarshipContestListResponse,
        query=s.ScholarshipContestQuery,
        errors=(428, 429),
    ),
)
def list_contests(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.ScholarshipContestQuery)
    page = contests.list_contests(
        current_user(request), state=query.state, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(
        s.ScholarshipContestListResponse(
            items=[show.contest_item(row) for row in page.items], next_cursor=page.next_cursor
        )
    )


@writes(
    Action.SCHOLARSHIP_RECONSIDER,
    EndpointSpec(
        "answerScholarshipContest",
        "Answer a request. The person answering had no earlier part in the application.",
        TAG,
        s.ScholarshipContestReceipt,
        request=s.ScholarshipContestAnswer,
        errors=(404, 429),
    ),
    recall=_answer_again,
    versioned=True,
    limit=STAFF_WRITES,
)
def answer_contest(request: HttpRequest, contest_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.ScholarshipContestAnswer)
    row = contests.answer_contest(
        current_user(request),
        contest_id,
        ContestState(body.outcome),
        note=body.note,
        expected=if_match(request),
        now=timezone.now(),
    )
    return show.contest_receipt(row)
