"""Scholarship routes, served at /api/v1/ through the registry in config.routes."""

from __future__ import annotations

from apps.identity.api.routing import Route
from apps.scholarships.api import (
    views_applications,
    views_awards,
    views_contests,
    views_cycles,
    views_decisions,
    views_portal,
    views_reviews,
    views_rubrics,
)

_APPLICATION = "scholarship-applications/<uuid:application_id>"
_APPLICATION_DOC = "/api/v1/scholarship-applications/{application_id}"
_MINE = "me/scholarship-applications"
_CYCLE = "scholarship-cycles/<uuid:cycle_id>"
_CYCLE_DOC = "/api/v1/scholarship-cycles/{cycle_id}"
_PORTAL = "portal/scholarship-applications/<uuid:application_id>"
_PORTAL_DOC = "/api/v1/portal/scholarship-applications/{application_id}"

ROUTES: tuple[Route, ...] = (
    Route(
        "scholarship-cycles",
        "/api/v1/scholarship-cycles",
        "scholarship-cycles",
        {"GET": views_cycles.list_cycles, "POST": views_cycles.create_cycle},
    ),
    Route(
        "scholarship-cycles/<uuid:cycle_id>",
        "/api/v1/scholarship-cycles/{cycle_id}",
        "scholarship-cycle",
        {"GET": views_cycles.get_cycle, "PATCH": views_cycles.update_cycle},
    ),
    Route(
        "scholarship-cycles/<uuid:cycle_id>/state",
        "/api/v1/scholarship-cycles/{cycle_id}/state",
        "scholarship-cycle-state",
        {"POST": views_cycles.change_cycle_state},
    ),
    Route(
        f"{_CYCLE}/rubrics",
        f"{_CYCLE_DOC}/rubrics",
        "scholarship-rubrics",
        {
            "GET": views_rubrics.list_rubrics,
            "POST": views_rubrics.create_rubric,
            "PATCH": views_rubrics.update_rubric,
        },
    ),
    Route(
        f"{_CYCLE}/rubric-preview",
        f"{_CYCLE_DOC}/rubric-preview",
        "scholarship-rubric-preview",
        {"POST": views_rubrics.preview_rubric},
    ),
    Route(
        f"{_CYCLE}/open",
        f"{_CYCLE_DOC}/open",
        "scholarship-cycle-open",
        {"POST": views_rubrics.open_cycle},
    ),
    Route(
        f"{_CYCLE}/rubric-amendments",
        f"{_CYCLE_DOC}/rubric-amendments",
        "scholarship-rubric-amendments",
        {"GET": views_rubrics.list_amendments, "POST": views_rubrics.propose_amendment},
    ),
    Route(
        f"{_CYCLE}/rubric-amendments/<uuid:amendment_id>/approve",
        f"{_CYCLE_DOC}/rubric-amendments/{{amendment_id}}/approve",
        "scholarship-rubric-amendment-approval",
        {"POST": views_rubrics.approve_amendment},
    ),
    Route(
        f"{_CYCLE}/shortlist",
        f"{_CYCLE_DOC}/shortlist",
        "scholarship-shortlist",
        {"GET": views_rubrics.get_shortlist},
    ),
    Route(
        "beneficiaries/<uuid:beneficiary_id>/fact-attestations",
        "/api/v1/beneficiaries/{beneficiary_id}/fact-attestations",
        "scholarship-fact-attestations",
        {"POST": views_rubrics.attest_fact},
    ),
    Route(
        "scholarship-contests",
        "/api/v1/scholarship-contests",
        "scholarship-contests",
        {"GET": views_contests.list_contests},
    ),
    Route(
        "scholarship-contests/<uuid:contest_id>/answer",
        "/api/v1/scholarship-contests/{contest_id}/answer",
        "scholarship-contest-answer",
        {"POST": views_contests.answer_contest},
    ),
    Route(
        f"{_PORTAL}/eligibility-summary",
        f"{_PORTAL_DOC}/eligibility-summary",
        "my-scholarship-eligibility",
        {"GET": views_contests.get_eligibility},
    ),
    Route(
        f"{_PORTAL}/contest",
        f"{_PORTAL_DOC}/contest",
        "my-scholarship-contest",
        {"POST": views_contests.submit_contest},
    ),
    Route(
        "scholarship-summary",
        "/api/v1/scholarship-summary",
        "scholarship-summary",
        {"GET": views_cycles.get_summary},
    ),
    Route(
        "scholarship-applications",
        "/api/v1/scholarship-applications",
        "scholarship-applications",
        {"GET": views_applications.list_applications, "POST": views_applications.create_application},
    ),
    Route(
        _APPLICATION,
        _APPLICATION_DOC,
        "scholarship-application",
        {"GET": views_applications.get_application, "PATCH": views_applications.update_application},
    ),
    Route(
        f"{_APPLICATION}/transition",
        f"{_APPLICATION_DOC}/transition",
        "scholarship-application-transition",
        {"POST": views_applications.transition_application},
    ),
    Route(
        f"{_APPLICATION}/review-assignments",
        f"{_APPLICATION_DOC}/review-assignments",
        "scholarship-review-assignments",
        {"GET": views_reviews.list_assignments, "POST": views_reviews.change_assignment},
    ),
    Route(
        f"{_APPLICATION}/review-assignments/<uuid:assignment_id>/conflict",
        f"{_APPLICATION_DOC}/review-assignments/{{assignment_id}}/conflict",
        "scholarship-review-conflict",
        {"POST": views_reviews.declare_conflict},
    ),
    Route(
        f"{_APPLICATION}/conflict",
        f"{_APPLICATION_DOC}/conflict",
        "scholarship-application-conflict",
        {"POST": views_reviews.recuse_self},
    ),
    Route(
        "review-assignments/<uuid:assignment_id>/reviews",
        "/api/v1/review-assignments/{assignment_id}/reviews",
        "scholarship-reviews",
        {"POST": views_reviews.submit_review},
    ),
    Route(
        f"{_APPLICATION}/decisions",
        f"{_APPLICATION_DOC}/decisions",
        "scholarship-decisions",
        {"GET": views_decisions.list_decisions, "POST": views_decisions.record_decision},
    ),
    Route(
        f"{_APPLICATION}/reconsider",
        f"{_APPLICATION_DOC}/reconsider",
        "scholarship-reconsider",
        {"POST": views_applications.reconsider_application},
    ),
    Route(
        "scholarship-awards",
        "/api/v1/scholarship-awards",
        "scholarship-awards",
        {"GET": views_awards.list_awards, "POST": views_awards.create_award},
    ),
    Route(
        "scholarship-awards/<uuid:award_id>",
        "/api/v1/scholarship-awards/{award_id}",
        "scholarship-award",
        {"GET": views_awards.get_award, "PATCH": views_awards.update_award},
    ),
    Route(
        "scholarship-awards/<uuid:award_id>/transition",
        "/api/v1/scholarship-awards/{award_id}/transition",
        "scholarship-award-transition",
        {"POST": views_awards.transition_award},
    ),
    Route(
        _MINE,
        f"/api/v1/{_MINE}",
        "my-scholarship-applications",
        {"GET": views_portal.list_applications, "POST": views_portal.create_application},
    ),
    Route(
        f"{_MINE}/<uuid:application_id>",
        f"/api/v1/{_MINE}/{{application_id}}",
        "my-scholarship-application",
        {"GET": views_portal.get_application, "PATCH": views_portal.update_application},
    ),
    Route(
        f"{_MINE}/<uuid:application_id>/transition",
        f"/api/v1/{_MINE}/{{application_id}}/transition",
        "my-scholarship-application-transition",
        {"POST": views_portal.transition_application},
    ),
    Route(
        f"{_MINE}/<uuid:application_id>/award-history",
        f"/api/v1/{_MINE}/{{application_id}}/award-history",
        "my-scholarship-award-history",
        {"GET": views_portal.list_award_history},
    ),
)
