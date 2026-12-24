from __future__ import annotations

import io
import json

import pytest
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_added, authenticator_removed
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, override_settings

from apps.identity.accounts import BenemsAccountAdapter, BenemsMFAAdapter
from apps.identity.models import AppUser
from apps.platform.models import AuditEvent, OutboxMessage
from apps.platform.services.crypto import KeyRing, reseal, seal, unseal
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

factory = RequestFactory()
SECRET = "JBSWY3DPEHPK3PXP"  # noqa: S105 (a public example TOTP seed)


def _key() -> str:
    return Fernet.generate_key().decode("ascii")


def test_ciphertext_differs_from_plaintext_and_round_trips() -> None:
    adapter = BenemsMFAAdapter()
    ciphertext = adapter.encrypt(SECRET)
    assert ciphertext != SECRET
    assert SECRET not in ciphertext
    assert adapter.encrypt(SECRET) != ciphertext  # fresh IV every time
    assert adapter.decrypt(ciphertext) == SECRET


def test_rotation_keeps_old_ciphertext_readable_and_reseals_under_the_new_key() -> None:
    old, new = _key(), _key()
    with override_settings(MFA_ENCRYPTION_KEYS=[old]):
        ciphertext = BenemsMFAAdapter().encrypt("seed")
    with override_settings(MFA_ENCRYPTION_KEYS=[new, old]):
        assert BenemsMFAAdapter().decrypt(ciphertext) == "seed"
        rotated = reseal(ciphertext, KeyRing.MFA)
    with override_settings(MFA_ENCRYPTION_KEYS=[new]):
        assert unseal(rotated, KeyRing.MFA) == "seed"
        with pytest.raises(InvalidToken):
            unseal(ciphertext, KeyRing.MFA)


def test_ciphertext_from_an_unknown_key_is_refused() -> None:
    with override_settings(MFA_ENCRYPTION_KEYS=[_key()]):
        ciphertext = BenemsMFAAdapter().encrypt("seed")
    with override_settings(MFA_ENCRYPTION_KEYS=[_key()]), pytest.raises(InvalidToken):
        BenemsMFAAdapter().decrypt(ciphertext)


def test_tampered_ciphertext_is_refused() -> None:
    ciphertext = seal("seed", KeyRing.MFA)
    flipped = ciphertext[:-6] + ("A" if ciphertext[-6] != "A" else "B") + ciphertext[-5:]
    with pytest.raises(InvalidToken):
        unseal(flipped, KeyRing.MFA)


def test_plaintext_is_never_passed_through() -> None:
    with pytest.raises(InvalidToken):
        BenemsMFAAdapter().decrypt(SECRET)


def test_missing_keys_fail_closed() -> None:
    from django.core.exceptions import ImproperlyConfigured

    with override_settings(MFA_ENCRYPTION_KEYS=[]), pytest.raises(ImproperlyConfigured):
        seal("seed", KeyRing.MFA)


def test_signup_is_closed_and_email_is_normalized() -> None:
    adapter = BenemsAccountAdapter()
    assert adapter.is_open_for_signup(factory.get("/")) is False
    assert adapter.clean_email("  Person@Example.INVALID ") == "person@example.invalid"


@override_settings(TRUSTED_PROXY_COUNT=2)
def test_client_ip_survives_a_short_forwarded_header() -> None:
    request = factory.get("/", HTTP_X_FORWARDED_FOR="203.0.113.9", REMOTE_ADDR="10.0.0.5")
    assert BenemsAccountAdapter().get_client_ip(request) == "10.0.0.5"


def test_consume_dummy_password_hash_runs() -> None:
    BenemsAccountAdapter().consume_dummy_password_hash("anything at all")


def test_only_the_browser_client_is_configured() -> None:
    assert tuple(settings.HEADLESS_CLIENTS) == ("browser",)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "path", ["/api/v1/auth/app/v1/auth/login", "/api/app/v1/auth/login", "/api/v1/auth/app/session"]
)
def test_app_client_routes_are_not_served(path: str) -> None:
    response = Client().post(path, {}, content_type="application/json")
    assert response.status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/v1/auth/login"),
        ("post", "/api/v1/sessions/revoke-others"),
        ("post", "/api/v1/invitations/accept"),
        ("delete", "/api/v1/sessions/00000000-0000-0000-0000-000000000001"),
    ],
)
def test_unsafe_requests_without_a_csrf_token_get_json_403(method: str, path: str) -> None:
    client = Client(enforce_csrf_checks=True)
    response = getattr(client, method)(path, "{}", content_type="application/json")
    assert response.status_code == 403
    body = response.json()
    assert body["error"]["code"] == "csrf_failed"
    assert body["request_id"] == response.headers["X-Request-Id"]


def _authenticator(user: AppUser, kind: str) -> Authenticator:
    authenticator: Authenticator = Authenticator.objects.create(user=user, type=kind, data={})
    return authenticator


@pytest.mark.django_db
def test_adding_an_authenticator_completes_enrolment_and_is_audited() -> None:
    user = AppUser.objects.create_user("new@example.invalid")
    recovery_codes = _authenticator(user, Authenticator.Type.RECOVERY_CODES)
    authenticator_added.send(sender=Authenticator, request=None, user=user, authenticator=recovery_codes)
    user.refresh_from_db()
    assert user.must_enroll_mfa  # recovery codes alone are not a second factor

    totp = _authenticator(user, Authenticator.Type.TOTP)
    authenticator_added.send(sender=Authenticator, request=None, user=user, authenticator=totp)
    user.refresh_from_db()
    assert not user.must_enroll_mfa
    assert user.mfa_enrolled_at is not None
    assert AuditEvent.objects.filter(action="mfa.authenticator_added", resource_id=str(user.pk)).count() == 2


@pytest.mark.django_db
def test_an_account_that_requires_a_passkey_is_not_enrolled_by_an_app() -> None:
    user = AppUser.objects.create_user("strict@example.invalid", requires_passkey=True)
    totp = _authenticator(user, Authenticator.Type.TOTP)
    authenticator_added.send(sender=Authenticator, request=None, user=user, authenticator=totp)
    user.refresh_from_db()
    assert user.must_enroll_mfa


@pytest.mark.django_db
def test_the_last_second_factor_cannot_be_deleted() -> None:
    user = AppUser.objects.create_user("member@example.invalid", must_enroll_mfa=False)
    adapter = BenemsMFAAdapter()
    totp = _authenticator(user, Authenticator.Type.TOTP)
    codes = _authenticator(user, Authenticator.Type.RECOVERY_CODES)
    assert not adapter.can_delete_authenticator(totp)
    assert adapter.can_delete_authenticator(codes)
    passkey = _authenticator(user, Authenticator.Type.WEBAUTHN)
    assert adapter.can_delete_authenticator(totp)
    assert adapter.can_delete_authenticator(passkey)


@pytest.mark.django_db
def test_removing_the_only_second_factor_requires_enrolment_again() -> None:
    user = AppUser.objects.create_user("member@example.invalid", must_enroll_mfa=False)
    totp = _authenticator(user, Authenticator.Type.TOTP)
    totp.delete()
    authenticator_removed.send(sender=Authenticator, request=None, user=user, authenticator=totp)
    user.refresh_from_db()
    assert user.must_enroll_mfa
    assert AuditEvent.objects.filter(action="mfa.authenticator_removed").exists()


@pytest.mark.django_db
def test_reseal_command_moves_every_stored_secret_to_the_newest_key() -> None:
    old, new = _key(), _key()
    user = AppUser.objects.create_user("member@example.invalid", must_enroll_mfa=False)
    with override_settings(MFA_ENCRYPTION_KEYS=[old]):
        Authenticator.objects.create(
            user=user, type=Authenticator.Type.TOTP, data={"secret": seal(SECRET, KeyRing.MFA)}
        )
        Authenticator.objects.create(
            user=user, type=Authenticator.Type.RECOVERY_CODES, data={"seed": seal("s", KeyRing.MFA)}
        )
        with rls_transaction(SYSTEM_CONTEXT):
            enqueue_outbox_event("identity.invitation_issued", {"sealed_token": seal("token", KeyRing.OUTBOX)})
    with override_settings(MFA_ENCRYPTION_KEYS=[new, old]):
        out = io.StringIO()
        call_command("kh_reseal_secrets", stdout=out)
        assert json.loads(out.getvalue()) == {
            "resealed": {"authenticators": 2, "outbox_messages": 1, "subject_keys": 0, "membership_keys": 0}
        }
    with override_settings(MFA_ENCRYPTION_KEYS=[new]):
        totp = Authenticator.objects.get(type=Authenticator.Type.TOTP)
        assert unseal(totp.data["secret"], KeyRing.MFA) == SECRET
        assert (
            unseal(Authenticator.objects.get(type=Authenticator.Type.RECOVERY_CODES).data["seed"], KeyRing.MFA) == "s"
        )
        assert unseal(OutboxMessage.objects.get().payload["sealed_token"], KeyRing.OUTBOX) == "token"


@pytest.mark.django_db
def test_reseal_stops_when_a_value_has_no_key() -> None:
    user = AppUser.objects.create_user("member@example.invalid", must_enroll_mfa=False)
    with override_settings(MFA_ENCRYPTION_KEYS=[_key()]):
        Authenticator.objects.create(
            user=user, type=Authenticator.Type.TOTP, data={"secret": seal(SECRET, KeyRing.MFA)}
        )
    with override_settings(MFA_ENCRYPTION_KEYS=[_key()]), pytest.raises(CommandError, match="cannot be decrypted"):
        call_command("kh_reseal_secrets", stdout=io.StringIO())
