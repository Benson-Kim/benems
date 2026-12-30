"""Whose names the people who give access can read, and that nobody can page through every account."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.identity.api.views.accounts import SEARCHES_PER_HOUR
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services import account_names
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import post, sign_in
from tests.people import holder_of, new_account, new_graduate, new_school

pytestmark = pytest.mark.django_db

ACCESS_LISTS = RULES[Action.ACCESS_VIEW].roles
SEES_ADDRESSES = {Role.SYSTEM_ADMIN, Role.ACCESS_ADMINISTRATOR, Role.LEADERSHIP_COORDINATOR}
GIVES_ACCESS = {Role.SYSTEM_ADMIN, Role.ACCESS_ADMINISTRATOR}
ASK = {"kind": "access", "reason": "I help at the school this term.", "path": "/events/42", "refusal": ""}


def _young_graduate() -> AppUser:
    person, record = new_graduate(new_school(), "Zuri Young")
    with rls_transaction(SYSTEM_CONTEXT):
        born = timezone.localdate() - timedelta(days=16 * 365)
        type(record)._default_manager.filter(pk=record.pk).update(date_of_birth=born, birth_year=born.year)
    return person


def _find(reader: AppUser, text: str) -> Any:
    return sign_in(reader).get("/api/v1/accounts", {"search": text})


def test_the_rules_name_the_agreed_roles() -> None:
    assert set(RULES[Action.ACCESS_VIEW_EMAILS].roles) == SEES_ADDRESSES
    assert set(RULES[Action.ACCESS_GRANT].roles) == GIVES_ACCESS
    assert set(ACCESS_LISTS) == SEES_ADDRESSES | {Role.TECHNICAL_OPERATOR}


@pytest.mark.parametrize("role", sorted(ACCESS_LISTS))
def test_the_list_of_grants_names_the_holder(role: Role) -> None:
    person = _young_graduate()
    answer = sign_in(holder_of(role)).get("/api/v1/grants", {"user_id": str(person.pk)}).json()
    (row,) = answer["items"]
    assert row["user_name"] == person.display_name
    assert row["user_email"] == (person.email if role in SEES_ADDRESSES else None)
    about_the_person = {name for name in row if name.startswith("user_")}
    assert about_the_person == {"user_id", "user_name", "user_email"}


@pytest.mark.parametrize("role", sorted(set(Role) - set(ACCESS_LISTS)))
def test_nobody_else_reads_the_list_of_grants(role: Role) -> None:
    assert sign_in(holder_of(role)).get("/api/v1/grants").status_code == 403


def test_your_own_grants_name_you() -> None:
    person = holder_of(Role.RECORDS_STEWARD)
    (row,) = sign_in(person).get("/api/v1/me").json()["grants"]
    assert (row["user_name"], row["user_email"]) == (person.display_name, person.email)


@pytest.mark.parametrize("role", sorted(Role))
def test_access_requests_name_the_person_to_those_who_decide(role: Role) -> None:
    person = _young_graduate()
    asked = post(sign_in(person), "/api/v1/access-requests", ASK).json()
    assert (asked["requester_name"], asked["requester_email"]) == (person.display_name, person.email)
    answer = sign_in(holder_of(role)).get("/api/v1/access-requests")
    if role not in GIVES_ACCESS:
        assert answer.status_code == 403
        assert person.display_name not in answer.content.decode()
        return
    (row,) = answer.json()["items"]
    assert {name for name in row if name.startswith("requester_")} == {
        "requester_id",
        "requester_name",
        "requester_email",
    }
    assert (row["requester_name"], row["requester_email"]) == (person.display_name, person.email)


def test_a_decision_still_names_the_person() -> None:
    person, admin = _young_graduate(), sign_in(holder_of(Role.ACCESS_ADMINISTRATOR))
    asked = post(sign_in(person), "/api/v1/access-requests", ASK).json()
    decided = post(admin, f"/api/v1/access-requests/{asked['id']}/resolve", {"note": "Done today."})
    assert (decided.status_code, decided.json()["requester_name"]) == (200, person.display_name)


@pytest.mark.parametrize("role", sorted(Role))
def test_only_those_who_give_access_find_an_account(role: Role) -> None:
    person = _young_graduate()
    answer = _find(holder_of(role), "zuri")
    if role not in GIVES_ACCESS:
        assert answer.status_code == 403
        assert person.email not in answer.content.decode()
        return
    assert answer.json() == {
        "items": [{"id": str(person.pk), "name": person.display_name, "email": person.email, "is_open": True}]
    }


def test_a_search_matches_a_name_or_the_beginning_of_an_address() -> None:
    admin, person = holder_of(Role.ACCESS_ADMINISTRATOR), new_account("Baraka Findable")
    start = person.email.split("@")[0]
    assert [one["id"] for one in _find(admin, "  FINDable ").json()["items"]] == [str(person.pk)]
    assert str(person.pk) in {one["id"] for one in _find(admin, start).json()["items"]}
    assert _find(admin, "example.invalid").json() == {"items": []}


@pytest.mark.parametrize("text", ["", "ab", "a b", "%%%", "@.-", "123", "ab1"])
def test_a_search_needs_three_letters(text: str) -> None:
    new_account("Ab Someone")
    answer = _find(holder_of(Role.ACCESS_ADMINISTRATOR), text)
    assert answer.status_code in {400, 422}
    assert "Someone" not in answer.content.decode()


def test_a_search_stops_at_twenty() -> None:
    for number in range(account_names.MAX_FOUND + 2):
        new_account(f"Same Name {number}")
    assert len(_find(holder_of(Role.ACCESS_ADMINISTRATOR), "same name").json()["items"]) == account_names.MAX_FOUND


def test_a_closed_account_says_so_and_an_erased_one_is_not_found() -> None:
    closed, erased = new_account("Imani Closed"), new_account("Imani Erased")
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=closed.pk).update(is_active=False)
        AppUser.objects.filter(pk=erased.pk).update(email=f"erased-{erased.pk.hex}@erased.invalid")
    found = _find(holder_of(Role.ACCESS_ADMINISTRATOR), "imani").json()["items"]
    assert [(one["id"], one["is_open"]) for one in found] == [(str(closed.pk), False)]


def test_a_search_is_recorded_without_what_was_typed() -> None:
    admin, person = holder_of(Role.ACCESS_ADMINISTRATOR), new_account("Juma Recorded")
    _find(admin, "recorded")
    _find(admin, "nobody of this name")
    with rls_transaction(SYSTEM_CONTEXT):
        events = list(AuditEvent.objects.filter(action="account.search").order_by("sequence"))
    assert [event.metadata for event in events] == [
        {"found": 1, "user_ids": [str(person.pk)]},
        {"found": 0, "user_ids": []},
    ]
    assert {(event.actor_id, event.actor_role) for event in events} == {(admin.pk, Role.ACCESS_ADMINISTRATOR.value)}


def test_one_person_searches_so_often_an_hour() -> None:
    client = sign_in(holder_of(Role.ACCESS_ADMINISTRATOR))
    answers = [client.get("/api/v1/accounts", {"search": "nobody"}).status_code for _ in range(SEARCHES_PER_HOUR + 1)]
    assert (set(answers[:-1]), answers[-1]) == ({200}, 429)
