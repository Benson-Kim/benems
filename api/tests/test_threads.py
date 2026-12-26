"""Conversations between graduates and staff."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.messaging.services import threads
from apps.platform.domain.errors import (
    CompartmentRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import under
from tests.people import expired, give, new_beneficiary, new_graduate, new_school, send, signed_in, staff

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]


def test_a_graduate_and_staff_write_under_their_own_names() -> None:
    school = new_school()
    user, _ = new_graduate(school)
    mentor = staff(Role.MENTOR_SURVEY_COORDINATOR, school)
    thread, _ = threads.open_own_thread(user, "Fees", "When are fees due?")
    threads.reply_as_staff(mentor, thread.pk, "On the first.")
    _, page = threads.read_own_thread(user, thread.pk)
    assert [(item.from_staff, item.author_id) for item in page.items] == [(True, mentor.pk), (False, user.pk)]


@pytest.mark.security_authz
def test_one_graduate_cannot_read_or_post_in_anothers_conversation() -> None:
    school = new_school()
    user, _ = new_graduate(school)
    other, _ = new_graduate(school)
    thread, _ = threads.open_own_thread(other, "Private", "Hello")
    assert threads.list_own_threads(user)[0].items == []
    for call in (
        lambda: threads.read_own_thread(user, thread.pk),
        lambda: threads.post_in_own_thread(user, thread.pk, "Hi"),
        lambda: threads.set_inbox_state(user, thread.pk, {"last_read_message_id": None}),
    ):
        with pytest.raises(NotFoundError):
            call()
    client = signed_in(user)
    assert client.get(f"/api/v1/me/threads/{thread.pk}").status_code == 404
    assert send(client, f"/api/v1/me/threads/{thread.pk}/messages", {"body": "Hi"}).status_code == 404
    assert client.get(f"/api/v1/threads/{thread.pk}").status_code == 403


@pytest.mark.security_authz
def test_staff_read_a_conversation_but_cannot_write_as_the_graduate() -> None:
    school = new_school()
    user, _ = new_graduate(school)
    thread, _ = threads.open_own_thread(user, "Fees", "Hello")
    admin = staff(Role.SYSTEM_ADMIN)
    assert len(threads.read_thread(admin, thread.pk)[1].items) == 1
    listed = signed_in(admin).get("/api/v1/threads").json()["items"]
    assert [row["beneficiary_name"] for row in listed] == [thread.beneficiary.full_name]
    with pytest.raises(NotFoundError):
        threads.post_in_own_thread(admin, thread.pk, "As the graduate")
    with pytest.raises(NotFoundError):
        threads.set_inbox_state(admin, thread.pk, {"archived": True})


@pytest.mark.security_authz
def test_staff_without_the_right_role_or_school_cannot_read_or_reply() -> None:
    school = new_school()
    user, _ = new_graduate(school)
    thread, _ = threads.open_own_thread(user, "Fees", "Hello")
    with pytest.raises(PermissionDeniedError):
        threads.read_thread(staff(Role.SCHOOL_LIAISON, school), thread.pk)
    elsewhere = staff(Role.MENTOR_SURVEY_COORDINATOR, new_school())
    for call in (
        lambda: threads.read_thread(elsewhere, thread.pk),
        lambda: threads.reply_as_staff(elsewhere, thread.pk, "Hi"),
    ):
        with pytest.raises(NotFoundError):
            call()


@pytest.mark.security_authz
def test_expired_access_closes_the_graduates_own_conversations() -> None:
    user, row = new_graduate(new_school(), **expired())
    thread = threads.open_thread(staff(Role.SYSTEM_ADMIN), row.pk, "Welcome", "Hello")
    for call in (
        lambda: threads.list_own_threads(user),
        lambda: threads.read_own_thread(user, thread.pk),
        lambda: threads.post_in_own_thread(user, thread.pk, "Hi"),
    ):
        with pytest.raises(CompartmentRequiredError):
            call()


@pytest.mark.security_authz
def test_someone_who_is_staff_and_a_graduate_uses_only_the_portal_for_their_own() -> None:
    school = new_school()
    user, _ = new_graduate(school)
    with rls_transaction(SYSTEM_CONTEXT):
        portal = RoleGrant.objects.get(user=user)
    admin = give(user, Role.SYSTEM_ADMIN)
    with under(portal):
        thread, _ = threads.open_own_thread(user, "Mine", "Hello")
    with under(admin):
        assert threads.list_threads(user).items == []
        with pytest.raises(NotFoundError):
            threads.reply_as_staff(user, thread.pk, "Replying to myself")
    with under(portal):
        assert len(threads.read_own_thread(user, thread.pk)[1].items) == 1


def test_reading_and_filing_are_kept_per_conversation() -> None:
    user, row = new_graduate(new_school())
    mentor = staff(Role.MENTOR_SURVEY_COORDINATOR)
    thread = threads.open_thread(mentor, row.pk, "Welcome", "Hello")
    client = signed_in(user)
    path = f"/api/v1/me/threads/{thread.pk}"
    assert client.get("/api/v1/me/threads").json()["items"][0]["is_unread"] is True
    shown = client.get(path).json()["items"][0]["id"]
    assert send(client, path, {"last_read_message_id": shown}, method="patch").status_code == 200
    assert client.get("/api/v1/me/threads").json()["items"][0]["is_unread"] is False
    threads.reply_as_staff(mentor, thread.pk, "One more thing")
    assert client.get("/api/v1/me/threads").json()["items"][0]["is_unread"] is True
    send(client, path, {"archived": True}, method="patch")
    assert client.get("/api/v1/me/threads").json()["items"] == []
    assert len(client.get("/api/v1/me/threads?archived=true").json()["items"]) == 1
    assert send(client, path, {}, method="patch").status_code == 400


def unread(user: AppUser) -> bool:
    page, states = threads.list_own_threads(user)
    (thread,) = page.items
    return thread.pk not in states or not states[thread.pk].has_read(thread.last_message_at)


def test_a_message_that_arrives_after_the_one_shown_stays_unread() -> None:
    user, row = new_graduate(new_school())
    mentor = staff(Role.MENTOR_SURVEY_COORDINATOR)
    thread = threads.open_thread(mentor, row.pk, "Welcome", "Hello")
    shown = threads.read_own_thread(user, thread.pk)[1].items[0]
    # This reply's request started before the first message was stored.
    late = threads.reply_as_staff(mentor, thread.pk, "And welcome", now=shown.created_at - timedelta(microseconds=1))
    assert late.created_at > shown.created_at
    threads.set_inbox_state(user, thread.pk, {"last_read_message_id": shown.pk})
    assert unread(user)
    threads.post_in_own_thread(user, thread.pk, "Thank you")
    assert unread(user), "their own message does not hide the one they have not seen"
    threads.set_inbox_state(user, thread.pk, {"last_read_message_id": late.pk})
    newest = threads.read_own_thread(user, thread.pk)[1].items[0]
    threads.set_inbox_state(user, thread.pk, {"last_read_message_id": newest.pk})
    threads.post_in_own_thread(user, thread.pk, "One question")
    assert not unread(user)
    elsewhere = threads.open_thread(mentor, new_beneficiary(row.school).pk, "Other", "Hello")
    foreign = threads.read_thread(mentor, elsewhere.pk)[1].items[0]
    with pytest.raises(ValidationError):
        threads.set_inbox_state(user, thread.pk, {"last_read_message_id": foreign.pk})


def test_a_conversation_a_graduate_starts_is_not_unread_to_them() -> None:
    user, _ = new_graduate(new_school())
    threads.open_own_thread(user, "Fees", "When are fees due?")
    assert not unread(user)


def test_an_archived_beneficiarys_conversation_is_closed_to_replies() -> None:
    from apps.beneficiaries.services import records

    row, admin = new_beneficiary(new_school()), staff(Role.SYSTEM_ADMIN)
    thread = threads.open_thread(admin, row.pk, "Welcome", "Hello")
    records.archive_beneficiary(admin, row.pk, ExpectedVersion(1), "Left")
    with pytest.raises(ConflictError):
        threads.reply_as_staff(admin, thread.pk, "Hello again")


def test_a_retried_message_is_sent_once() -> None:
    user, _ = new_graduate(new_school())
    client = signed_in(user)
    thread = send(client, "/api/v1/me/threads", {"subject": "Fees", "body": "Hello"}).json()
    path = f"/api/v1/me/threads/{thread['id']}"
    first = send(client, f"{path}/messages", {"body": "Again"}, key="once")
    assert send(client, f"{path}/messages", {"body": "Again"}, key="once").json() == first.json()
    assert len(client.get(path).json()["items"]) == 2


def test_starting_a_conversation_returns_it_as_the_graduates_list_shows_it() -> None:
    user, _ = new_graduate(new_school())
    client = signed_in(user)
    made = send(client, "/api/v1/me/threads", {"subject": "Fees", "body": "Hello"})
    assert (made.status_code, made.json()["is_unread"], made.json()["archived_at"]) == (201, False, None)
    assert client.get("/api/v1/me/threads").json()["items"] == [made.json()]


def test_messages_are_limited_and_blank_ones_refused() -> None:
    user, _ = new_graduate(new_school())
    client = signed_in(user)
    assert send(client, "/api/v1/me/threads", {"subject": "Fees", "body": "  "}).status_code == 400
    path = f"/api/v1/me/threads/{send(client, '/api/v1/me/threads', {'subject': 'Fees', 'body': 'Hi'}).json()['id']}"
    answers = [send(client, f"{path}/messages", {"body": "Hi"}) for _ in range(30)]
    # The refused blank one and the opening message count too.
    assert [answer.status_code for answer in answers] == [201] * 28 + [429] * 2
    assert answers[-1]["Retry-After"] == "60"


@pytest.mark.security_authz
def test_refused_messages_use_up_the_allowance() -> None:
    client = signed_in(staff(Role.MENTOR_SURVEY_COORDINATOR, new_school()))
    elsewhere = threads.open_thread(staff(Role.SYSTEM_ADMIN), new_beneficiary(new_school()).pk, "Welcome", "Hello")
    path = f"/api/v1/threads/{elsewhere.pk}/messages"
    assert [send(client, path, {"body": "Hi"}).status_code for _ in range(31)] == [404] * 30 + [429]
