"""Read budgets and trap records, through the HTTP stack and through a real idempotent write."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.conf import LazySettings, settings
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection
from django.test import Client
from django.utils import timezone

from apps.detection import checks
from apps.detection.domain.errors import AccessBudgetExceededError
from apps.detection.domain.limits import limits_for
from apps.detection.middleware import _ID_FIELD, _UPLOADED
from apps.detection.models import ReadBudget, ReadMark, TrapHit, TrapRecord
from apps.detection.services import read_budget, traps
from apps.detection.services.read_budget import current_session_key, record_block
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, UserSession
from apps.identity.services.restore import accounts_on_hold
from apps.identity.services.sessions import session_key_hash
from apps.platform.models import AuditEvent, OutboxMessage, RestoreTombstone
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.sensitive_reads import guard_sensitive_read
from tests.conftest import change_account, post, sign_in
from tests.guarded_urls import CREATED
from tests.test_database_security import _run_together

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.guarded_urls"), pytest.mark.security_authz]

MakeUser = Callable[..., AppUser]
RECORDS = "/api/v1/records"
LIMITS = {"default": {"hour": 3, "day": 5}}


@pytest.fixture(autouse=True)
def _small_limits(settings: LazySettings) -> None:
    settings.SENSITIVE_READ_LIMITS = LIMITS


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    def set_to(moment: datetime) -> None:
        monkeypatch.setattr(timezone, "now", lambda: moment)

    return set_to


def _ids(count: int) -> list[uuid.UUID]:
    return [uuid.uuid4() for _ in range(count)]


def _get(client: Client, ids: Sequence[uuid.UUID], **headers: str) -> Any:
    return client.get(RECORDS, {"ids": ",".join(map(str, ids))}, headers=headers)


def _read(user: AppUser, ids: Sequence[uuid.UUID]) -> None:
    guard_sensitive_read(actor_id=user.pk, resource_type="record", record_ids=ids)


def _confirm(user: AppUser, moment: datetime | None = None) -> None:
    UserSession.objects.filter(user=user).update(mfa_verified_at=moment or timezone.now())


def test_the_last_allowed_record_is_returned_and_the_next_is_refused(make_user: MakeUser) -> None:
    client = sign_in(make_user())
    assert _get(client, _ids(2)).status_code == 200
    assert _get(client, _ids(1)).status_code == 200
    refused = _get(client, _ids(1))
    assert refused.status_code == 428
    assert refused.json()["error"]["code"] == "access_budget_exceeded"
    assert refused.json()["error"]["details"] == {"window": "hour", "limit": 3}


def test_someone_whose_access_changed_can_still_read(make_user: MakeUser) -> None:
    user = make_user()
    change_account(user, authorization_revision=2)
    client = sign_in(user)
    assert _get(client, _ids(3)).status_code == 200
    assert _get(client, _ids(1)).status_code == 428


def test_reloading_the_same_records_costs_nothing(make_user: MakeUser) -> None:
    client, ids = sign_in(make_user()), _ids(3)
    assert {_get(client, ids).status_code for _ in range(5)} == {200}


def test_a_page_counts_every_record_and_is_refused_as_a_whole(make_user: MakeUser) -> None:
    user = make_user()
    client = sign_in(user)
    _get(client, _ids(2))
    assert _get(client, _ids(2)).status_code == 428
    assert ReadMark.objects.filter(actor_id=user.pk).count() == 2


def test_only_a_check_after_the_refusal_reopens_reading(make_user: MakeUser) -> None:
    user = make_user()
    client = sign_in(user)
    _get(client, _ids(3))
    assert _get(client, _ids(1)).status_code == 428
    # The check passed at sign-in is minutes old and does not count, and neither does waiting.
    assert _get(client, _ids(1)).status_code == 428
    ReadMark.objects.all().delete()
    assert _get(client, _ids(1)).status_code == 428
    _confirm(user)
    assert _get(client, _ids(3)).status_code == 200
    assert _get(client, _ids(1)).status_code == 428


def test_another_session_of_the_same_person_stays_blocked_until_it_is_checked(make_user: MakeUser) -> None:
    user = make_user()
    first, second = sign_in(user), sign_in(user)
    _get(first, _ids(3))
    assert _get(first, _ids(1)).status_code == 428
    session = first.session.session_key or ""
    UserSession.objects.filter(session_key_hash=session_key_hash(session)).update(mfa_verified_at=timezone.now())
    assert _get(first, _ids(1)).status_code == 200
    assert _get(second, _ids(1)).status_code == 428
    # The refused session must not undo the check the other one passed.
    assert _get(first, _ids(1)).status_code == 200


def test_the_window_slides_instead_of_resetting(make_user: MakeUser, clock: Callable[[datetime], None]) -> None:
    user, start = make_user(), timezone.now()
    clock(start)
    _read(user, _ids(1))
    clock(start + timedelta(minutes=59))
    _read(user, _ids(2))
    clock(start + timedelta(minutes=60, seconds=1))
    _read(user, _ids(1))
    with pytest.raises(AccessBudgetExceededError):
        _read(user, _ids(1))


def test_checks_each_hour_do_not_stretch_the_daily_limit(
    make_user: MakeUser, clock: Callable[[datetime], None]
) -> None:
    user, now = make_user(), timezone.now()
    sign_in(user)
    session = UserSession.objects.get(user=user)
    token = current_session_key.set("")
    try:
        clock(now)
        _read(user, _ids(3))
        with pytest.raises(AccessBudgetExceededError) as hourly:
            _read(user, _ids(1))
        record_block(hourly.value)
        read_budget.current_session_key.set("open")
        UserSession.objects.filter(pk=session.pk).update(
            session_key_hash=session_key_hash("open"), mfa_verified_at=now + timedelta(seconds=1)
        )
        clock(now + timedelta(seconds=2))
        _read(user, _ids(2))
        with pytest.raises(AccessBudgetExceededError) as daily:
            _read(user, _ids(1))
        assert daily.value.details == {"window": "day", "limit": 5}
    finally:
        current_session_key.reset(token)


def test_a_request_larger_than_the_limit_is_not_a_dead_end(make_user: MakeUser) -> None:
    response = _get(sign_in(make_user()), _ids(4))
    assert (response.status_code, response.json()["error"]["code"]) == (400, "validation_failed")


def test_a_refused_write_is_undone_but_the_refusal_persists(make_user: MakeUser) -> None:
    user = make_user()
    client = sign_in(user)
    _get(client, _ids(3))
    body = {"ids": [str(item) for item in _ids(1)]}
    assert post(client, RECORDS, body, key="write-1").status_code == 428
    assert not TrapRecord.objects.filter(placement=CREATED).exists()
    assert ReadBudget.objects.get(actor_id=user.pk).blocked_at is not None
    assert AuditEvent.objects.filter(action="detection.read_budget_exceeded", outcome="denied").count() == 1
    assert OutboxMessage.objects.filter(event_type="detection.read_budget_exceeded").count() == 1
    _confirm(user)
    assert post(client, RECORDS, body, key="write-1").status_code == 200


def test_a_refusal_that_cannot_be_recorded_is_an_outage(make_user: MakeUser, monkeypatch: pytest.MonkeyPatch) -> None:
    client = sign_in(make_user())
    _get(client, _ids(3))

    def fail(error: object) -> None:
        raise DatabaseError

    monkeypatch.setattr("apps.detection.middleware.record_block", fail)
    assert _get(client, _ids(1)).status_code == 503


def test_records_without_a_uuid_are_counted_too(make_user: MakeUser) -> None:
    user = make_user()
    for name in ("KH-1", "KH-2", "KH-3", "KH-3"):
        guard_sensitive_read(actor_id=user.pk, resource_type="receipt", record_ids=[name])
    with pytest.raises(AccessBudgetExceededError):
        guard_sensitive_read(actor_id=user.pk, resource_type="receipt", record_ids=["KH-4"])


def _open_file(user: AppUser, file: uuid.UUID, people: int) -> None:
    guard_sensitive_read(actor_id=user.pk, resource_type="export", record_ids=[file], records=people)


def test_a_file_counts_everyone_in_it_and_only_once(make_user: MakeUser) -> None:
    user, file = make_user(), uuid.uuid4()
    for _ in range(3):
        _open_file(user, file, 2)
    _read(user, _ids(1))
    with pytest.raises(AccessBudgetExceededError):
        _read(user, _ids(1))


def test_a_file_above_the_hourly_limit_uses_all_of_it_and_can_still_be_opened(make_user: MakeUser) -> None:
    user = make_user()
    _open_file(user, uuid.uuid4(), 50)
    assert ReadMark.objects.filter(actor_id=user.pk).count() == LIMITS["default"]["hour"]
    with pytest.raises(AccessBudgetExceededError):
        _read(user, _ids(1))


def test_the_highest_limit_among_a_persons_roles_applies() -> None:
    configured = {**LIMITS, "Records steward": {"hour": 9, "day": 9}}
    assert limits_for(["Graduate", "Records steward"], configured).hour == 9
    assert limits_for([], configured).hour == 3


def test_limits_below_one_page_are_refused_at_startup(settings: LazySettings) -> None:
    assert [item.id for item in checks.check_read_limits(None)] == ["detection.E003"]
    settings.SENSITIVE_READ_LIMITS = {"Nobody": {"hour": 100, "day": 100}}
    assert [item.id for item in checks.check_read_limits(None)] == ["detection.E001", "detection.E002"]


# Traps


def _trap() -> tuple[TrapRecord, uuid.UUID]:
    return traps.create_trap("Decoy file", now=timezone.now())


def _comparable(response: Any) -> tuple[int, dict[str, Any], dict[str, str]]:
    body = response.json()
    body.pop("request_id")
    headers = {name: value for name, value in response.items() if name != "X-Request-Id"}
    return response.status_code, body, headers


def test_a_trap_answers_exactly_like_a_missing_record_and_closes_the_account(make_user: MakeUser) -> None:
    trap, trap_id = _trap()
    user = make_user()
    client = sign_in(user)
    ordinary = _comparable(client.get(f"{RECORDS}/{uuid.uuid4()}"))
    trapped = _comparable(client.get(f"{RECORDS}/{trap_id}"))
    assert trapped == ordinary
    assert ordinary[0] == 404

    user.refresh_from_db()
    assert user.recovery_pending
    assert not UserSession.objects.filter(user=user, revoked_at__isnull=True).exists()
    assert RestoreTombstone.objects.get().control_type == "account_held"
    alert = OutboxMessage.objects.get(event_type="detection.trap_triggered")
    assert alert.payload["priority"] == "high"
    assert alert.payload["trap_id"] == str(trap.pk)
    assert client.get("/api/v1/me").status_code == 401
    assert verify_audit_chain()[1] is None


def test_the_trap_id_is_stored_nowhere(make_user: MakeUser) -> None:
    _, trap_id = _trap()
    sign_in(make_user()).get(f"{RECORDS}/{trap_id}")
    for model in (TrapRecord, TrapHit, AuditEvent, OutboxMessage, RestoreTombstone):
        for row in model._default_manager.values():
            assert str(trap_id) not in str(row)
            assert trap_id.hex not in str(row)


@pytest.mark.parametrize("name_it", ["body", "list", "escaped", "nested key", "other spelling", "query", "no hyphens"])
def test_a_trap_is_recognised_however_the_request_names_it(make_user: MakeUser, name_it: str) -> None:
    _, trap_id = _trap()
    user = make_user()
    client, text = sign_in(user), str(trap_id)
    if name_it == "query":
        client.get(RECORDS, {"ids": text})
    elif name_it == "no hyphens":
        client.get(RECORDS, {"ids": trap_id.hex.upper()})
    else:
        body = {
            "body": f'{{"missing": 1, "record_id": "{text}"}}',
            "list": f'{{"missing": 1, "ids": ["{text}"]}}',
            "escaped": f'{{"missing": 1, "id": "\\u{ord(text[0]):04x}{text[1:]}"}}',
            "nested key": f'{{"missing": [{{"{text}": 1}}]}}',
            "other spelling": f'{{"missing": 1, "id": "urn:uuid:{text}"}}',
        }[name_it]
        client.post(RECORDS, body, content_type="application/json", headers={"Idempotency-Key": uuid.uuid4().hex})
    user.refresh_from_db()
    assert user.recovery_pending


@pytest.mark.parametrize(
    "body", [{"reason": "{id}"}, {"reason": "See {id}"}, {"rows": [{"school_id": "{id}", "id": "{id}", "{id}": 1}]}]
)
def test_an_identifier_in_free_text_or_an_uploaded_cell_catches_nobody(make_user: MakeUser, body: Any) -> None:
    _, trap_id = _trap()
    text = json.dumps({**body, "missing": 1}).replace("{id}", str(trap_id))
    client = sign_in(make_user())
    client.post(RECORDS, text, content_type="application/json", headers={"Idempotency-Key": uuid.uuid4().hex})
    assert not TrapHit.objects.exists()


def test_every_identifier_a_request_can_carry_is_watched() -> None:
    contract = json.loads((settings.BASE_DIR / "openapi" / "benems.openapi.json").read_text(encoding="utf-8"))
    pending = [
        media["schema"]["$ref"].rsplit("/", 1)[1]
        for operations in contract["paths"].values()
        for operation in operations.values()
        for media in operation.get("requestBody", {}).get("content", {}).values()
        if "$ref" in media["schema"]
    ]
    assert pending
    seen: set[str] = set()
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        for field, schema in contract["components"]["schemas"][name].get("properties", {}).items():
            text = json.dumps(schema)
            pending.extend(re.findall(r"#/components/schemas/(\w+)", text))
            assert field != _UPLOADED or "$ref" not in text, f"{name}.{field} is never watched"
            assert '"uuid"' not in text or _ID_FIELD.fullmatch(field), f"{name}.{field}"


def test_containment_survives_the_rollback_of_an_idempotent_write(make_user: MakeUser) -> None:
    _, trap_id = _trap()
    user = make_user()
    response = post(sign_in(user), RECORDS, {"missing": 1, "record_id": str(trap_id)})
    assert response.status_code == 404
    assert not TrapRecord.objects.filter(placement=CREATED).exists()
    user.refresh_from_db()
    assert user.recovery_pending


@pytest.mark.parametrize("headers", [{"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Mode": "navigate"}])
def test_a_link_from_elsewhere_ends_the_session_but_not_the_account(
    make_user: MakeUser, headers: dict[str, str]
) -> None:
    _, trap_id = _trap()
    user = make_user()
    client = sign_in(user)
    assert client.get(f"{RECORDS}/{trap_id}", headers=headers).status_code == 404
    user.refresh_from_db()
    assert not user.recovery_pending
    assert client.get("/api/v1/me").status_code == 401
    assert OutboxMessage.objects.get().event_type == "detection.trap_linked"
    assert sign_in(user).get("/api/v1/me").status_code == 200


def test_reading_on_after_a_followed_link_takes_a_new_identity_check(make_user: MakeUser) -> None:
    _, trap_id = _trap()
    user = make_user()
    sign_in(user).get(f"{RECORDS}/{trap_id}", headers={"Sec-Fetch-Mode": "navigate"})
    client = sign_in(user, step_up=False)
    assert _get(client, _ids(1)).status_code == 428
    _confirm(user)
    assert _get(client, _ids(1)).status_code == 200


@pytest.mark.parametrize("another_trap", [True, False])
def test_pretending_to_follow_links_does_not_keep_an_account_open(make_user: MakeUser, another_trap: bool) -> None:
    link = {"Sec-Fetch-Mode": "navigate"}
    (_, first), (_, second) = _trap(), _trap()
    user = make_user()
    sign_in(user).get(f"{RECORDS}/{first}", headers=link)
    user.refresh_from_db()
    assert not user.recovery_pending
    sign_in(user).get(f"{RECORDS}/{second if another_trap else first}", headers=link)
    user.refresh_from_db()
    assert user.recovery_pending

    writer = make_user()
    body = {"missing": 1, "record_id": str(first)}
    headers = {**link, "Idempotency-Key": "k"}
    sign_in(writer).post(RECORDS, body, content_type="application/json", headers=headers)
    writer.refresh_from_db()
    assert writer.recovery_pending


def test_one_link_followed_twice_in_a_session_is_one_mistake(make_user: MakeUser) -> None:
    trap, _ = _trap()
    user, now = make_user(), timezone.now()
    for _ in range(2):
        traps.handle_hit(traps.record_hit(trap, user.pk, "key", linked=True, now=now, request_id="r").pk, now=now)
    user.refresh_from_db()
    assert not user.recovery_pending


@pytest.mark.parametrize("state", [{"recovery_pending": True}, {"is_active": False}])
def test_a_trap_read_by_a_closed_account_still_raises_the_alarm(make_user: MakeUser, state: dict[str, bool]) -> None:
    """A session can outlive the moment an account closes, and the restore that closed it explains nothing."""
    trap, _ = _trap()
    user, now = make_user(), timezone.now()
    change_account(user, **state)
    hit = traps.record_hit(trap, user.pk, "key", linked=False, now=now, request_id="r")
    assert traps.handle_hit(hit.pk, now=now)
    assert OutboxMessage.objects.get().event_type == "detection.trap_triggered"
    assert AuditEvent.objects.filter(action="detection.trap_triggered").exists()
    assert user.pk in accounts_on_hold()


def test_repeated_hits_raise_one_alert(make_user: MakeUser) -> None:
    trap, _ = _trap()
    user, now = make_user(), timezone.now()
    hits = [traps.record_hit(trap, user.pk, "key", linked=False, now=now, request_id="r") for _ in range(3)]
    assert [traps.handle_hit(hit.pk, now=now) for hit in hits] == [True] * 3
    assert traps.handle_hit(hits[0].pk, now=now) is False
    assert OutboxMessage.objects.count() == 1
    assert AuditEvent.objects.filter(action="detection.trap_triggered").count() == 3


def test_an_unfinished_hit_refuses_the_next_request_and_the_sweep_finishes_it(
    make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, trap_id = _trap()
    user = make_user()
    client = sign_in(user)

    def interrupted(hit_id: uuid.UUID, *, now: datetime) -> bool:
        raise DatabaseError("lock timeout")

    with monkeypatch.context() as patched:
        patched.setattr("apps.detection.middleware.handle_hit", interrupted)
        assert client.get(f"{RECORDS}/{trap_id}").status_code == 404
        user.refresh_from_db()
        assert not user.recovery_pending
        assert client.get("/api/v1/me").status_code == 401
    call_command("kh_handle_trap_hits")
    user.refresh_from_db()
    assert user.recovery_pending


def test_a_retired_trap_and_an_old_signing_secret(make_user: MakeUser, settings: LazySettings) -> None:
    trap, trap_id = _trap()
    settings.SECRET_KEY_FALLBACKS = [settings.SECRET_KEY]
    settings.SECRET_KEY = uuid.uuid4().hex * 2
    assert traps.find_trap([trap_id]) == trap
    call_command("kh_retire_trap", "--trap", str(trap.pk))
    assert traps.find_trap([trap_id]) is None
    with pytest.raises(CommandError, match="already retired"):
        call_command("kh_retire_trap", "--trap", str(trap.pk))
    with pytest.raises(CommandError, match="not found"):
        call_command("kh_retire_trap", "--trap", str(uuid.uuid4()))


def test_one_hit_that_fails_does_not_hold_up_the_others(make_user: MakeUser, monkeypatch: pytest.MonkeyPatch) -> None:
    trap, _ = _trap()
    first, second = make_user(), make_user()
    now = timezone.now()
    stuck = traps.record_hit(trap, first.pk, "key", linked=False, now=now, request_id="r")
    traps.record_hit(trap, second.pk, "key", linked=False, now=now + timedelta(seconds=1), request_id="r")
    handle = traps.handle_hit

    def failing(hit_id: uuid.UUID, *, now: datetime) -> bool:
        if hit_id == stuck.pk:
            raise DatabaseError("lock timeout")
        return handle(hit_id, now=now)

    monkeypatch.setattr(traps, "handle_hit", failing)
    with pytest.raises(CommandError, match="1 record"):
        call_command("kh_handle_trap_hits")
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.recovery_pending, second.recovery_pending) == (False, True)


# Concurrency on the production database


def _production_only() -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_concurrent_reads_never_pass_the_limit_together(make_user: MakeUser) -> None:
    _production_only()
    user = make_user()

    def read(_: int) -> str:
        try:
            _read(user, _ids(1))
        except AccessBudgetExceededError:
            return "refused"
        return "read"

    assert sorted(_run_together(8, read)) == ["read"] * 3 + ["refused"] * 5


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_containment_does_not_deadlock_with_the_persons_own_write(make_user: MakeUser) -> None:
    """Every request holds the account row for share while it runs, and one of them names the trap."""
    _production_only()
    _, trap_id = _trap()
    user = make_user(Role.RECORDS_STEWARD)
    cookies = sign_in(user).cookies

    def attempt(index: int) -> str:
        client = Client()
        client.cookies = cookies
        body = {"missing": 1, "record_id": str(trap_id)} if index == 0 else {"ids": [str(uuid.uuid4())]}
        return str(post(client, RECORDS, body).status_code)

    outcomes = _run_together(4, attempt)
    assert set(outcomes) <= {"200", "401", "404"}
    user.refresh_from_db()
    assert user.recovery_pending
    assert not TrapHit.objects.filter(handled_at__isnull=True).exists()
