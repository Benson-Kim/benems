"""Builders for schools, beneficiaries and the people who work with them. Every name is invented."""

from __future__ import annotations

import itertools
import uuid
from datetime import timedelta
from typing import Any

from django.db import connection
from django.test import Client
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.roles import ORGANIZATION_SCOPE_FORBIDDEN_ROLES, ROLE_SCOPES, Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode, UserSession
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import School, SchoolCategory
from tests.conftest import BACKEND, grant, register_scope

_numbers = itertools.count(1)


def new_school(name: str = "") -> School:
    number = next(_numbers)
    scope = register_scope(ScopeType.SCHOOL, name or f"Hillside School {number}")
    with rls_transaction(SYSTEM_CONTEXT):
        return School.objects.create(
            id=scope.pk, scope=scope, code=f"SCH{number}", name=scope.name, category=SchoolCategory.COUNTY
        )


def new_account(name: str = "Asha Example") -> AppUser:
    with rls_transaction(SYSTEM_CONTEXT):
        return AppUser.objects.create_user(
            f"person{next(_numbers)}@example.invalid", must_enroll_mfa=False, display_name=name
        )


def staff(role: Role, school: School | None = None, **extra: Any) -> AppUser:
    """Someone holding ``role`` at ``school``, or across the organization."""
    user = new_account(f"{role.value} person")
    give(user, role, school, **extra)
    return user


def give(user: AppUser, role: Role, school: School | None = None, **extra: Any) -> RoleGrant:
    if school is None:
        return grant(user, role, **extra)
    return grant(user, role, ScopeType.SCHOOL, scope_id=school.pk, scope_ref=school.name, **extra)


def holder_of(role: Role) -> AppUser:
    """Someone with this role in the widest place it can be held."""
    user = new_account(f"{role.value} holder")
    if role not in ORGANIZATION_SCOPE_FORBIDDEN_ROLES:
        grant(user, role)
        return user
    kind = ROLE_SCOPES.get(role, ScopeType.EVENT)
    place = register_scope(kind, f"Place {next(_numbers)}")
    grant(user, role, kind, scope_id=place.pk, scope_ref=place.name)
    return user


def replace_access(user: AppUser, role: Role, school: School) -> RoleGrant:
    """Ends what the person held and gives them this. Access never changes role or place while it lasts."""
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())
    return give(user, role, school)


def graduate_account(school: School | None = None, name: str = "Asha Example") -> AppUser:
    """An account that may be linked to a beneficiary, and is not yet."""
    user = new_account(name)
    give(user, Role.GRADUATE, school or new_school())
    return user


def new_beneficiary(school: School, name: str = "Baraka Example", **extra: Any) -> Beneficiary:
    values = {"stage": BeneficiaryStage.GRADUATE.value, "kh_code": f"TEST-{next(_numbers):05d}", **extra}
    with rls_transaction(SYSTEM_CONTEXT):
        return Beneficiary.objects.create(school=school, full_name=name, **values)


def graduate_scope(row: Beneficiary) -> ScopeNode:
    """The scope that opens one graduate's own pages, which has the id and the code of their record."""
    with rls_transaction(SYSTEM_CONTEXT):
        return ScopeNode.register(
            ScopeType.GRADUATE, row.kh_code, parent=None, created_by=None, now=timezone.now(), record_id=row.pk
        )


def new_graduate(school: School, name: str = "Baraka Example", **grant_extra: Any) -> tuple[AppUser, Beneficiary]:
    """A beneficiary with a linked account that holds a Graduate grant."""
    user = new_account(name)
    give(user, Role.GRADUATE, school, **grant_extra)
    return user, new_beneficiary(school, name, user=user)


def expired() -> dict[str, Any]:
    now = timezone.now()
    return {"valid_from": now - timedelta(days=30), "valid_until": now - timedelta(days=1)}


def signed_in(user: AppUser, *, step_up: bool = True) -> Client:
    """A signed-in client. Sign-in writes to the account, which row-level security allows the system only;
    the request itself runs outside that context, as the server refuses requests left inside a transaction."""
    client = Client()
    with rls_transaction(SYSTEM_CONTEXT):
        client.force_login(user, backend=BACKEND)
    assert client.get("/api/v1/me").status_code == 200
    if step_up:
        with rls_transaction(SYSTEM_CONTEXT):
            UserSession.objects.filter(user=user).update(mfa_verified_at=timezone.now())
    return client


def send(
    client: Client,
    path: str,
    body: object | None = None,
    *,
    version: int | None = None,
    key: str | None = "",
    method: str = "post",
) -> Any:
    """A JSON write with a fresh Idempotency-Key ("" makes one, None sends none) and If-Match when given."""
    headers = {}
    if key is not None:
        headers["Idempotency-Key"] = key or str(uuid.uuid4())
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    return getattr(client, method)(path, body or {}, content_type="application/json", headers=headers)


def on_server_database() -> bool:
    return connection.vendor == "postgresql"
