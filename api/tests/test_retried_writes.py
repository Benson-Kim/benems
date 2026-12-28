"""A retried write: nothing personal is stored for it, and its answer is read again under today's access."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.exports.domain.datasets import RowScope
from apps.identity.api.decorators import IDEMPOTENT, RECALLS
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.platform.domain.errors import DomainError
from apps.platform.models import IdempotencyRecord
from apps.platform.services.personal_data import ERASED_TEXT
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import SensitiveRead, register_sensitive_read_guard
from apps.retention.services.subject_keys import destroy_subject_key
from config.routes import api_routes
from tests import file_world
from tests.conftest import change_account
from tests.people import (
    graduate_account,
    new_beneficiary,
    new_graduate,
    new_school,
    replace_access,
    send,
    signed_in,
    staff,
)
from tests.stored_files import InMemoryFiles

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
REMARK = "Lives with an aunt"
RELEASED = ("/api/v1/documents", "/api/v1/exports", "/api/v1/publications")
TEAMS = ("/api/v1/team-members", "/api/v1/duties", "/api/v1/tasks")
FINANCE = ("/api/v1/finance/",)
COMMITTEES = (
    "/api/v1/workspaces",
    "/api/v1/collaboration-links",
    "/api/v1/coordination",
    "/api/v1/majority-transitions",
    "/api/v1/portal/adult-consent",
    "/api/v1/safeguarding-appointments",
)
SURVEYS = ("/api/v1/survey-builder", "/api/v1/survey-campaigns", "/api/v1/survey-submissions")
HERE = ("/api/v1/schools", "/api/v1/beneficiar", "/api/v1/education", "/api/v1/surveys", "/api/v1/transcripts")


class Twice:
    """Sends every write twice with one key, and checks that the second answer says what the first did."""

    def __init__(self, client: Client) -> None:
        self.client = client
        self.used: set[str] = set()

    def __call__(self, path: str, body: object | None = None, **options: Any) -> Any:
        key = uuid.uuid4().hex
        first, again = (send(self.client, f"/api/v1/{path}", body, key=key, **options) for _ in range(2))
        assert first.status_code in (200, 201), (path, first.content)
        assert (again.status_code, again.json()) == (first.status_code, first.json()), path
        assert again.headers.get("ETag") == first.headers.get("ETag"), path
        assert again["Idempotent-Replayed"] == "true"
        assert "Idempotent-Replayed" not in first
        self.used.add(first.resolver_match.url_name + ":" + first.request["REQUEST_METHOD"])
        return first.json()


def stored() -> list[Any]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(IdempotencyRecord.objects.values_list("response_body", flat=True))


def retried_routes(under: tuple[str, ...] = (), *, scholarships: bool = False) -> set[str]:
    """Those under the given addresses, those of scholarships, or those that no other test of retries covers."""
    return {
        f"{route.name}:{method}"
        for route in api_routes()
        for method, view in route.methods.items()
        if getattr(view, RECALLS, False)
        and route.openapi_path.startswith(under or (*RELEASED, *TEAMS, *FINANCE, *COMMITTEES, *SURVEYS)) is bool(under)
        and ("scholarship" in route.name) is scholarships
        # Mission trips, events and donors have their own tests of this kind beside their other tests.
        and not view.__module__.startswith(("apps.missions.", "apps.donors."))
    }


def test_no_endpoint_about_a_beneficiary_or_a_released_file_stores_its_answer() -> None:
    kept = {
        f"{method} {route.openapi_path}"
        for route in api_routes()
        for method, view in route.methods.items()
        if getattr(view, IDEMPOTENT, False) and not getattr(view, RECALLS, False)
    }
    # Planned contacts answer with how many were recorded and name nobody.
    assert {
        item
        for item in kept
        if item.split(" ")[1].startswith((*HERE, *RELEASED, *FINANCE, *COMMITTEES, *SURVEYS, "/api/v1/threads"))
    } == {"POST /api/v1/coordination/contacts"}
    # A deletion answers with nothing.
    assert {item for item in kept if item.split(" ")[1].startswith(TEAMS)} == {
        "DELETE /api/v1/team-members/{member_id}"
    }
    # What a person sends from their own portal is theirs too.
    assert not {item for item in kept if "/me/" in item and "session" not in item}
    assert not {item for item in kept if "scholarship" in item or "review-assignment" in item}


@pytest.mark.security_authz
def test_every_write_answers_a_retry_the_same_and_stores_only_an_id(stored_files: InMemoryFiles) -> None:
    office = Twice(signed_in(staff(Role.SYSTEM_ADMIN)))
    school = office("schools", {"code": "LAKE", "name": "Lakeside School", "category": "County"})
    one = f"schools/{school['id']}"
    office(one, {"county": "Kisumu"}, version=1, method="patch")
    office(f"{one}/archive", {"reason": "Closed"}, version=2)
    office(f"{one}/restore", {}, version=3)

    row = office("beneficiaries", {"school_id": school["id"], "full_name": "Baraka Example", "stage": "Graduate"})
    one = f"beneficiaries/{row['id']}"
    office(one, {"county": "Kisumu"}, version=1, method="patch")
    office(f"{one}/status", {"status": "On Hold", "note": REMARK}, version=2)
    office(f"{one}/archive", {"reason": "Left"}, version=3)
    office(f"{one}/restore", {}, version=4)
    account = graduate_account()
    office(f"{one}/account", {"user_id": str(account.pk)}, version=5)
    office(f"{one}/account/unlink", {}, version=6)

    member = office(f"{one}/family", {"full_name": "Zawadi Example", "relationship": "Aunt", "notes": REMARK})
    relative = f"{one}/family/{member['id']}"
    office(relative, {"phone": "0700"}, version=1, method="patch")
    office(f"{relative}/primary-contact", {}, version=2)
    office(f"{relative}/archive", {"reason": "Entered twice"}, version=3)
    office(f"{relative}/restore", {}, version=4)
    note = office(f"{one}/notes", {"body": REMARK, "audience": "all_staff"})
    office(f"{one}/notes/{note['id']}/archive", {"reason": "Mistake"}, version=1)

    terms = f"education/{row['id']}/records"
    term = office(terms, {"academic_year": "2025", "term": "Term 1", "level": "Form 2", "notes": REMARK})
    fixed = office(f"{terms}/{term['id']}/correct", {"level": "Form 3", "reason": REMARK}, version=1)
    office(f"{terms}/{fixed['id']}/withdraw", {"reason": REMARK}, version=2)
    office(f"education/{row['id']}/graduate-profile", {"kcse_year": 2020})
    office(f"education/{row['id']}/graduate-profile", {"kcse_year": 2021}, version=1, method="patch")
    seen = office(f"{one}/observations", {"tone": "positive", "title": "Helps others", "description": REMARK})
    office(f"{one}/observations/{seen['id']}/archive", {"reason": "Mistake"}, version=1)

    user, graduate = new_graduate(new_school())
    portal = Twice(signed_in(user))
    survey = office("surveys", {"beneficiary_id": str(graduate.pk), "instrument_id": "INS-CHECKIN"})
    office(f"surveys/{survey['id']}/notes", {"body": REMARK})
    answers = {"work": "4", "goal": "Finish my course", "support": REMARK}
    portal(f"me/surveys/{survey['id']}/submit", {"answers": answers}, version=1)
    for period in ("Semester 1", "Semester 2"):
        body = {"institution": "Example College", "year": 2025, "period": period}
        sent = portal("me/transcripts", {**body, "document_id": str(stored_files.upload(user.pk))})
        office(f"transcripts/{sent['id']}/notes", {"body": REMARK})
        if period == "Semester 1":
            office(f"transcripts/{sent['id']}/verify", {}, version=1)
        else:
            office(f"transcripts/{sent['id']}/return", {"reason": REMARK}, version=1)

    thread = office("threads", {"beneficiary_id": str(graduate.pk), "subject": "Welcome", "body": REMARK})
    office(f"threads/{thread['id']}/messages", {"body": REMARK})
    own = portal("me/threads", {"subject": "Fees", "body": REMARK})
    portal(f"me/threads/{own['id']}/messages", {"body": REMARK})
    portal(f"me/threads/{own['id']}", {"archived": True}, method="patch")

    steward = Twice(signed_in(staff(Role.RECORDS_STEWARD)))
    for decision, remark in (("reject", {"note": "Different people"}), ("approve", {})):
        source, target = (new_beneficiary(graduate.school) for _ in range(2))
        asked = steward(
            f"beneficiaries/{source.pk}/merge-requests",
            {"target_id": str(target.pk), "source_version": 1, "target_version": 1, "reason": REMARK},
        )
        office(f"beneficiary-merge-requests/{asked['id']}/{decision}", remark)

    assert office.used | portal.used | steward.used == retried_routes()
    bodies = stored()
    assert len(bodies) > 40
    assert all(set(body) <= {"id"} for body in bodies), bodies
    assert REMARK not in json.dumps(bodies)


@pytest.mark.security_authz
def test_a_retry_after_access_ended_returns_nothing() -> None:
    school, elsewhere = new_school(), new_school()
    steward, row = staff(Role.RECORDS_STEWARD, school), new_beneficiary(school)
    client, path = signed_in(steward), f"/api/v1/beneficiaries/{row.pk}/family"
    body = {"full_name": "Zawadi Example", "relationship": "Aunt"}
    assert send(client, path, body, key="once").status_code == 201
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(school=elsewhere)
    moved = send(client, path, body, key="once")
    assert (moved.status_code, "Zawadi" in moved.content.decode()) == (404, False)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(school=school)
    replace_access(steward, Role.SCHOOL_LIAISON, school)
    assert send(client, path, body, key="once").status_code == 403


@pytest.mark.security_authz
def test_a_retry_from_the_portal_stops_when_the_account_is_unlinked() -> None:
    user, row = new_graduate(new_school())
    client, body = signed_in(user), {"subject": "Fees", "body": REMARK}
    assert send(client, "/api/v1/me/threads", body, key="once").status_code == 201
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(user=None)
    again = send(client, "/api/v1/me/threads", body, key="once")
    assert (again.status_code, "Fees" in again.content.decode()) == (404, False)


class BudgetSpent(DomainError):
    status_code = 428
    code = "access_budget_exceeded"


@pytest.fixture
def guard() -> Any:
    """Installs a guard for the rest of the test."""
    installed = []

    def install(guard: Callable[[SensitiveRead], None]) -> None:
        installed.append(register_sensitive_read_guard(guard))

    yield install
    if installed:
        register_sensitive_read_guard(installed[0])


@pytest.mark.security_authz
def test_a_retry_counts_as_a_read_and_may_be_refused(guard: Callable[..., None]) -> None:
    row, client = new_beneficiary(new_school()), signed_in(staff(Role.RECORDS_STEWARD))
    path, body = f"/api/v1/beneficiaries/{row.pk}/family", {"full_name": "Zawadi Example", "relationship": "Aunt"}
    made = send(client, path, body, key="once").json()
    reads: list[SensitiveRead] = []
    guard(reads.append)
    assert send(client, path, body, key="once").json() == made
    assert [(read.resource_type, read.record_ids) for read in reads] == [("family_member", (made["id"],))]

    def refuse(_: SensitiveRead) -> None:
        raise BudgetSpent("Too many records.")

    guard(refuse)
    refused = send(client, path, body, key="once")
    assert (refused.status_code, refused.json()["error"]["code"]) == (428, "access_budget_exceeded")
    assert client.get(path).status_code == 428


@pytest.mark.security_authz
def test_a_retry_cannot_bring_back_text_that_was_erased() -> None:
    row, client = new_beneficiary(new_school()), signed_in(staff(Role.SYSTEM_ADMIN))
    thread = send(client, "/api/v1/threads", {"beneficiary_id": str(row.pk), "subject": "Hi", "body": "Hello"}).json()
    path, body = f"/api/v1/threads/{thread['id']}/messages", {"body": REMARK}
    assert send(client, path, body, key="once").json()["body"] == REMARK
    destroy_subject_key("beneficiary", row.pk, now=timezone.now())
    assert send(client, path, body, key="once").json()["body"] == ERASED_TEXT


def test_a_retry_returns_the_record_as_it_is_by_then() -> None:
    row, client = new_beneficiary(new_school()), signed_in(staff(Role.RECORDS_STEWARD))
    path = f"/api/v1/beneficiaries/{row.pk}"
    send(client, path, {"county": "Kisumu"}, version=1, method="patch", key="once")
    send(client, path, {"county": "Nakuru"}, version=2, method="patch")
    again = send(client, path, {"county": "Kisumu"}, version=1, method="patch", key="once")
    assert (again.json()["county"], again["ETag"], again["Idempotent-Replayed"]) == ("Nakuru", '"3"', "true")


@pytest.fixture
def dataset() -> Iterator[file_world.People]:
    with file_world.people() as rows:
        yield rows


@pytest.fixture
def figures() -> Iterator[None]:
    with file_world.graduates() as source:
        source.set(class_of_2020=9, class_of_2021=8)
        yield


DOCUMENT = {"purpose": "report_card", "file_name": "Report.pdf", "scope_type": "ORGANIZATION"}
EXPORT = {"dataset": "test-people", "format": "csv", "purpose": "Annual report to the board"}
FIGURES = {"source": "test-graduates"}


@pytest.mark.security_authz
def test_every_write_about_files_exports_and_figures_keeps_only_an_id(
    dataset: file_world.People, figures: None
) -> None:
    dataset.fill(101, prefix=REMARK)
    steward = Twice(signed_in(staff(Role.RECORDS_STEWARD)))
    admin = Twice(signed_in(staff(Role.SYSTEM_ADMIN)))
    steward("documents", DOCUMENT)
    for decision in ("approve", "decline"):
        waiting = steward("exports", {**EXPORT, "purpose": f"{REMARK} for the board"})
        admin(f"exports/{waiting['id']}/{decision}", {"note": REMARK})
    editor = Twice(signed_in(staff(Role.CONTENT_EDITOR)))
    approver = Twice(signed_in(staff(Role.CONTENT_APPROVER)))
    approver(f"publications/{editor('publications', FIGURES)['id']}/publish", {})
    editor(f"publications/{editor('publications', FIGURES)['id']}/discard", {})

    assert steward.used | admin.used | editor.used | approver.used == retried_routes(RELEASED)
    bodies = stored()
    assert len(bodies) == 9
    assert all(set(body) == {"id"} for body in bodies), bodies


class Written:
    """One write of each kind about files, exports and figures, ready to be sent again."""

    def __init__(self, dataset: file_world.People) -> None:
        self.school = new_school()
        dataset.fill(101, RowScope(ScopeType.SCHOOL, self.school.pk))
        self.steward = staff(Role.RECORDS_STEWARD, self.school)
        self.admin = staff(Role.SYSTEM_ADMIN, self.school)
        self.editor, self.approver = staff(Role.CONTENT_EDITOR), staff(Role.CONTENT_APPROVER)
        self.clients = {user.pk: signed_in(user) for user in (self.steward, self.admin, self.editor, self.approver)}
        self.sent: list[tuple[AppUser, str, dict[str, Any], str]] = []
        place = {"scope_type": "SCHOOL", "scope_id": str(self.school.pk)}
        self._write(self.steward, "documents", {**DOCUMENT, **place})
        for decision in ("approve", "decline"):
            export = self._write(self.steward, "exports", {**EXPORT, "purpose": f"To {decision} this time"})
            self._write(self.admin, f"exports/{export}/{decision}", {"note": "Seen by both of us"})
        self._write(self.approver, f"publications/{self._write(self.editor, 'publications', FIGURES)}/publish", {})
        draft = self._write(self.editor, "publications", FIGURES)
        self._write(self.editor, f"publications/{draft}/discard", {})

    def _write(self, user: AppUser, path: str, body: dict[str, Any]) -> str:
        key = uuid.uuid4().hex
        made = send(self.clients[user.pk], f"/api/v1/{path}", body, key=key)
        assert made.status_code in (200, 201), (path, made.content)
        self.sent.append((user, path, body, key))
        return str(made.json()["id"])

    def again(self) -> dict[str, set[int]]:
        """The statuses each person gets for sending all their writes again. A refusal says nothing else."""
        found: dict[str, set[int]] = {}
        for user, path, body, key in self.sent:
            answer = send(self.clients[user.pk], f"/api/v1/{path}", body, key=key)
            assert ("error" in answer.json()) is ("id" not in answer.json()) is (answer.status_code >= 400)
            found.setdefault(path.split("/")[0] + ":" + user.display_name, set()).add(answer.status_code)
        return found


@pytest.fixture
def written(dataset: file_world.People, figures: None) -> Written:
    return Written(dataset)


@pytest.mark.security_authz
def test_a_retry_about_a_file_an_export_or_figures_follows_todays_access(written: Written) -> None:
    assert written.again() == {
        "documents:Records steward person": {201},
        "exports:Records steward person": {201},
        "exports:System Admin person": {200},
        "publications:Content editor person": {200, 201},
        "publications:Content approver person": {200},
    }
    elsewhere = new_school()
    for user in (written.steward, written.admin, written.editor, written.approver):
        replace_access(user, Role(user.display_name.removesuffix(" person")), elsewhere)
    # The first answer belongs to the access it was sent under, so other access gets none of it.
    assert set().union(*written.again().values()) == {409}


@pytest.mark.security_authz
def test_a_closed_account_gets_no_retry_about_a_file_an_export_or_figures(written: Written) -> None:
    for user in (written.steward, written.admin, written.editor, written.approver):
        change_account(user, is_active=False)
    assert set().union(*written.again().values()) == {401}


@pytest.mark.security_authz
def test_a_retry_about_a_file_an_export_or_figures_counts_as_a_read(
    written: Written, guard: Callable[..., None]
) -> None:
    reads: list[SensitiveRead] = []
    guard(reads.append)
    written.again()
    assert [read.resource_type for read in reads] == ["document", *["export"] * 4, *["publication"] * 4]

    def refuse(_: SensitiveRead) -> None:
        raise BudgetSpent("Too many records.")

    guard(refuse)
    assert set().union(*written.again().values()) == {428}
