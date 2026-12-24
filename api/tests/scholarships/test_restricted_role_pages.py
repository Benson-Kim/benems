"""The staff pages served as a database role that row-level security binds, as the running server's is.

People cannot read each other's accounts there, so a page that joins them would lose the rows it lists."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.scholarships.services.queries import person_name
from tests.conftest import sign_in
from tests.scholarships.support import Office, award_of, fresh, person, send

pytestmark = [pytest.mark.django_db, pytest.mark.production_database]
STAFF_LIST = "/api/v1/scholarship-applications"


@pytest.fixture
def served(production_database: None, served_as_probe: Callable[[], None]) -> Callable[[], None]:
    return served_as_probe


@pytest.mark.usefixtures("decisions_open")
def test_a_case_names_everyone_who_worked_on_it(office: Office, served: Callable[[], None]) -> None:
    app = office.approved()
    office.award(app)
    award = award_of(app)
    client = sign_in(office.coordinator)
    served()

    def read(path: str) -> Any:
        response = client.get(path)
        assert response.status_code == 200, response.content
        return response.json()

    case = read(f"{STAFF_LIST}/{app.pk}")
    assert [row["reviewer_name"] for row in case["assignments"]] == [person_name(office.reviewer)]
    assert [row["reviewer_name"] for row in case["reviews"]] == [person_name(office.reviewer)]
    assert case["revisions"]
    assert all(row["created_by_name"] for row in case["revisions"])
    decisions = read(f"{STAFF_LIST}/{app.pk}/decisions")["items"]
    assert [row["decided_by_name"] for row in decisions] == [person_name(office.approver)]
    history = read(f"/api/v1/scholarship-awards/{award.pk}")["history"]
    assert [row["actor_name"] for row in history] == [person_name(office.coordinator)]


def test_reviewers_can_be_chosen_assigned_and_counted(office: Office, served: Callable[[], None]) -> None:
    app = office.submitted()
    second: AppUser = person(Role.SCHOLARSHIP_REVIEWER)
    client = sign_in(office.coordinator)
    served()
    path = f"{STAFF_LIST}/{app.pk}/review-assignments"
    eligible = {row["user_id"] for row in client.get(path).json()["eligible_reviewers"]}
    assert {str(office.reviewer.pk), str(second.pk)} <= eligible

    body = {"action": "ASSIGN", "reviewer_id": str(second.pk)}
    done = send(client, "POST", path.removeprefix("/api/v1/"), body, version=fresh(app).version)
    assert done.status_code in {200, 201}, done.content
    assert [row["reviewer_name"] for row in client.get(path).json()["items"]] == [person_name(second)]
    workload = client.get("/api/v1/scholarship-summary").json()["workload"]
    assert [(row["reviewer_name"], row["open_assignments"]) for row in workload] == [(person_name(second), 1)]
