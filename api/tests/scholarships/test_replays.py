"""A stored response is sent again only while its case is still open to the caller."""

from __future__ import annotations

from typing import Any

import pytest
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import RoleGrant
from apps.platform.domain.errors import PermissionDeniedError
from apps.platform.models import AuditEvent, IdempotencyRecord
from apps.platform.services import sensitive_reads
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.scholarships.models import ScholarshipConflict
from apps.scholarships.services.replays import confirm_cycle_replay, confirm_replay
from tests.conftest import sign_in
from tests.scholarships.support import REASON, Office, fresh, new_graduate, person, send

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
    with rls_transaction(_system_as(office)):
        ScholarshipConflict.objects.create(
            application=app, user=office.coordinator, declared_by=office.coordinator, reason=REASON
        )
    assert _change(office, client, app, app.version).status_code == 404
    assert _replays() == 0


def _system_as(office: Office) -> Any:
    context = actor_context_for_user(office.coordinator)
    assert context is not None
    return context.as_system()


def test_a_cycle_replay_is_checked_and_audited(office: Office) -> None:
    client = sign_in(office.coordinator)
    body = {"label": "Second intake", "min_required_reviews": 1, "required_checklist_keys": []}
    made = send(client, "POST", "scholarship-cycles", body, key="make")
    assert made.status_code == 201, made.content
    path = f"scholarship-cycles/{made.json()['id']}"
    renamed = send(client, "PATCH", path, {"label": "Third intake"}, version=1, key="rename")
    opened = send(client, "POST", f"{path}/state", {"action": "OPEN"}, version=2, key="open")
    assert (renamed.status_code, opened.status_code) == (200, 200), opened.content
    for number, again in enumerate(
        (
            lambda: send(client, "POST", "scholarship-cycles", body, key="make"),
            lambda: send(client, "PATCH", path, {"label": "Third intake"}, version=1, key="rename"),
            lambda: send(client, "POST", f"{path}/state", {"action": "OPEN"}, version=2, key="open"),
        ),
        start=1,
    ):
        assert again()["Idempotent-Replayed"] == "true"
        assert _replays() == number
    now = timezone.now()
    with pytest.raises(PermissionDeniedError):
        confirm_cycle_replay(person(Role.RECORDS_STEWARD), office.cycle.pk, now=now)
    assert _replays() == 3


def test_a_recusal_replay_still_needs_a_place_on_the_programme(office: Office) -> None:
    app, now = office.under_review(), timezone.now()
    confirm_replay(office.reviewer, app.pk, is_own_recusal=True, now=now)
    with pytest.raises(PermissionDeniedError):
        confirm_replay(person(Role.SCHOOL_LIAISON), app.pk, is_own_recusal=True, now=now)
    assert _replays() == 1


def test_a_graduates_replay_ends_with_their_access(office: Office) -> None:
    client = sign_in(office.graduate.user)
    body = {"cycle_id": office.cycle.pk, "graduate_id": office.graduate.id, "course_label": "BSc Law"}
    first = send(client, "POST", "me/scholarship-applications", body, key="apply")
    assert first.status_code == 201, first.content
    assert send(client, "POST", "me/scholarship-applications", body, key="apply").json() == first.json()
    other = new_graduate().id
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=office.graduate.user).update(scope_id=other)
    assert send(client, "POST", "me/scholarship-applications", body, key="apply").status_code == 404


def test_stored_responses_hold_no_free_text(office: Office) -> None:
    app = office.submitted()
    _change(office, sign_in(office.coordinator), app, app.version)
    with rls_transaction(SYSTEM_CONTEXT):
        bodies = [str(record.response_body) for record in IdempotencyRecord.objects.all()]
    assert bodies
    assert not any(text in body for body in bodies for text in ("BSc Law", REASON, office.graduate.name))
