"""Queued notices are mailed once, or not at all with a reason that people can see. No test reaches a provider."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import pytest
from botocore.exceptions import CredentialRetrievalError, ReadTimeoutError
from botocore.stub import ANY, Stubber
from django.core import mail
from django.db import IntegrityError, transaction
from django.test import Client, override_settings
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, Invitation
from apps.identity.services import invitations
from apps.platform.domain.errors import ValidationError
from apps.platform.models import OutboxMessage
from apps.platform.services import notices
from apps.platform.services.mail import Refusal, single_attempt_client
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import GOOD_PASSWORD, sign_in

pytestmark = pytest.mark.django_db

MakeUser = Callable[..., AppUser]
BACKEND = "apps.platform.services.mail.ApiEmailBackend"
INVITED = "new.person@example.invalid"
# How an account without a usable password is stored.
LOCKED = "!"


def _invite(inviter: AppUser, email: str = INVITED) -> invitations.IssuedInvitation:
    asked = invitations.InvitationRequest(
        email=email, intended_role=Role.RECORDS_STEWARD, scope_type=ScopeType.ORGANIZATION, reason="Joins the team"
    )
    return invitations.issue_invitation(inviter, asked)


def _rows(**wanted: Any) -> list[OutboxMessage]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(OutboxMessage.objects.filter(**wanted).order_by("available_at", "id"))


def _invitation_notice() -> OutboxMessage:
    (row,) = _rows(event_type="identity.invitation_issued")
    return row


def _send(after: timedelta = timedelta()) -> dict[str, int]:
    return {state: count for state, count in notices.send_due_notices(now=timezone.now() + after).items() if count}


def _set_password_column(value: str, *users: AppUser) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk__in=[user.pk for user in users]).update(**{"password": value})


def _link(message: Any) -> str:
    (link,) = re.findall(r"https?://\S+", str(message.body))
    return str(link)


@pytest.fixture
def admin(make_user: MakeUser) -> AppUser:
    return make_user(Role.SYSTEM_ADMIN)


@pytest.fixture
def provider() -> Iterator[Stubber]:
    single_attempt_client.cache_clear()
    with override_settings(EMAIL_BACKEND=BACKEND, AWS_REGION="af-south-1"), Stubber(single_attempt_client()) as stub:
        yield stub
        stub.assert_no_pending_responses()
    single_attempt_client.cache_clear()


@pytest.mark.parametrize(
    "email", ["one,two@example.invalid", "a person@example.invalid", "nobody", "a@b@example.invalid"]
)
def test_nobody_is_invited_at_an_address_no_mail_can_reach(admin: AppUser, email: str) -> None:
    with pytest.raises(ValidationError, match="valid email address"):
        _invite(admin, email)
    assert _rows(event_type="identity.invitation_issued") == []


def test_an_invitation_is_mailed_once_and_its_link_works(admin: AppUser) -> None:
    _invite(admin)
    assert _send() == {"sent": 1}
    assert _send() == {}
    (message,) = mail.outbox
    assert (message.to, message.subject) == ([INVITED], "Your invitation to KenyaHELP BeneMS")
    link = urlsplit(_link(message))
    assert (link.scheme, link.netloc, link.path) == ("https", "benems.example", "/invite")
    accepted = Client().post(
        "/api/v1/invitations/accept",
        {"token": link.fragment.removeprefix("token="), "password": GOOD_PASSWORD},
        content_type="application/json",
    )
    assert accepted.status_code == 201


def test_a_new_password_link_is_made_when_the_mail_leaves(make_user: MakeUser) -> None:
    user = make_user()
    _set_password_column(LOCKED, user)
    enqueue_outbox_event("identity.password_reset_required", {"user_id": str(user.pk), "email": user.email})
    assert _send() == {"sent": 1}
    (message,) = mail.outbox
    link = urlsplit(_link(message))
    assert (link.netloc, link.path) == ("benems.example", "/account/password/reset")
    checked = Client().get(
        "/api/v1/auth/password/reset", headers={"X-Password-Reset-Key": link.fragment.removeprefix("key=")}
    )
    assert checked.status_code == 200, checked.json()


def test_an_old_queue_sends_only_what_still_applies(admin: AppUser, make_user: MakeUser) -> None:
    now = timezone.now()
    for name in ("open", "expired", "revoked", "accepted"):
        _invite(admin, f"{name}@example.invalid")
    waits, chose, closed, late = make_user(), make_user(), make_user(), make_user()
    for user in (waits, chose, closed, late):
        enqueue_outbox_event("identity.password_reset_required", {"user_id": str(user.pk), "email": user.email})
    _set_password_column(LOCKED, waits, closed, late)
    _set_password_column("chosen since", chose)
    enqueue_outbox_event("thread.message_posted", {"thread_id": "1"})
    with rls_transaction(SYSTEM_CONTEXT):
        asked = Invitation.objects.all()
        asked.filter(email="expired@example.invalid").update(
            created_at=now - timedelta(days=3), expires_at=now - timedelta(days=1)
        )
        asked.filter(email="revoked@example.invalid").update(revoked_at=now)
        asked.filter(email="accepted@example.invalid").update(consumed_at=now)
        AppUser.objects.filter(pk=closed.pk).update(deactivated_at=now)
        OutboxMessage.objects.filter(payload__user_id=str(late.pk)).update(created_at=now - timedelta(days=2))

    assert _send() == {"sent": 2, "closed": 6}
    assert sorted(message.to[0] for message in mail.outbox) == sorted(["open@example.invalid", waits.email])
    (untouched,) = _rows(event_type="thread.message_posted")
    assert (untouched.status, untouched.attempts) == ("pending", 0)


def test_a_queue_of_notices_without_a_text_stays_quiet(caplog: pytest.LogCaptureFixture) -> None:
    enqueue_outbox_event("thread.message_posted", {"thread_id": "1"})
    assert _send(timedelta(days=30)) == {}
    assert not caplog.records
    assert not mail.outbox


def test_someone_whose_notice_was_closed_can_ask_from_the_sign_in_page(
    make_user: MakeUser, django_capture_on_commit_callbacks: Any
) -> None:
    user = make_user()
    _set_password_column(LOCKED, user)
    enqueue_outbox_event("identity.password_reset_required", {"user_id": str(user.pk), "email": user.email})
    assert _send(timedelta(days=2)) == {"closed": 1}
    with django_capture_on_commit_callbacks(execute=True):
        asked = Client().post("/api/v1/auth/password/request", {"email": user.email}, content_type="application/json")
    assert asked.status_code == 200
    (message,) = mail.outbox
    assert "/account/password/reset#key=" in _link(message)


@pytest.mark.parametrize("finish", ["mark_failed", "close", "hand_over"])
def test_no_finished_notice_keeps_the_link_or_the_address(admin: AppUser, finish: str) -> None:
    _invite(admin)
    row = _invitation_notice()
    with rls_transaction(SYSTEM_CONTEXT):
        getattr(row, finish)()
        row.refresh_from_db()
        assert set(row.payload) == {"invitation_id"}
        for kept in ("sealed_token", "email"):
            with pytest.raises(IntegrityError), transaction.atomic():
                OutboxMessage.objects.filter(pk=row.pk).update(payload={kept: "x"})


def test_the_provider_takes_the_mail(provider: Stubber, admin: AppUser) -> None:
    provider.add_response(
        "send_email", {"MessageId": "1"}, {"FromEmailAddress": ANY, "Destination": ANY, "Content": ANY}
    )
    _invite(admin)
    assert _send() == {"sent": 1}


def test_a_refusal_for_now_is_tried_five_times_and_then_reported(
    provider: Stubber, admin: AppUser, caplog: pytest.LogCaptureFixture
) -> None:
    _invite(admin)
    waited = timedelta()
    for pause in notices.RETRY_AFTER:
        provider.add_client_error("send_email", "TooManyRequestsException", http_status_code=429)
        assert _send(waited) == {"pending": 1}
        assert _send(waited + pause - timedelta(minutes=1)) == {}
        waited += pause + timedelta(seconds=5)
    assert not caplog.records
    provider.add_client_error("send_email", "TooManyRequestsException", INVITED, http_status_code=429)
    assert _send(waited) == {"failed": 1}
    (record,) = caplog.records
    said = vars(record)
    assert (said["event"], said["state"], said["kind"]) == (
        "notice_not_delivered",
        "failed",
        "identity.invitation_issued",
    )
    assert INVITED not in str(said)
    assert _send(timedelta(days=1)) == {}


def test_a_refusal_for_now_leaves_the_rest_for_the_next_run(provider: Stubber, admin: AppUser) -> None:
    for name in ("first", "second"):
        _invite(admin, f"{name}@example.invalid")
    provider.add_client_error("send_email", "SendingPausedException", http_status_code=400)
    assert _send() == {"pending": 1}
    assert [row.attempts for row in _rows()] == [0, 1]


@pytest.mark.parametrize("answer", ["silence", "server error"])
def test_an_outage_costs_one_mail_a_run(
    provider: Stubber, admin: AppUser, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    def silent(**_: Any) -> None:
        raise ReadTimeoutError(endpoint_url="https://email.af-south-1.amazonaws.com")

    for name in ("first", "second"):
        _invite(admin, f"{name}@example.invalid")
    if answer == "silence":
        monkeypatch.setattr(provider.client, "send_email", silent)
    else:
        provider.add_client_error("send_email", "InternalFailure", http_status_code=500)
    assert _send() == {"unknown": 1}
    assert sorted(row.status for row in _rows()) == ["pending", "unknown"]


@pytest.mark.usefixtures("provider")
def test_a_mail_that_cannot_be_written_is_shown_as_not_sent(admin: AppUser) -> None:
    _invite(admin)
    with rls_transaction(SYSTEM_CONTEXT):
        Invitation.objects.update(email="one,two@example.invalid")
    assert _send() == {"failed": 1}
    (listed,) = sign_in(admin).get("/api/v1/invitations").json()["items"]
    assert listed["email_state"] == "not_sent"


def test_without_credentials_of_its_own_the_server_tries_again(
    provider: Stubber, admin: AppUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(**_: Any) -> None:
        raise CredentialRetrievalError(provider="container-role", error_msg="timed out")

    monkeypatch.setattr(provider.client, "send_email", unavailable)
    _invite(admin)
    assert _send() == {"pending": 1}


def test_a_refusal_for_good_is_not_tried_again(provider: Stubber, admin: AppUser) -> None:
    _invite(admin)
    provider.add_client_error("send_email", "MessageRejected", http_status_code=400)
    assert _send() == {"failed": 1}
    assert _send(timedelta(days=1)) == {}


def test_without_an_answer_a_mail_is_never_repeated(
    provider: Stubber, admin: AppUser, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    tries: list[int] = []

    def silent(**_: Any) -> None:
        tries.append(1)
        raise ReadTimeoutError(endpoint_url="https://email.af-south-1.amazonaws.com")

    monkeypatch.setattr(provider.client, "send_email", silent)
    _invite(admin)
    assert _send() == {"unknown": 1}
    assert _send(timedelta(days=1)) == {}
    assert len(tries) == 1
    assert [vars(record)["state"] for record in caplog.records] == ["unknown"]


def test_a_run_that_stops_after_sending_does_not_send_again(admin: AppUser, monkeypatch: pytest.MonkeyPatch) -> None:
    def stops(*_: object) -> str:
        raise SystemExit(1)

    _invite(admin)
    with monkeypatch.context() as patched:
        patched.setattr(notices, "_settle", stops)
        with pytest.raises(SystemExit):
            _send()
    assert _invitation_notice().status == "unknown"
    assert _send(timedelta(days=1)) == {}
    assert len(mail.outbox) == 1


def test_a_run_during_another_leaves_the_mail_in_hand_alone(admin: AppUser, monkeypatch: pytest.MonkeyPatch) -> None:
    second: list[dict[str, int]] = []
    send = notices._send

    def overlapped(message: Any) -> Any:
        second.append(_send())
        return send(message)

    _invite(admin)
    monkeypatch.setattr(notices, "_send", overlapped)
    assert _send() == {"sent": 1}
    assert second == [{}]
    assert len(mail.outbox) == 1


def test_someone_erased_while_their_mail_leaves_is_not_written_back(
    admin: AppUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    def erased(_: object) -> tuple[Any, str]:
        with rls_transaction(SYSTEM_CONTEXT):
            OutboxMessage.objects.update(payload={"erased": True})
        return Refusal.FOR_NOW, "TooManyRequestsException"

    _invite(admin)
    monkeypatch.setattr(notices, "_send", erased)
    assert _send() == {"failed": 1}
    assert _invitation_notice().payload == {"erased": True}


def test_a_link_that_cannot_be_opened_waits_and_then_fails(admin: AppUser, monkeypatch: pytest.MonkeyPatch) -> None:
    def unreadable(*_: object) -> str:
        raise ValueError("no key fits")

    _invite(admin)
    with monkeypatch.context() as patched:
        patched.setattr("apps.identity.services.notices.unseal", unreadable)
        assert _send() == {"pending": 1}
    assert not mail.outbox
    assert _send(timedelta(minutes=6)) == {"sent": 1}


def test_a_run_stops_at_its_limits(admin: AppUser, monkeypatch: pytest.MonkeyPatch) -> None:
    for number in range(3):
        _invite(admin, f"person{number}@example.invalid")
    monkeypatch.setattr(notices, "MAX_MAILS", 1)
    assert _send() == {"sent": 1}
    ticks = iter([0.0, 0.0, notices.MAX_SECONDS])
    monkeypatch.setattr(notices, "MAX_MAILS", 100)
    done = notices.send_due_notices(now=timezone.now(), clock=lambda: next(ticks))
    assert done["sent"] == 1
    assert [message.to[0] for message in mail.outbox] == ["person0@example.invalid", "person1@example.invalid"]


@pytest.mark.parametrize(
    ("change", "shown"),
    [(None, "waiting"), ("mark_sent", "sent"), ("mark_failed", "not_sent"), ("hand_over", "unknown")],
)
def test_the_list_of_invitations_says_whether_the_mail_went_out(
    admin: AppUser, make_user: MakeUser, change: str | None, shown: str
) -> None:
    _invite(admin)
    row = _invitation_notice()
    if change is not None:
        finish: Callable[..., None] = getattr(row, change)
        with rls_transaction(SYSTEM_CONTEXT):
            finish(timezone.now()) if change == "mark_sent" else finish()
    (listed,) = sign_in(admin).get("/api/v1/invitations").json()["items"]
    assert listed["email_state"] == shown
    assert sign_in(make_user(Role.RECORDS_STEWARD)).get("/api/v1/invitations").status_code == 403


def test_an_invitation_whose_notice_is_gone_has_no_state(admin: AppUser) -> None:
    _invite(admin)
    with rls_transaction(SYSTEM_CONTEXT):
        OutboxMessage.objects.all().delete()
    (listed,) = sign_in(admin).get("/api/v1/invitations").json()["items"]
    assert listed["email_state"] is None


def test_provider_errors_name_no_address(provider: Stubber) -> None:
    provider.add_client_error("send_email", "MessageRejected", f"Address is not verified: {INVITED}")
    refusal, reason = notices._send(mail.EmailMessage("Subject", "Text", to=[INVITED]))
    assert refusal is Refusal.FOR_GOOD
    assert INVITED not in reason
