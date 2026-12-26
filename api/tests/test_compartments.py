"""One grant at a time: which one a request works under, and what the rest of a person's access opens meanwhile."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.test import Client
from django.utils import timezone

from apps.documents.domain.purposes import Purpose
from apps.documents.services.access import Place, list_documents
from apps.exports.services.lists import list_waiting_exports
from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.identity.services.authorization import (
    authorize,
    authorize_whole_actor,
    load_actor,
    load_whole_actor,
)
from apps.identity.services.compartments import bootstrap_context, bound_compartment
from apps.identity.services.grants import revoke_role_grant
from apps.platform.domain.errors import CompartmentRequiredError, PermissionDeniedError
from apps.platform.http.etag import IfMatch
from apps.platform.models import IdempotencyRecord
from apps.platform.services.paging import Page
from apps.platform.services.rls import SYSTEM_CONTEXT, current_active_grant_id, rls_transaction
from apps.publications.services.snapshots import list_snapshots
from apps.retention.models import LegalHold
from apps.retention.services.erasure import list_erasures
from apps.retention.services.legal_holds import list_holds
from apps.retention.services.releases import list_releases
from apps.teams.services import members
from tests.conftest import (
    PROBE_ROLE,
    as_probe,
    change_account,
    choose,
    context_of,
    grant,
    post,
    register_scope,
    sign_in,
    under,
)

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz]

MakeUser = Callable[..., AppUser]
HEADER = "X-Active-Grant-Id"
HOLDS = "/api/v1/legal-holds"
REQUIRED, INACTIVE = (400, "active_compartment_required"), (403, "compartment_grant_inactive")


def _ask(client: Client, given: object | None = None, path: str = HOLDS) -> tuple[int, str]:
    response = client.get(path, headers={} if given is None else {HEADER: str(given)})
    return response.status_code, response.json().get("error", {}).get("code", "")


@pytest.fixture
def school() -> ScopeNode:
    return register_scope(ScopeType.SCHOOL, "Moi Girls")


def _at(user: AppUser, school: ScopeNode, role: Role = Role.SCHOOL_LIAISON, **extra: Any) -> RoleGrant:
    return grant(user, role, ScopeType.SCHOOL, scope_id=school.pk, scope_ref=school.name, **extra)


# Which grant a request works under


def test_the_only_compartment_is_taken_without_asking(make_user: MakeUser) -> None:
    steward = make_user(Role.RECORDS_STEWARD, Role.SCHOLARSHIP_COORDINATOR)
    assert _ask(sign_in(steward)) == (200, "")


def test_without_a_live_grant_there_is_nothing_to_work_under(make_user: MakeUser) -> None:
    user, now = make_user(), timezone.now()
    client = sign_in(user)
    assert _ask(client) == REQUIRED
    grant(user, Role.RECORDS_STEWARD, valid_from=now - timedelta(days=2), valid_until=now - timedelta(days=1))
    grant(user, Role.RECORDS_STEWARD, valid_from=now + timedelta(days=1))
    assert _ask(client) == REQUIRED


def test_between_two_scopes_or_two_clearances_the_person_chooses(make_user: MakeUser, school: ScopeNode) -> None:
    across, cleared = make_user(), make_user()
    wide, narrow = grant(across, Role.RECORDS_STEWARD), _at(across, school)
    plain, trusted = (
        grant(cleared, Role.RECORDS_STEWARD),
        grant(cleared, Role.SYSTEM_ADMIN, has_safeguarding_grant=True),
    )
    client = sign_in(across)
    assert _ask(client) == REQUIRED
    assert _ask(client, wide.pk) == (200, "")
    assert _ask(client, narrow.pk) == (403, "permission_denied")
    client = sign_in(cleared)
    assert _ask(client) == REQUIRED
    assert _ask(client, plain.pk) == _ask(client, str(trusted.pk).upper()) == (200, "")


@pytest.mark.parametrize("given", ["", "not-an-id", "{%s}", "urn:uuid:%s", "%s,%s", "null"])
def test_a_malformed_choice_is_never_ignored(make_user: MakeUser, given: str) -> None:
    steward = make_user(Role.RECORDS_STEWARD)
    own = str(RoleGrant.objects.get(user=steward).pk)
    response = sign_in(steward).get(HOLDS, headers={HEADER: given.replace("%s", own)})
    assert (response.status_code, response.json()["error"]["code"]) == REQUIRED
    assert set(response.json()) == {"status", "error", "request_id"}
    assert response.json()["request_id"] == response.headers["X-Request-Id"]
    assert response.headers["Cache-Control"] == "no-store, private"


def test_a_grant_that_is_not_live_and_the_persons_own_is_refused_alike(make_user: MakeUser) -> None:
    now, day = timezone.now(), timedelta(days=1)
    user, other = make_user(Role.RECORDS_STEWARD), make_user(Role.SYSTEM_ADMIN)
    refused = {
        "ended": grant(user, Role.CONTENT_EDITOR, valid_from=now - 2 * day, valid_until=now - day).pk,
        "later": grant(user, Role.RECORDS_STEWARD, valid_from=now + day).pk,
        "revoked": grant(user, Role.RECORDS_STEWARD, revoked_at=now).pk,
        "someone else's": RoleGrant.objects.get(user=other).pk,
        "nobody's": uuid.uuid4(),
    }
    client = sign_in(user)
    answers = {name: client.get(HOLDS, headers={HEADER: str(pk)}).json()["error"] for name, pk in refused.items()}
    assert {error["code"] for error in answers.values()} == {"compartment_grant_inactive"}
    assert len({error["message"] for error in answers.values()}) == 1
    assert _ask(client, uuid.uuid4()) == INACTIVE


def test_nothing_of_one_request_reaches_the_next(make_user: MakeUser) -> None:
    steward = make_user(Role.RECORDS_STEWARD)
    client = sign_in(steward)
    assert _ask(client) == (200, "")
    assert current_active_grant_id.get() is None
    assert _ask(Client()) == (401, "authentication_required")


def test_a_person_may_read_what_to_choose_from_without_choosing(make_user: MakeUser, school: ScopeNode) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    _at(user, school)
    client = sign_in(user)
    assert len(client.get("/api/v1/me").json()["grants"]) == 2
    # A choice has no effect there, not even a bad one, or it could lock the person out of choosing again.
    assert client.get("/api/v1/me", headers={HEADER: "nonsense"}).status_code == 200
    assert client.get("/api/v1/sessions").status_code == 200


def _access(user: AppUser, school: ScopeNode, compartments: int) -> None:
    if compartments:
        grant(user, Role.RECORDS_STEWARD)
        _at(user, school)
    else:
        now = timezone.now()
        grant(user, Role.RECORDS_STEWARD, valid_from=now - timedelta(days=2), valid_until=now - timedelta(days=1))


@pytest.mark.parametrize("compartments", [0, 2])
@pytest.mark.parametrize("path", ["/api/v1/public-figures", "/api/v1/team-members/me"])
def test_what_no_grant_decides_is_open_without_one(
    make_user: MakeUser, school: ScopeNode, path: str, compartments: int
) -> None:
    user = make_user()
    _access(user, school, compartments)
    client = sign_in(user)
    assert _ask(client) == REQUIRED
    assert _ask(client, path=path) == (200, "")
    assert _ask(client, "nonsense", path=path) == (200, "")
    assert _ask(Client(), path=path) == (401, "authentication_required")


@pytest.mark.production_database
@pytest.mark.parametrize("compartments", [0, 2])
def test_the_database_shows_people_their_own_team_record_without_a_grant(
    make_user: MakeUser, school: ScopeNode, served_as_probe: Callable[[], None], compartments: int
) -> None:
    admin, user = make_user(Role.SYSTEM_ADMIN), make_user(Role.MISSION_TEAM_MEMBER)
    now = timezone.now()
    member = members.create_member(admin, members.NewMember(name="Amani Baraka"), now=now).member
    unmodified = IfMatch(frozenset({f'"{member.version}"'}))
    members.link_account(admin, member.pk, user.pk, expected=unmodified, now=now)
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=user).update(revoked_at=now)
    _access(user, school, compartments)
    client = sign_in(user)
    served_as_probe()
    own = client.get("/api/v1/team-members/me").json()["member"]
    assert (own["id"], own["has_login"], own["user_id"]) == (str(member.pk), True, None)


# Services called without a request


def test_a_service_call_takes_the_only_compartment_or_none(make_user: MakeUser, school: ScopeNode) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    own = RoleGrant.objects.get(user=user)
    with bound_compartment(user) as ctx:
        assert (ctx.active_grant_id, current_active_grant_id.get()) == (own.pk, own.pk)
    assert current_active_grant_id.get() is None
    second = _at(user, school)
    with pytest.raises(CompartmentRequiredError), bound_compartment(user):
        pass
    with under(second), bound_compartment(user) as ctx:
        assert ctx.active_grant_id == second.pk


def test_the_actor_holds_the_chosen_grant_and_no_other(make_user: MakeUser, school: ScopeNode) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    wide, narrow = RoleGrant.objects.get(user=user), _at(user, school)
    assert [held.role for held in load_actor(user, active_grant_id=narrow.pk).grants] == [Role.SCHOOL_LIAISON]
    with under(wide):
        assert [held.role for held in load_actor(user).grants] == [Role.RECORDS_STEWARD]
    assert load_actor(user, active_grant_id=uuid.uuid4()).grants == ()


def test_without_a_grant_of_their_own_bound_a_person_has_no_authority(make_user: MakeUser) -> None:
    user, other = make_user(Role.RECORDS_STEWARD), make_user(Role.RECORDS_STEWARD)
    organization = AuthorizationContext(now=timezone.now())
    for chosen in (None, RoleGrant.objects.get(user=other)):
        with under(chosen):
            assert load_actor(user).grants == ()
            with pytest.raises(PermissionDeniedError):
                authorize(user, Action.LEGAL_HOLD_MANAGE, organization)
            assert [held.role for held in load_whole_actor(user).grants] == [Role.RECORDS_STEWARD]
            assert authorize_whole_actor(user, Action.LEGAL_HOLD_MANAGE, organization).allowed
    with bound_compartment(user):
        assert authorize(user, Action.LEGAL_HOLD_MANAGE, organization).allowed


SERVICES: dict[str, Callable[[AppUser], object]] = {
    "documents": lambda user: list_documents(
        user, Place(Purpose.BENEFICIARY_FILE, ScopeType.ORGANIZATION), now=timezone.now(), cursor=None, limit=10
    ),
    "exports": lambda user: list_waiting_exports(user, now=timezone.now(), cursor=None, limit=10),
    "publications": lambda user: list_snapshots(user, cursor=None, limit=10),
    "erasures": lambda user: list_erasures(user, Page(offset=0, limit=10), now=timezone.now()),
    "legal holds": lambda user: list_holds(user, Page(offset=0, limit=10), now=timezone.now()),
    "account releases": lambda user: list_releases(user, Page(offset=0, limit=10), now=timezone.now()),
}


@pytest.mark.parametrize("service", SERVICES)
def test_a_service_works_under_the_callers_own_grant(make_user: MakeUser, school: ScopeNode, service: str) -> None:
    user, other = make_user(Role.SYSTEM_ADMIN), make_user(Role.SYSTEM_ADMIN)
    SERVICES[service](user)
    assert current_active_grant_id.get() is None
    second = _at(user, school)
    with pytest.raises(CompartmentRequiredError):
        SERVICES[service](user)
    if service not in ("exports", "publications"):
        with under(second), pytest.raises(PermissionDeniedError):
            SERVICES[service](user)
        with under(RoleGrant.objects.get(user=other)), pytest.raises(PermissionDeniedError):
            SERVICES[service](user)


# What the database itself counts


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database", "probe_role")
def test_the_database_counts_nothing_until_a_grant_is_bound(make_user: MakeUser, school: ScopeNode) -> None:
    user, other = make_user(Role.RECORDS_STEWARD), make_user(Role.RECORDS_STEWARD)
    wide, narrow = RoleGrant.objects.get(user=user), _at(user, school)
    foreign = RoleGrant.objects.get(user=other)
    with rls_transaction(SYSTEM_CONTEXT):
        LegalHold.objects.create(subject_kind="user", subject_id=other.pk, reason="r", placed_at=timezone.now())
    roles = [Role.RECORDS_STEWARD.value, Role.SCHOOL_LIAISON.value]

    def counted(chosen: RoleGrant | None) -> tuple[int, int, int, int]:
        with as_probe(context_of(user, chosen)), connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM app_live_grant_rows(%s)", [roles])
            rows = cursor.fetchone()[0]
            cursor.execute("SELECT count(*) FROM app_live_grants(%s)", [roles])
            return rows, cursor.fetchone()[0], LegalHold.objects.count(), RoleGrant.objects.count()

    assert counted(None) == (0, 0, 0, 0)
    assert counted(wide) == (1, 1, 1, 1)
    assert counted(narrow) == (1, 1, 0, 1)
    assert counted(foreign) == (0, 0, 0, 0)


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database", "probe_role")
def test_reading_ones_own_grants_opens_nothing_else(make_user: MakeUser) -> None:
    user, other = make_user(Role.SYSTEM_ADMIN), make_user(Role.RECORDS_STEWARD)
    with rls_transaction(SYSTEM_CONTEXT):
        LegalHold.objects.create(subject_kind="user", subject_id=other.pk, reason="r", placed_at=timezone.now())
    with as_probe(bootstrap_context(user)), connection.cursor() as cursor:
        assert [held.user_id for held in RoleGrant.objects.all()] == [user.pk]
        assert not LegalHold.objects.exists()
        cursor.execute("SELECT app_is_bootstrap_self_mode(), app_has_role(%s)", [[Role.SYSTEM_ADMIN.value]])
        assert cursor.fetchone() == (True, False)


@pytest.mark.production_database
@pytest.mark.parametrize("ending", ["revoked", "ended", "closed", "deactivated", "under review"])
@pytest.mark.usefixtures("production_database", "probe_role")
def test_a_bound_grant_stops_counting_the_moment_it_ends(make_user: MakeUser, ending: str) -> None:
    user = make_user(Role.RECORDS_STEWARD)
    own, now = RoleGrant.objects.get(user=user), timezone.now()
    ctx = context_of(user, own)
    accounts: dict[str, dict[str, object]] = {
        "closed": {"is_active": False},
        "deactivated": {"deactivated_at": now},
        "under review": {"recovery_pending": True},
    }
    with rls_transaction(SYSTEM_CONTEXT):
        if ending == "revoked":
            RoleGrant.objects.filter(pk=own.pk).update(revoked_at=now)
        elif ending == "ended":
            RoleGrant.objects.filter(pk=own.pk).update(valid_from=now - timedelta(days=2), valid_until=now)
        else:
            change_account(user, **accounts[ending])
    with as_probe(ctx), connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM app_live_grant_rows(%s)", [[Role.RECORDS_STEWARD.value]])
        assert cursor.fetchone() == (0,)


# Stored replies


def _place(client: Client, subject: uuid.UUID, key: str) -> Any:
    return post(client, HOLDS, {"subject_kind": "user", "subject_id": str(subject), "reason": "Order"}, key=key)


def test_a_stored_reply_belongs_to_the_grant_it_was_given_under(make_user: MakeUser) -> None:
    user, subject, key = make_user(), make_user(), uuid.uuid4().hex
    first = grant(user, Role.RECORDS_STEWARD)
    second = grant(user, Role.SYSTEM_ADMIN, has_safeguarding_grant=True)
    client = choose(sign_in(user), first)
    assert _place(client, subject.pk, key).status_code == 201
    replayed = _place(client, subject.pk, key)
    assert (replayed.status_code, replayed.headers["Idempotent-Replayed"]) == (201, "true")
    switched = _place(choose(client, second), subject.pk, key)
    assert (switched.status_code, switched.json()["error"]["code"]) == (409, "idempotency_conflict")
    assert "Idempotent-Replayed" not in switched.headers


def test_a_stored_reply_ends_with_the_access_it_was_given_under(make_user: MakeUser, school: ScopeNode) -> None:
    user, admin, subject, key = make_user(), make_user(Role.SYSTEM_ADMIN), make_user(), uuid.uuid4().hex
    used, other = grant(user, Role.RECORDS_STEWARD), _at(user, school)
    assert _place(choose(sign_in(user), used), subject.pk, key).status_code == 201
    before = user.authorization_revision
    revoke_role_grant(admin, other.pk, "Moved", now=timezone.now())
    user.refresh_from_db()
    assert user.authorization_revision > before
    again = _place(choose(sign_in(user), used), subject.pk, key)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "idempotency_conflict")
    assert "Idempotent-Replayed" not in again.headers


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database", "probe_role")
def test_the_database_hides_a_stored_reply_after_a_switch(make_user: MakeUser) -> None:
    user, subject = make_user(), make_user()
    first = grant(user, Role.RECORDS_STEWARD)
    second = grant(user, Role.SYSTEM_ADMIN, has_safeguarding_grant=True)
    assert _place(choose(sign_in(user), first), subject.pk, uuid.uuid4().hex).status_code == 201

    def seen(chosen: RoleGrant | None) -> int:
        with as_probe(context_of(user, chosen)):
            return IdempotencyRecord.objects.count()

    assert [seen(first), seen(second), seen(None)] == [1, 0, 0]
    change_account(user, authorization_revision=user.authorization_revision + 1)
    assert seen(first) == 0


def test_the_probe_is_no_superuser(probe_role: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = %s", [PROBE_ROLE])
        assert (probe_role, cursor.fetchone()) == (PROBE_ROLE, (False,))
