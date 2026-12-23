from __future__ import annotations

import itertools
import time
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode, UserSession
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

_counter = itertools.count(1)
BACKEND = "django.contrib.auth.backends.ModelBackend"
AUDIT_TRUNCATE_TRIGGER = "platform_auditevent_no_truncate"
GOOD_PASSWORD = "correct horse battery staple 42"  # noqa: S105 (test-only value)


def grant(user: AppUser, role: Role, scope_type: ScopeType = ScopeType.ORGANIZATION, **extra: Any) -> RoleGrant:
    with rls_transaction(SYSTEM_CONTEXT):
        return RoleGrant.objects.create(user=user, role=role.value, scope_type=scope_type.value, **extra)


def register_scope(kind: ScopeType, name: str, parent: ScopeNode | None = None) -> ScopeNode:
    with rls_transaction(SYSTEM_CONTEXT):
        return ScopeNode.register(kind, name, parent=parent, created_by=None, now=timezone.now())


@pytest.fixture
def make_user() -> Callable[..., AppUser]:
    def build(*roles: Role, email: str = "") -> AppUser:
        user = AppUser.objects.create_user(email or f"user{next(_counter)}@example.invalid", must_enroll_mfa=False)
        for role in roles:
            grant(user, role)
        return user

    return build


def sign_in(user: AppUser, *, step_up: bool = True, csrf: bool = False) -> Client:
    """A client with a bound server-side session; step_up marks it MFA-verified just now."""
    client = Client(enforce_csrf_checks=csrf)
    client.force_login(user, backend=BACKEND)
    assert client.get("/api/v1/me").status_code == 200
    if step_up:
        UserSession.objects.filter(user=user).update(mfa_verified_at=timezone.now())
    return client


def record_mfa(client: Client, user: AppUser, *, seconds_ago: float = 0) -> None:
    """The session record a successful MFA check leaves behind."""
    session = client.session
    session["account_authentication_methods"] = [{"method": "mfa", "at": time.time() - seconds_ago, "type": "totp"}]
    session["account_authentication_methods_user"] = str(user.pk)
    session.save()


def post(client: Client, path: str, body: object | None = None, *, key: str | None = None) -> Any:
    headers = {"Idempotency-Key": key or uuid.uuid4().hex}
    return client.post(path, body if body is not None else {}, content_type="application/json", headers=headers)


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup: None, django_db_blocker: Any) -> None:
    """Transactional tests empty the tables with TRUNCATE between tests, which the audit table refuses.
    The guard is switched off for the test database; the test that checks it switches it back on inside
    its own transaction."""
    with django_db_blocker.unblock(), connection.cursor() as cursor:
        if connection.vendor == "postgresql":
            cursor.execute(f"ALTER TABLE platform_auditevent DISABLE TRIGGER {AUDIT_TRUNCATE_TRIGGER}")
