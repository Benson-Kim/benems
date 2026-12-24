"""Replaying controls after a restore, and what audit, outbox, log and label text keep."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from allauth.mfa.models import Authenticator
from django.core.management import CommandError, call_command
from django.db import IntegrityError, OperationalError, transaction
from django.test import Client, RequestFactory
from django.utils import timezone as clock

from apps.identity.models import AppUser, Invitation, Role, RoleGrant
from apps.identity.services import restore
from apps.platform.domain.text import has_hidden_characters, is_app_path
from apps.platform.http.log_format import JsonLogFormatter
from apps.platform.models import AuditEvent, OutboxMessage, RateLimitBucket, RestoreTombstone
from apps.platform.services import audit
from apps.platform.services.audit import record_audit_event, verify_audit_chain
from apps.platform.services.durable_store import FileStore
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.ratelimit import check_rate_limit
from apps.platform.services.restore_controls import KEY_PREFIX, export_control
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import GOOD_PASSWORD, add_authenticator, grant, post, sign_in
from tests.test_identity_api import INVITE

pytestmark = pytest.mark.django_db
MakeUser = Callable[..., AppUser]


def _copy(store: FileStore, control_type: str, target: UUID) -> None:
    """A control that only the store has, as after a restore."""
    export_control(RestoreTombstone(control_type=control_type, target_id=target), store, now=clock.now())


@pytest.fixture
def store(tmp_path: Path, settings: Any) -> FileStore:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path)
    return FileStore(tmp_path)


def _replay(*args: str) -> dict[str, int]:
    out = StringIO()
    call_command("kh_replay_restore_controls", *args, stdout=out)
    summary: dict[str, int] = json.loads(out.getvalue())["restore_controls"]
    return summary


def test_controls_kept_outside_the_database_are_replayed_once(make_user: MakeUser, store: FileStore) -> None:
    leaver, holder = make_user(), make_user(Role.RECORDS_STEWARD)
    held = RoleGrant.objects.get(user=holder)
    for control_type, target in (("user_deactivated", leaver.pk), ("grant_revoked", held.pk)):
        _copy(store, control_type, target)
    _copy(store, "session_revoked", uuid4())
    first = _replay("--fail-closed")
    assert (first["imported"], first["users_deactivated"], first["grants_revoked"]) == (3, 1, 1)
    assert first["missing_targets"] == 1
    leaver.refresh_from_db()
    held.refresh_from_db()
    assert not leaver.is_active
    assert held.revoked_at is not None
    second = _replay()
    assert (second["imported"], second["users_deactivated"], second["grants_revoked"]) == (0, 0, 0)


@pytest.mark.parametrize("content", ["not json", "{}", '{"format": "other"}', "[1]"])
def test_an_unreadable_copy_changes_nothing_or_closes_every_account(
    make_user: MakeUser, store: FileStore, content: str
) -> None:
    user = make_user()
    store.put_once(f"{KEY_PREFIX}{uuid4()}.json", content.encode())
    with pytest.raises(CommandError, match="could not be replayed"):
        _replay()
    user.refresh_from_db()
    assert not user.recovery_pending
    with pytest.raises(CommandError, match="could not be replayed"):
        _replay("--fail-closed")
    user.refresh_from_db()
    assert user.recovery_pending


def test_a_replay_with_a_complete_copy_opens_no_account(make_user: MakeUser, store: FileStore) -> None:
    waiting, on_hold = make_user(), make_user()
    client = sign_in(waiting)
    restore.hold_unproven_accounts(now=clock.now())
    _copy(store, "account_held", on_hold.pk)
    assert client.get("/api/v1/me").status_code == 401
    before = dict(AppUser.objects.values_list("pk", "authorization_revision"))
    summary = restore.replay_restore_controls(now=clock.now(), store=store)
    assert summary.source_is_complete
    assert not AppUser.objects.filter(recovery_pending=False).exists()
    assert dict(AppUser.objects.values_list("pk", "authorization_revision")) == before


def test_a_copy_that_stopped_before_the_latest_control_opens_no_account(make_user: MakeUser, store: FileStore) -> None:
    """Such a copy looks complete: it has all that the backup has. Only people can tell what is missing."""
    disabled_since = make_user()
    _copy(store, "user_deactivated", uuid4())
    summary = _replay("--fail-closed")
    assert (summary["source_is_complete"], summary["accounts_held"]) == (True, 1)
    assert not _replay()["accounts_held"]
    disabled_since.refresh_from_db()
    assert disabled_since.access_refusal() == "account_recovery_pending"


@pytest.mark.parametrize("copied", [0, 1])
def test_an_empty_or_older_store_is_reported_and_still_applied(
    make_user: MakeUser, store: FileStore, copied: int
) -> None:
    user, leaver = make_user(), make_user()
    for _ in range(copied):
        _copy(store, "user_deactivated", leaver.pk)
    restore.record_tombstone("user_deactivated", uuid4(), "Left", now=clock.now())
    with pytest.raises(CommandError, match="older than the backup"):
        _replay()
    user.refresh_from_db()
    assert not user.recovery_pending
    with pytest.raises(CommandError, match="older than the backup"):
        _replay("--fail-closed")
    user.refresh_from_db()
    leaver.refresh_from_db()
    assert user.recovery_pending
    assert leaver.is_active is not bool(copied)


def test_without_a_store_a_replay_can_close_every_account(make_user: MakeUser) -> None:
    user = make_user()
    with pytest.raises(CommandError, match="No store"):
        _replay("--fail-closed")
    user.refresh_from_db()
    assert user.recovery_pending


def test_a_revoked_invitation_stays_revoked_after_a_restore(make_user: MakeUser) -> None:
    admin = sign_in(make_user(Role.SYSTEM_ADMIN))
    created = post(admin, "/api/v1/invitations", INVITE).json()["id"]
    assert post(admin, f"/api/v1/invitations/{created}/revoke").status_code == 200
    Invitation.objects.filter(pk=created).update(revoked_at=None)
    assert _replay()["invitations_revoked"] == 1
    assert Invitation.objects.get(pk=created).revoked_at is not None
    assert _replay()["invitations_revoked"] == 0


def test_an_mfa_reset_is_replayed_for_an_account_restored_without_authenticators(make_user: MakeUser) -> None:
    user = make_user()
    with rls_transaction(SYSTEM_CONTEXT):
        user.set_password(GOOD_PASSWORD)
        user.save()
    restore.record_tombstone("mfa_reset", user.pk, "Lost phone", now=clock.now())
    assert _replay()["mfa_resets"] == 1
    user.refresh_from_db()
    assert (user.has_usable_password(), user.must_enroll_mfa) == (False, True)
    with rls_transaction(SYSTEM_CONTEXT):
        user.set_password(GOOD_PASSWORD)
        user.save()
    add_authenticator(user, Authenticator.Type.WEBAUTHN)
    assert _replay()["mfa_resets"] == 0
    user.refresh_from_db()
    assert user.has_usable_password()


def test_audit_metadata_is_hashed_as_it_is_stored() -> None:
    event = record_audit_event(
        action="a",
        resource_type="r",
        outcome="success",
        metadata={"amount": Decimal("1.50"), "id": uuid4(), "pair": (1, 2), "share": 1e16, "3": "number key"},
    )
    event.refresh_from_db()
    assert event.metadata["pair"] == [1, 2]
    assert event.metadata["3"] == "number key"
    assert event.metadata["share"] == "1e+16"
    assert verify_audit_chain() == (1, None)
    with pytest.raises(ValueError, match="JSON"):
        record_audit_event(action="a", resource_type="r", outcome="success", metadata={"n": float("nan")})


def test_the_event_hash_ignores_the_time_zone_and_covers_the_sequence() -> None:
    moment = datetime(2027, 1, 1, 12, tzinfo=UTC)
    fields: dict[str, Any] = {
        "prev_hash": audit.GENESIS_HASH,
        "event_id": uuid4(),
        "actor_id": None,
        "metadata": {},
        **dict.fromkeys(
            ("actor_role", "action", "resource_type", "resource_id", "outcome", "policy_id", "request_id", "ip_hash"),
            "",
        ),
    }
    here = audit.canonical_event_hash(sequence=1, created_at=moment, **fields)
    nairobi = moment.astimezone(timezone(timedelta(hours=3)))
    assert audit.canonical_event_hash(sequence=1, created_at=nairobi, **fields) == here
    assert audit.canonical_event_hash(sequence=2, created_at=moment, **fields) != here


def test_the_chain_is_verified_in_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit, "VERIFY_BATCH", 2)
    events = [record_audit_event(action=f"a{n}", resource_type="r", outcome="success") for n in range(5)]
    assert verify_audit_chain() == (5, None)
    real = AuditEvent.objects.filter

    def without_the_third(*args: Any, **kwargs: Any) -> Any:
        return real(*args, **kwargs).exclude(pk=events[2].pk)

    monkeypatch.setattr(AuditEvent.objects, "filter", without_the_third)
    assert verify_audit_chain() == (2, str(events[3].pk))


def test_a_delivered_message_keeps_no_token() -> None:
    message = enqueue_outbox_event("invitation.issued", {"sealed_token": "x", "invitation_id": "1"})
    with rls_transaction(SYSTEM_CONTEXT):
        message.mark_sent(clock.now())
        message.refresh_from_db()
        assert (message.status, message.payload) == ("sent", {"invitation_id": "1"})
        with pytest.raises(IntegrityError), transaction.atomic():
            OutboxMessage.objects.filter(pk=message.pk).update(payload={"sealed_token": "x"})


def test_a_limit_already_reached_is_not_written_again(django_assert_num_queries: Any) -> None:
    assert check_rate_limit("k", 1, 60)
    before = RateLimitBucket.objects.get()
    assert not check_rate_limit("k", 1, 60)
    after = RateLimitBucket.objects.get()
    assert (after.count, after.window_start) == (before.count, before.window_start)


def test_a_conflict_still_uses_up_the_request_limit(make_user: MakeUser) -> None:
    client = sign_in(make_user())
    asked = {"kind": "access", "reason": "I need the event rota", "path": "/events", "refusal": ""}
    codes = [post(client, "/api/v1/access-requests", asked).status_code for _ in range(6)]
    assert codes == [201, 409, 409, 409, 409, 429]


@pytest.mark.parametrize(
    "value",
    ["a\u200bb", "a\u202eb", "\u3164", "a\u2028b", "\ue000", "a\u200db", "\u2800", "a\x00", "a\u00adb"],
)
def test_text_that_displays_as_something_else_is_refused(value: str) -> None:
    assert has_hidden_characters(value)


@pytest.mark.parametrize(
    "value", ["Wanjik\u0169", "line\nline", "\U0001f468\u200d\U0001f4bb", "\u0645\u0631\u062d\u0628\u0627"]
)
def test_ordinary_text_is_accepted(value: str) -> None:
    assert not has_hidden_characters(value)


@pytest.mark.parametrize(
    "path",
    [
        "//evil.example",
        "/\\evil.example",
        "/%2F/evil",
        "/%5Cevil",
        "/a/../b",
        "/%2e%2e/b",
        "/%252F",
        "/a%0d%0ab",
        "x",
        "/%zz",
    ],
)
def test_paths_a_browser_could_read_as_another_site_are_refused(path: str) -> None:
    assert not is_app_path(path)


def test_ordinary_page_paths_are_accepted() -> None:
    assert is_app_path("/events/12?tab=days&q=a%20b#top")


def test_a_logged_request_shows_no_query_string() -> None:
    record = logging.makeLogRecord({"msg": "x", "request": RequestFactory().get("/api/v1/me?email=a@b.invalid")})
    line = json.loads(JsonLogFormatter().format(record))
    assert line["request"] == "GET /api/v1/me"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [(OperationalError("down"), 503, "service_unavailable"), (RuntimeError("secret detail"), 500, "server_error")],
)
def test_a_failure_in_middleware_is_answered_in_json(
    monkeypatch: pytest.MonkeyPatch, error: Exception, status: int, code: str
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr("django.contrib.sessions.middleware.SessionMiddleware.process_request", fail)
    response = Client(raise_request_exception=False).get("/api/v1/me")
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "secret detail" not in response.content.decode()


def test_unknown_query_names_are_not_echoed_in_full(make_user: MakeUser) -> None:
    client = sign_in(make_user(Role.SYSTEM_ADMIN))
    response = client.get("/api/v1/grants", {"x" * 5000: "1"})
    assert response.status_code == 400
    assert len(response.content) < 1000


def test_lists_name_the_next_page_until_the_last(make_user: MakeUser) -> None:
    admin = make_user(Role.SYSTEM_ADMIN)
    for role in (Role.RECORDS_STEWARD, Role.CONTENT_EDITOR):
        grant(make_user(), role)
    client = sign_in(admin)
    first = client.get("/api/v1/grants?limit=2").json()
    assert (len(first["items"]), first["next_offset"]) == (2, 2)
    last = client.get("/api/v1/grants?limit=2&offset=2").json()
    assert (len(last["items"]), last["next_offset"]) == (1, None)
    assert {item["id"] for item in first["items"]}.isdisjoint(item["id"] for item in last["items"])


def test_every_control_type_can_be_replayed() -> None:
    assert set(restore._REPLAYS) | set(restore._HANDLERS) == set(RestoreTombstone.ControlType.values)
