"""A retried write is answered only while its case is still open to the caller, and stores nothing but an id."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.models import AuditEvent, IdempotencyRecord
from apps.platform.services import sensitive_reads
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.domain.enums import ApplicationCommand
from apps.scholarships.models import ScholarshipCycle
from apps.scholarships.services import applications, replays
from tests.conftest import sign_in
from tests.scholarships.support import (
    ASSESSMENT,
    GATES,
    PARAMETERS,
    REASON,
    Office,
    add_conflict,
    assignment_of,
    draft_rules,
    fresh,
    link_graduate,
    match,
    new_graduate,
    person,
    send,
    set_status,
)
from tests.test_retried_writes import retried_routes

pytestmark = pytest.mark.django_db


def _replays() -> int:
    with rls_transaction(SYSTEM_CONTEXT):
        return AuditEvent.objects.filter(action="scholarship.replay").count()


def _change(office: Office, client: Any, app: Any, version: int) -> Any:
    body = {"course_label": "BSc Law", "summary": REASON}
    return send(client, "PATCH", f"scholarship-applications/{app.pk}", body, version=version, key="same-key")


def test_a_replay_is_checked_audited_and_carries_the_version(office: Office) -> None:
    app = office.submitted()
    client = sign_in(office.coordinator)
    seen: list[sensitive_reads.SensitiveRead] = []
    first = _change(office, client, app, app.version)
    assert first.status_code == 200, first.content
    previous = sensitive_reads.register_sensitive_read_guard(seen.append)
    try:
        again = _change(office, client, app, app.version)
    finally:
        sensitive_reads.register_sensitive_read_guard(previous)
    assert again["Idempotent-Replayed"] == "true"
    assert again.json() == first.json()
    assert again["ETag"] == first["ETag"]
    assert [read.record_ids for read in seen] == [(str(app.pk),)]
    assert _replays() == 1
    assert fresh(app).current_revision == 2


def test_a_replay_is_refused_once_the_case_is_closed_to_the_caller(office: Office) -> None:
    app = office.submitted()
    client = sign_in(office.coordinator)
    assert _change(office, client, app, app.version).status_code == 200
    add_conflict(app, office.coordinator)
    assert _change(office, client, app, app.version).status_code == 404
    assert _replays() == 0


def test_a_cycle_replay_is_checked_and_audited(office: Office) -> None:
    client = sign_in(office.coordinator)
    body = {"label": "Second intake", "min_required_reviews": 1, "required_checklist_keys": []}

    def make() -> Any:
        return send(client, "POST", "scholarship-cycles", body, key="make")

    made = make()
    assert made.status_code == 201, made.content
    path = f"scholarship-cycles/{made.json()['id']}"

    def rename() -> Any:
        return send(client, "PATCH", path, {"label": "Third intake"}, version=1, key="rename")

    def open_it() -> Any:
        body = {"rubric_id": rubric.pk, "rubric_version": rubric.version}
        return send(client, "POST", f"{path}/open", body, version=2, key="open")

    rubric = draft_rules(ScholarshipCycle.objects.get(pk=made.json()["id"]))
    renamed, opened = rename(), open_it()
    assert (renamed.status_code, opened.status_code) == (200, 200), opened.content
    for number, again in enumerate((make, rename, open_it), start=1):
        assert again()["Idempotent-Replayed"] == "true"
        assert _replays() == number
    now = timezone.now()
    with pytest.raises(PermissionDeniedError):
        replays.cycle_again(person(Role.RECORDS_STEWARD), office.cycle.pk, now=now)
    assert _replays() == 3


def test_a_recusal_replay_still_needs_a_place_on_the_programme(office: Office) -> None:
    app, now = office.under_review(), timezone.now()
    liaison = person(Role.SCHOOL_LIAISON)
    for user in (office.reviewer, liaison):
        add_conflict(app, user)
    replays.recusal_again(office.reviewer, app.pk, now=now)
    with pytest.raises(PermissionDeniedError):
        replays.recusal_again(liaison, app.pk, now=now)
    with pytest.raises(NotFoundError):
        replays.recusal_again(office.approver, app.pk, now=now)
    assert _replays() == 1


@pytest.mark.parametrize("route", ["assignment", "own"])
def test_retrying_ones_own_conflict_tells_nothing_that_happened_since(office: Office, route: str) -> None:
    app = office.ready()
    client, path = sign_in(office.reviewer), f"scholarship-applications/{app.pk}"
    body: dict[str, Any] = {"reason": "We are related."}
    version = app.version
    if route == "assignment":
        assignment = assignment_of(app, office.reviewer)
        path, version = f"{path}/review-assignments/{assignment.pk}", assignment.version
        body["expected_application_version"] = app.version

    def declare() -> Any:
        return send(client, "POST", f"{path}/conflict", body, version=version, key="declare")

    first = declare()
    assert first.status_code == 201, first.content
    current = fresh(app)
    applications.transition_application(
        office.coordinator,
        app.pk,
        ApplicationCommand.WITHDRAW,
        as_graduate=False,
        reason=REASON,
        expected=match(current.version),
        now=timezone.now(),
    )
    seen: list[sensitive_reads.SensitiveRead] = []
    previous = sensitive_reads.register_sensitive_read_guard(seen.append)
    try:
        again = declare()
    finally:
        sensitive_reads.register_sensitive_read_guard(previous)
    assert (again.status_code, again.json(), again["ETag"]) == (201, first.json(), first["ETag"])
    assert [read.record_ids for read in seen] == [(str(app.pk),)]


@pytest.mark.usefixtures("decisions_open")
def test_every_write_answers_a_retry_the_same_and_stores_only_an_id(office: Office) -> None:
    people = (office.coordinator, office.reviewer, office.approver, office.graduate.user)
    coordinator, reviewer, approver, graduate = people
    clients = {user.pk: sign_in(user) for user in people}
    used: set[str] = set()

    def twice(user: AppUser, method: str, path: str, body: object, version: int | None = None) -> Any:
        key = uuid.uuid4().hex
        first, again = (send(clients[user.pk], method, path, body, version=version, key=key) for _ in range(2))
        assert first.status_code in (200, 201), (path, first.content)
        assert (again.status_code, again.json()) == (first.status_code, first.json())
        assert again.headers.get("ETag") == first.headers.get("ETag")
        assert again["Idempotent-Replayed"] == "true"
        used.add(f"{first.resolver_match.url_name}:{method}")
        return first.json()

    made = twice(coordinator, "POST", "scholarship-cycles", {"label": "Second intake", "min_required_reviews": 1})
    cycle = f"scholarship-cycles/{made['id']}"
    twice(coordinator, "PATCH", cycle, {"label": "Third intake"}, 1)
    author = person(Role.SCHOLARSHIP_COORDINATOR)
    clients[author.pk] = sign_in(author)
    written = {"gates": GATES, "parameters": PARAMETERS, "dpia_reference_code": ASSESSMENT}
    drafted = twice(author, "POST", f"{cycle}/rubrics", written)
    drafted = twice(author, "PATCH", f"{cycle}/rubrics", written, drafted["version"])
    opening = {"rubric_id": drafted["id"], "rubric_version": drafted["version"]}
    opened = twice(coordinator, "POST", f"{cycle}/open", opening, 2)
    amended = {
        **written,
        "gates": {"op": "eq", "fact": "beneficiary.status", "value": "Inactive"},
        "board_justification": REASON,
    }
    proposed = twice(author, "POST", f"{cycle}/rubric-amendments", amended, opened["version"])
    approve = f"{cycle}/rubric-amendments/{proposed['id']}/approve"
    twice(coordinator, "POST", approve, {}, proposed["version"])
    version = clients[coordinator.pk].get(f"/api/v1/{cycle}").json()["version"]
    twice(coordinator, "POST", f"{cycle}/state", {"action": "CLOSE"}, version)

    apply = {"cycle_id": office.cycle.pk, "graduate_id": office.graduate.id, "course_label": "BSc Law"}
    own = twice(graduate, "POST", "me/scholarship-applications", apply)
    mine = f"me/scholarship-applications/{own['id']}"
    own = twice(graduate, "PATCH", mine, {"course_label": "BSc Nursing", "summary": REASON}, own["version"])
    twice(graduate, "POST", f"{mine}/transition", {"action": "SUBMIT"}, own["version"])

    one = f"scholarship-applications/{own['id']}"
    version = clients[coordinator.pk].get(f"/api/v1/{one}").json()["version"]
    assign = {"action": "ASSIGN", "reviewer_id": reviewer.pk}
    assigned = twice(coordinator, "POST", f"{one}/review-assignments", assign, version)
    recommend = {
        "recommendation": "AWARD",
        "rationale": REASON,
        "case_revision": own["current_revision"],
        "expected_application_version": assigned["application_version"],
    }
    path = f"review-assignments/{assigned['assignment_id']}/reviews"
    reviewed = twice(reviewer, "POST", path, recommend, assigned["assignment_version"])
    decide = {
        "outcome": "APPROVED",
        "reason": REASON,
        "case_revision": own["current_revision"],
        "supporting_review_id": reviewed["id"],
    }
    decided = twice(approver, "POST", f"{one}/decisions", decide, reviewed["application_version"])
    give = {"application_id": own["id"], "reason": REASON}
    given = twice(coordinator, "POST", "scholarship-awards", give, decided["version"])
    award = f"scholarship-awards/{given['id']}"
    changed = twice(coordinator, "PATCH", award, {"conditions": "Pass each term."}, given["version"])
    twice(coordinator, "POST", f"{award}/transition", {"action": "CANCEL", "reason": REASON}, changed["version"])
    version = clients[approver.pk].get(f"/api/v1/{one}").json()["version"]
    twice(approver, "POST", f"{one}/reconsider", {"reason": REASON, "award_action": "CANCEL"}, version)

    other = new_graduate()
    enter = {"cycle_id": office.cycle.pk, "graduate_id": other.id, "course_label": "BSc Law"}
    entered = twice(coordinator, "POST", "scholarship-applications", enter)
    two = f"scholarship-applications/{entered['id']}"
    entered = twice(coordinator, "PATCH", two, {"course_label": "BSc Physics", "summary": REASON}, entered["version"])
    entered = twice(coordinator, "POST", f"{two}/transition", {"action": "SUBMIT"}, entered["version"])
    assigned = twice(coordinator, "POST", f"{two}/review-assignments", assign, entered["version"])
    declare = {"reason": REASON, "expected_application_version": assigned["application_version"]}
    path = f"{two}/review-assignments/{assigned['assignment_id']}/conflict"
    declared = twice(reviewer, "POST", path, declare, assigned["assignment_version"])
    twice(approver, "POST", f"{two}/conflict", {"reason": REASON}, declared["application_version"])

    third = new_graduate()
    set_status(third.id, "Inactive")
    refused = office.submitted(third)
    clients[third.user.pk] = sign_in(third.user)
    vouch = {"fact_key": "attestation.fee_need_band", "value": "full", "effective_on": "2026-01-05"}
    twice(coordinator, "POST", f"beneficiaries/{third.id}/fact-attestations", vouch)
    shown = clients[third.user.pk].get(f"/api/v1/portal/scholarship-applications/{refused.pk}/eligibility-summary")
    ask = {"evaluation_id": shown.json()["evaluation_id"], "reasons": ["RECORD_STATUS"], "statement": REASON}
    asked = twice(third.user, "POST", f"portal/scholarship-applications/{refused.pk}/contest", ask)
    answer = {"outcome": "upheld", "note": REASON}
    twice(approver, "POST", f"scholarship-contests/{asked['id']}/answer", answer, asked["version"])

    assert used == retried_routes(scholarships=True)
    with rls_transaction(SYSTEM_CONTEXT):
        bodies = list(IdempotencyRecord.objects.values_list("response_body", flat=True))
    assert len(bodies) == len(used) + 1
    assert all(body.keys() <= {"id"} for body in bodies), bodies


def test_a_graduates_replay_ends_with_their_access(office: Office) -> None:
    client = sign_in(office.graduate.user)
    body = {"cycle_id": office.cycle.pk, "graduate_id": office.graduate.id, "course_label": "BSc Law"}
    first = send(client, "POST", "me/scholarship-applications", body, key="apply")
    assert first.status_code == 201, first.content
    assert send(client, "POST", "me/scholarship-applications", body, key="apply").json() == first.json()
    with rls_transaction(SYSTEM_CONTEXT):
        [kept] = IdempotencyRecord.objects.filter(key="apply").values_list("response_body", flat=True)
    assert kept == {"id": first.json()["id"]}
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=office.graduate.user).update(revoked_at=timezone.now())
    link_graduate(office.graduate.user, new_graduate().id)
    refused = send(client, "POST", "me/scholarship-applications", body, key="apply")
    assert refused.status_code == 409
    assert first.json()["id"] not in refused.content.decode()


def test_a_graduates_retry_is_answered_with_the_application_as_it_is_now(office: Office) -> None:
    client = sign_in(office.graduate.user)
    body = {"cycle_id": office.cycle.pk, "graduate_id": office.graduate.id, "course_label": "BSc Law"}
    first = send(client, "POST", "me/scholarship-applications", body, key="apply")
    path = f"me/scholarship-applications/{first.json()['id']}/transition"

    def submit() -> Any:
        return send(client, "POST", path, {"action": "SUBMIT"}, version=first.json()["version"], key="submit")

    submitted = submit()
    assert submitted.status_code == 200, submitted.content
    again = send(client, "POST", "me/scholarship-applications", body, key="apply")
    assert (again.status_code, again["Idempotent-Replayed"]) == (201, "true")
    assert again.json() == submitted.json()
    assert again["ETag"] == submitted["ETag"]
    assert submit().json() == submitted.json()
    assert _replays() == 2


def test_stored_responses_hold_no_free_text(office: Office) -> None:
    app = office.submitted()
    _change(office, sign_in(office.coordinator), app, app.version)
    with rls_transaction(SYSTEM_CONTEXT):
        bodies = [str(record.response_body) for record in IdempotencyRecord.objects.all()]
    assert bodies
    assert not any(text in body for body in bodies for text in ("BSc Law", REASON, office.graduate.name))
