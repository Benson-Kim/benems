"""Restoring an older copy of the database: everything closed, later controls replayed from the store
outside it, and two custodians to reopen each account."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.signals import authenticator_removed
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, generate_totp_secret, hotp_value
from django.contrib.auth.hashers import make_password
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.detection.services.traps import create_trap, handle_hit, record_hit
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, Invitation, RoleGrant, UserSession
from apps.identity.services.authorization import authorize_at_terminal
from apps.identity.services.grants import disable_user, revoke_role_grant
from apps.identity.services.restore import record_tombstone, replay_restore_controls
from apps.imports.models import ImportBatch, SourceIdentity
from apps.imports.services.batches import key_digest
from apps.platform.domain.errors import AuthRequiredError, ConflictError, DomainError, PermissionDeniedError
from apps.platform.models import AuditEvent, OutboxMessage, RestoreTombstone
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.durable_store import FileStore
from apps.platform.services.restore_controls import KEY_PREFIX, export_control, export_pending_controls, import_controls
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.models import AccountRelease, LegalHold
from apps.retention.services import releases
from apps.retention.services.erasure import decide_erasure, request_erasure, run_erasure
from apps.retention.services.legal_holds import place_hold
from apps.retention.services.restore_runs import run_restore_drill
from apps.retention.services.subject_keys import SubjectTextSealer
from tests.conftest import GOOD_PASSWORD, add_authenticator, change_account, grant, sign_in
from tests.test_database_security import _run_together

pytestmark = [pytest.mark.django_db]
MakeUser = Callable[..., AppUser]


@pytest.fixture
def store(tmp_path: Path, settings: Any) -> FileStore:
    (tmp_path / "controls").mkdir()
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")
    return FileStore(tmp_path / "controls")


@pytest.fixture
def custodians(make_user: MakeUser) -> list[AppUser]:
    return [make_user(Role.SYSTEM_ADMIN) for _ in range(3)]


def _open(*users: AppUser) -> list[bool]:
    return [not AppUser.objects.get(pk=user.pk).recovery_pending for user in users]


def test_a_copy_is_written_when_the_change_commits(
    custodians: list[AppUser], store: FileStore, make_user: MakeUser, django_capture_on_commit_callbacks: Any
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        disable_user(custodians[0], make_user().pk, "Left the project after a dispute")
    (key,) = store.keys(KEY_PREFIX)
    assert b"dispute" not in store.read(key)
    assert RestoreTombstone.objects.get().exported_at is not None


def test_a_copy_stored_under_another_name_is_refused(
    custodians: list[AppUser], store: FileStore, make_user: MakeUser
) -> None:
    disable_user(custodians[0], make_user().pk, "Left")
    export_pending_controls(store, now=timezone.now())
    (key,) = store.keys(KEY_PREFIX)
    renamed = key.replace(str(RestoreTombstone.objects.get().pk), str(uuid.uuid4()))
    assert renamed != key
    (store.root / key).rename(store.root / renamed)
    with pytest.raises(ValueError, match="another control"):
        import_controls(store, now=timezone.now())


def test_a_copy_that_failed_is_sent_by_the_scheduled_command(
    custodians: list[AppUser], store: FileStore, make_user: MakeUser
) -> None:
    disable_user(custodians[0], make_user().pk, "Left")
    assert not list(store.keys(""))
    call_command("kh_ship_restore_controls")
    assert len(list(store.keys(""))) == 1
    assert export_pending_controls(store, now=timezone.now()) == 0


def test_full_drill_on_an_older_copy(make_user: MakeUser, custodians: list[AppUser], store: FileStore) -> None:
    admin, second, _ = custodians
    leaver, erased, trapped, held, staying = (make_user() for _ in range(5))
    demoted = make_user()
    role = grant(demoted, Role.SCHOOL_LIAISON)
    lost_phone = add_authenticator(staying, Authenticator.Type.TOTP)
    invitation = Invitation.objects.create(
        email="new@example.invalid",
        token_digest=uuid.uuid4().hex * 2,
        intended_role=Role.GRADUATE.value,
        scope_type="SCHOOL",
        scope_ref="Example School",
        invited_by=admin,
        expires_at=timezone.now() + timedelta(days=1),
    )
    note = SubjectTextSealer().seal("user", erased.pk, "A private note")
    role_reason = "Moved to another school"
    sign_in(staying)
    now = timezone.now()

    backup = transaction.savepoint()
    disable_user(admin, leaver.pk, "Left", now=now)
    revoke_role_grant(admin, role.pk, role_reason, now=now)
    assert not RestoreTombstone.objects.filter(reason=role_reason).exists()
    batch = ImportBatch.objects.create(kind="beneficiary", source="register", uploaded_by=admin)
    digest = key_digest("beneficiary", "register", "B-1")
    SourceIdentity.objects.create(
        kind="beneficiary", source="register", key_digest=digest, target_id=erased.pk, batch=batch
    )
    trap, _ = create_trap("Decoy", now=now)
    handle_hit(record_hit(trap, trapped.pk, "s", linked=False, now=now, request_id="r").pk, now=now)
    place_hold(admin, "user", held.pk, "Court order", now=now)
    lost_phone.delete()
    authenticator_removed.send(sender=Authenticator, request=None, user=staying, authenticator=lost_phone)
    disable_user(admin, erased.pk, "Left", now=now)
    request = request_erasure(admin, "user", erased.pk, "Asked", now=now)
    decide_erasure(second, request.pk, approve=True, now=now)
    run_erasure(request.pk, store, now=now)
    export_pending_controls(store, now=now)
    transaction.savepoint_rollback(backup)
    erased.refresh_from_db()
    assert erased.is_active
    assert not RestoreTombstone.objects.exists()

    report = run_restore_drill(store, now=now + timedelta(hours=1))
    assert report.passed, report
    assert report.open_accounts == 0
    assert not any(_open(leaver, demoted, trapped, held, staying, *custodians))
    assert not UserSession.objects.filter(revoked_at__isnull=True).exists()
    leaver.refresh_from_db()
    role.refresh_from_db()
    erased.refresh_from_db()
    invitation.refresh_from_db()
    assert not leaver.is_active
    assert role.revoked_at is not None
    assert erased.email.endswith("@erased.invalid")
    assert SubjectTextSealer().unseal("user", erased.pk, note) is None
    # The import came after the backup, yet its file still cannot bring the person back.
    assert not ImportBatch.objects.exists()
    identity = SourceIdentity.objects.get(key_digest=digest)
    assert (identity.target_id, identity.erased, identity.batch) == (erased.pk, True, None)
    assert LegalHold.objects.filter(subject_id=held.pk, released_at__isnull=True).exists()
    assert not Authenticator.objects.filter(user=staying).exists()
    assert invitation.revoked_at is not None
    assert verify_audit_chain()[1] is None

    state = _state()
    again = run_restore_drill(store, now=now + timedelta(hours=2), resume=report.run_id)
    assert (again.replay.changes, again.repeat_changes) == (0, 0)
    assert _state() == state


def _state() -> list[Any]:
    return [
        list(AppUser.objects.order_by("pk").values()),
        list(RoleGrant.objects.order_by("pk").values()),
        list(UserSession.objects.order_by("pk").values()),
        list(LegalHold.objects.order_by("pk").values()),
        list(Authenticator.objects.order_by("pk").values()),
    ]


def test_replaying_later_does_not_close_an_account_that_was_released(
    make_user: MakeUser, custodians: list[AppUser], store: FileStore
) -> None:
    user = make_user()
    trap, _ = create_trap("Decoy", now=timezone.now())
    now = timezone.now()
    handle_hit(record_hit(trap, user.pk, "s", linked=False, now=now, request_id="r").pk, now=now)
    assert _open(user) == [False]
    later = now + timedelta(minutes=5)
    release = releases.request_release(
        custodians[0], user.pk, "A colleague pasted the link", now=later, after_review=True
    )
    releases.decide_release(custodians[1], release.pk, approve=True, now=later)
    assert _open(user) == [True]
    assert replay_restore_controls(now=later, store=store).changes == 0
    assert _open(user) == [True]


def test_an_unreadable_copy_stops_the_replay(store: FileStore) -> None:
    store.put_once(f"{KEY_PREFIX}{uuid.uuid4()}.json", b'{"format":"other"}')
    with pytest.raises((ValueError, KeyError)):
        run_restore_drill(store, now=timezone.now())


def test_the_command_needs_the_right_database_on_the_right_server(
    store: FileStore, custodians: list[AppUser], capsys: pytest.CaptureFixture[str]
) -> None:
    name, host = (str(connection.settings_dict[key]) for key in ("NAME", "HOST"))
    for wrong in (("elsewhere", host), (name, "elsewhere")):
        with pytest.raises(CommandError, match="not 'elsewhere'"):
            call_command("kh_restore_drill", "--confirm-database", wrong[0], "--confirm-host", wrong[1])
    assert _open(*custodians) == [True] * 3
    confirmed = ("--confirm-database", name, "--confirm-host", host)
    call_command("kh_restore_drill", *confirmed)
    printed = capsys.readouterr()
    report = json.loads(printed.out)
    assert (report["passed"], report["open_accounts"]) == (True, 0)
    assert f"--resume {report['run_id']}" in printed.err
    with pytest.raises(CommandError, match="No restore run"):
        call_command("kh_restore_drill", *confirmed, "--resume", str(uuid.uuid4()))


def test_controls_are_read_from_the_store_outside_any_transaction(store: FileStore) -> None:
    """The server ends a transaction that sits idle while a slow store answers."""
    only_outside = RestoreTombstone(control_type=RestoreTombstone.ControlType.ACCOUNT_HELD, target_id=uuid.uuid4())
    export_control(only_outside, store, now=timezone.now())
    depth = len(connection.savepoint_ids)

    class Watched(FileStore):
        def read(self, key: str) -> bytes:
            assert len(connection.savepoint_ids) == depth
            return super().read(key)

    assert import_controls(Watched(store.root), now=timezone.now()).added == 1


# Two custodians


@pytest.fixture
def closed(make_user: MakeUser) -> AppUser:
    user = make_user()
    change_account(user, password=make_password(GOOD_PASSWORD), recovery_pending=True)
    return user


def test_two_custodians_reopen_an_account_and_force_a_new_password(closed: AppUser, custodians: list[AppUser]) -> None:
    now = timezone.now()
    release = releases.request_release(custodians[0], closed.pk, "Identity checked by phone", now=now)
    assert _open(closed) == [False]
    releases.decide_release(custodians[1], release.pk, approve=True, now=now)
    closed.refresh_from_db()
    assert not closed.recovery_pending
    assert not closed.has_usable_password()
    assert OutboxMessage.objects.filter(event_type="identity.password_reset_required").count() == 1
    assert set(AuditEvent.objects.values_list("action", flat=True)) >= {
        "account_release.request",
        "account_release.approve",
    }


def test_one_custodian_is_not_enough(closed: AppUser, custodians: list[AppUser]) -> None:
    now = timezone.now()
    release = releases.request_release(custodians[0], closed.pk, "Checked", now=now)
    with pytest.raises(PermissionDeniedError, match="different person"):
        releases.decide_release(custodians[0], release.pk, approve=True, now=now)
    assert _open(closed) == [False]
    with pytest.raises(IntegrityError), transaction.atomic():
        AccountRelease.objects.filter(pk=release.pk).update(status="approved", decided_by=custodians[0])


def test_the_affected_person_is_never_a_custodian(custodians: list[AppUser]) -> None:
    first, second, third = custodians
    change_account(third, recovery_pending=True)
    now = timezone.now()
    third.refresh_from_db()
    with pytest.raises(AuthRequiredError):
        releases.request_release(third, third.pk, "Let me in", now=now)
    with pytest.raises(PermissionDeniedError):
        releases._request(authorize_at_terminal, third, third.pk, "Let me in", now=now, after_review=False)
    release = releases.request_release(first, third.pk, "Checked", now=now)
    with pytest.raises(PermissionDeniedError):
        releases._decide(third, release.pk, approve=True, now=now, at_terminal=True)
    for change in ({"requested_by": third}, {"status": "approved", "decided_by": third}):
        with pytest.raises(IntegrityError), transaction.atomic():
            AccountRelease.objects.filter(pk=release.pk).update(**change)
    releases.decide_release(second, release.pk, approve=True, now=now)
    assert _open(third) == [True]


def test_a_custodian_appointed_by_the_other_must_wait(
    closed: AppUser, custodians: list[AppUser], make_user: MakeUser
) -> None:
    now = timezone.now()
    helper = make_user()
    grant(helper, Role.SYSTEM_ADMIN, approved_by=custodians[0], created_at=now, valid_from=now)
    release = releases.request_release(custodians[0], closed.pk, "Checked", now=now)
    with pytest.raises(PermissionDeniedError, match="for seven days"):
        releases.decide_release(helper, release.pk, approve=True, now=now)


def _hold(user: AppUser) -> None:
    now = timezone.now()
    trap, _ = create_trap("Decoy", now=now)
    handle_hit(record_hit(trap, user.pk, "s", linked=False, now=now, request_id="r").pk, now=now)


def test_an_account_closed_for_its_own_reason_needs_a_review_and_new_authenticators(
    make_user: MakeUser, custodians: list[AppUser]
) -> None:
    person = make_user()
    add_authenticator(person, Authenticator.Type.WEBAUTHN)
    _hold(person)
    now = timezone.now()
    with pytest.raises(ConflictError, match="reason of its own"):
        releases.request_release(custodians[0], person.pk, "After the restore", now=now)
    release = releases.request_release(custodians[0], person.pk, "Spoke by phone", now=now, after_review=True)
    assert release.after_review
    releases.decide_release(custodians[1], release.pk, approve=True, now=timezone.now())
    assert _open(person) == [True]
    assert not Authenticator.objects.filter(user=person).exists()
    assert RestoreTombstone.objects.filter(control_type="mfa_reset", target_id=person.pk).exists()


def test_a_request_made_before_the_account_was_closed_again_is_refused(
    closed: AppUser, custodians: list[AppUser]
) -> None:
    now = timezone.now()
    release = releases.request_release(custodians[0], closed.pk, "Checked", now=now)
    record_tombstone(RestoreTombstone.ControlType.ACCOUNT_HELD, closed.pk, "", now=now + timedelta(minutes=1))
    with pytest.raises(ConflictError, match="closed again"):
        releases.decide_release(custodians[1], release.pk, approve=True, now=now + timedelta(minutes=2))


def test_a_closure_that_a_replay_brings_in_later_still_needs_a_review(
    closed: AppUser, custodians: list[AppUser]
) -> None:
    now = timezone.now()
    release = releases.request_release(custodians[0], closed.pk, "After the restore", now=now)
    record_tombstone(RestoreTombstone.ControlType.ACCOUNT_HELD, closed.pk, "", now=now - timedelta(days=1))
    with pytest.raises(ConflictError, match="confirms the review"):
        releases.decide_release(custodians[1], release.pk, approve=True, now=now)
    assert _open(closed) == [False]
    releases.decide_release(custodians[1], release.pk, approve=False, now=now)
    reviewed = releases.request_release(custodians[0], closed.pk, "Spoke by phone", now=now, after_review=True)
    releases.decide_release(custodians[1], reviewed.pk, approve=True, now=now)
    assert _open(closed) == [True]


def test_a_custodian_who_is_disabled_no_longer_counts(closed: AppUser, custodians: list[AppUser]) -> None:
    now = timezone.now()
    release = releases.request_release(custodians[0], closed.pk, "Checked", now=now)
    disable_user(custodians[2], custodians[0].pk, "Left", now=now)
    with pytest.raises(DomainError):
        releases.decide_release(custodians[1], release.pk, approve=True, now=now)
    assert _open(closed) == [False]


def test_a_release_request_expires(closed: AppUser, custodians: list[AppUser]) -> None:
    now = timezone.now()
    release = releases.request_release(custodians[0], closed.pk, "Checked", now=now)
    with pytest.raises(ConflictError, match="already has a pending"):
        releases.request_release(custodians[1], closed.pk, "Checked", now=now)
    late = now + timedelta(hours=24)
    with pytest.raises(ConflictError, match="expired"):
        releases.decide_release(custodians[1], release.pk, approve=True, now=late)
    assert releases.request_release(custodians[1], closed.pk, "Checked", now=late).status == "pending"


def _enrol(users: list[AppUser], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(releases, "_code_is_valid", lambda user, code: code == f"code-{user.pk}")
    for user in users:
        change_account(user, password=make_password(GOOD_PASSWORD), recovery_pending=True)


def _type(monkeypatch: pytest.MonkeyPatch, *answers: str) -> None:
    typed = iter(answers)
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(typed))


def _terminal(account: AppUser, *custodians: AppUser) -> None:
    named = [part for item in custodians for part in ("--custodian", item.email)]
    call_command("kh_release_account", "--account", account.email, *named, "--reason", "After the restore")


def test_two_closed_custodians_reopen_the_first_account_at_the_terminal(
    custodians: list[AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enrol(custodians, monkeypatch)
    first, second, third = custodians
    _type(monkeypatch, GOOD_PASSWORD, f"code-{first.pk}", GOOD_PASSWORD, "wrong")
    with pytest.raises(CommandError, match="do not identify"):
        _terminal(third, first, second)
    assert _open(third) == [False]
    _type(monkeypatch, GOOD_PASSWORD, f"code-{first.pk}", GOOD_PASSWORD, f"code-{second.pk}")
    _terminal(third, first, second)
    assert _open(first, second, third) == [False, False, True]


def test_three_closed_administrators_all_get_back_in_with_new_passwords(
    custodians: list[AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enrol(custodians, monkeypatch)
    everyone = [part for item in custodians for part in ("--custodian", item.email, "--account", item.email)]
    proofs = [answer for item in custodians for answer in (GOOD_PASSWORD, f"code-{item.pk}")]
    chosen = [f"{GOOD_PASSWORD}-{number}" for number in range(3)]
    command = ("kh_release_account", *everyone, "--reason", "After the restore")

    _type(monkeypatch, *proofs, GOOD_PASSWORD, GOOD_PASSWORD)
    with pytest.raises(CommandError, match="different from the old one"):
        call_command(*command)
    assert _open(*custodians) == [False] * 3

    _type(monkeypatch, *proofs, *(password for password in chosen for _ in range(2)))
    call_command(*command)
    assert _open(*custodians) == [True] * 3
    for person, password in zip(custodians, chosen, strict=True):
        person.refresh_from_db()
        assert person.check_password(password)
    assert not OutboxMessage.objects.filter(event_type="identity.password_reset_required").exists()


def test_closed_administrators_with_only_passkeys_get_back_in_with_recovery_codes(
    custodians: list[AppUser], store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    proofs = []
    for person in custodians:
        change_account(person, password=make_password(GOOD_PASSWORD), requires_passkey=True)
        add_authenticator(person, Authenticator.Type.WEBAUTHN)
        with rls_transaction(SYSTEM_CONTEXT):
            proofs += [GOOD_PASSWORD, RecoveryCodes.activate(person).get_unused_codes()[0]]
    assert run_restore_drill(store, now=timezone.now()).open_accounts == 0
    first, second, third = custodians
    first.refresh_from_db()
    with pytest.raises(AuthRequiredError):
        releases.request_release(first, third.pk, "Over the network", now=timezone.now())

    named = [part for item in custodians for part in ("--custodian", item.email, "--account", item.email)]
    chosen = [f"{GOOD_PASSWORD}-{number}" for number in range(3)]
    _type(monkeypatch, *proofs, *(password for password in chosen for _ in range(2)))
    call_command("kh_release_account", *named, "--reason", "After the restore")
    assert _open(first, second, third) == [True] * 3
    assert Authenticator.objects.filter(user__in=custodians, type=Authenticator.Type.WEBAUTHN).count() == 3
    assert AppUser.objects.filter(requires_passkey=True, must_enroll_mfa=False).count() == 3


def test_someone_disabled_after_proving_who_they_are_cannot_release(custodians: list[AppUser]) -> None:
    first, second, third = custodians
    now = timezone.now()
    for person in custodians:
        change_account(person, recovery_pending=True)
    change_account(second, is_active=False, deactivated_at=now)
    with pytest.raises(AuthRequiredError, match="disabled"):
        releases.release_at_terminal([first, second], [third.email], "After the restore", now=now, new_passwords={})
    assert _open(third) == [False]


def test_a_later_replay_keeps_the_password_chosen_at_the_release(
    make_user: MakeUser, custodians: list[AppUser], store: FileStore
) -> None:
    person = make_user()
    _hold(person)
    present, now = custodians[:2], timezone.now()
    releases.release_at_terminal(
        present, [person.email], "Checked", now=now, after_review=True, new_passwords={person.pk: GOOD_PASSWORD}
    )
    replay_restore_controls(now=now, store=store)
    person.refresh_from_db()
    assert (person.recovery_pending, person.check_password(GOOD_PASSWORD)) == (False, True)


def test_one_account_that_cannot_be_released_keeps_all_of_them_closed(
    custodians: list[AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enrol(custodians, monkeypatch)
    first, second, third = custodians
    _type(monkeypatch, *(answer for item in (first, second) for answer in (GOOD_PASSWORD, f"code-{item.pk}")))
    accounts = ("--account", third.email, "--account", "zz-nobody@example.invalid")
    present = ("--custodian", first.email, "--custodian", second.email)
    with pytest.raises(CommandError, match="No account has"):
        call_command("kh_release_account", *accounts, *present, "--reason", "After the restore")
    assert _open(third) == [False]


def test_a_custodian_held_for_a_trap_cannot_release_at_the_terminal(
    custodians: list[AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    first, _, _ = custodians
    _hold(first)
    first.refresh_from_db()
    _enrol([first], monkeypatch)
    with pytest.raises(PermissionDeniedError):
        releases.confirm_custodian(first.email, GOOD_PASSWORD, f"code-{first.pk}")


def test_a_custodian_is_confirmed_by_a_real_code_once(custodians: list[AppUser]) -> None:
    user = custodians[0]
    change_account(user, password=make_password(GOOD_PASSWORD), recovery_pending=True)
    secret = generate_totp_secret()
    TOTP.activate(user, secret)
    codes = RecoveryCodes.activate(user)
    code = format_hotp_value(hotp_value(secret, int(timezone.now().timestamp()) // 30))
    spare = codes.get_unused_codes()[0]
    for valid in (code, spare):
        assert releases.confirm_custodian(user.email, GOOD_PASSWORD, valid) == user
    with pytest.raises(PermissionDeniedError, match="do not identify"):
        releases.confirm_custodian(user.email, GOOD_PASSWORD, spare)


def test_guessing_at_the_terminal_is_limited(custodians: list[AppUser], monkeypatch: pytest.MonkeyPatch) -> None:
    _enrol(custodians, monkeypatch)
    first = custodians[0]
    for _ in range(releases.CUSTODIAN_ATTEMPTS):
        with pytest.raises(PermissionDeniedError, match="do not identify"):
            releases.confirm_custodian(first.email.upper(), "guess", "guess")
    with pytest.raises(PermissionDeniedError, match="Too many"):
        releases.confirm_custodian(first.email, GOOD_PASSWORD, f"code-{first.pk}")


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_two_approvals_at_once_release_once(closed: AppUser, custodians: list[AppUser]) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    now = timezone.now()
    release = releases.request_release(custodians[0], closed.pk, "Checked", now=now)

    def approve(index: int) -> str:
        try:
            releases.decide_release(custodians[index + 1], release.pk, approve=True, now=now)
        except DomainError as exc:
            return exc.code
        return "released"

    assert sorted(_run_together(2, approve)) == ["conflict", "released"]
    assert RestoreTombstone.objects.filter(control_type="account_released").count() == 1


def test_one_custodian_named_twice_is_not_two_people(
    custodians: list[AppUser], monkeypatch: pytest.MonkeyPatch
) -> None:
    _enrol(custodians, monkeypatch)
    first, _, third = custodians
    named = ["--custodian", first.email, "--custodian", f" {first.email.upper()} "]
    with pytest.raises(CommandError, match="two different"):
        call_command("kh_release_account", "--account", third.email, *named, "--reason", "After the restore")
    with pytest.raises(ConflictError, match="Two custodians"):
        releases.release_at_terminal([first, first], [third.email], "Restore", now=timezone.now(), new_passwords={})
    assert _open(third) == [False]


@pytest.mark.production_database
@pytest.mark.security_race
@pytest.mark.django_db(transaction=True)
def test_two_terminals_naming_the_same_accounts_in_another_order_do_not_wait_for_each_other(
    make_user: MakeUser, custodians: list[AppUser]
) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Needs the production database engine")
    closed = [make_user() for _ in range(4)]
    for person in (*closed, *custodians):
        change_account(person, recovery_pending=True)
    emails = [person.email for person in closed]

    def release(index: int) -> str:
        present = custodians[:2] if index == 0 else custodians[1::-1]
        named = emails if index == 0 else emails[::-1]
        try:
            releases.release_at_terminal(present, named, "Restore", now=timezone.now(), new_passwords={})
        except DomainError as exc:
            return exc.code
        return "released"

    assert sorted(_run_together(2, release)) == ["conflict", "released"]
    assert _open(*closed) == [True] * 4
