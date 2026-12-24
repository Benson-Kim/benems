"""Rules that must hold when requests arrive together. Every worker has its own connection and starts at the
same barrier."""

from __future__ import annotations

import threading
import time
from functools import partial

import pytest

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.grants import disable_user
from apps.platform.domain.errors import AuthRequiredError
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.teams.models import TeamMember
from apps.teams.services import members
from tests.conftest import sign_in
from tests.programme import (
    as_person,
    change_account,
    match,
    member,
    new_user,
    run_together,
    while_held,
)

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]


def test_naming_an_account_while_its_access_changes_does_not_deadlock() -> None:
    """The change locks every account first. Reaching one after the audit lock, each side would wait for the other."""
    admin, other = new_user(Role.SYSTEM_ADMIN), new_user(Role.SYSTEM_ADMIN)
    account, profile = new_user(), member()

    def change_access_then_audit() -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            AppUser.objects.select_for_update().get(pk=account.pk)
            started.set()
            time.sleep(0.5)
            record_audit_event(action="test", resource_type="user", outcome="success", actor_id=other.pk)

    def name_the_account() -> None:
        started.wait(timeout=20)
        with as_person(admin):
            members.link_account(admin, profile.pk, account.pk, match(1))

    started = threading.Event()
    assert run_together([change_access_then_audit, name_the_account]) == ["ok", "ok"]


def test_linking_an_account_that_is_being_closed_waits_and_is_then_refused() -> None:
    admin, account, profile = new_user(Role.SYSTEM_ADMIN), new_user(), member()

    def close() -> None:
        change_account(account, is_active=False)

    def link() -> None:
        with as_person(admin):
            members.link_account(admin, profile.pk, account.pk, match(1))

    assert while_held(close, link) == "ValidationError"
    profile.refresh_from_db()
    assert profile.user_id is None


def test_a_deletion_waits_for_its_authors_access_being_taken_away_and_is_then_refused() -> None:
    admin, profile = new_user(Role.SYSTEM_ADMIN), member()
    client = sign_in(admin)
    with as_person(admin):
        members.archive_member(admin, profile.pk, "Left", match(1))
    answers: list[int] = []

    def deactivate() -> None:
        change_account(admin, is_active=False)

    def delete() -> None:
        path = f"/api/v1/team-members/{profile.pk}"
        answers.append(client.delete(path, headers={"If-Match": '"2"'}).status_code)

    assert while_held(deactivate, delete) == "ok"
    assert answers == [401]
    assert TeamMember.objects.filter(pk=profile.pk).exists()


def test_closing_an_account_waits_for_the_change_its_owner_is_making() -> None:
    admin, leader, profile = new_user(Role.SYSTEM_ADMIN), new_user(Role.LEADERSHIP_COORDINATOR), member()

    def rename(name: str, version: int) -> None:
        with as_person(leader):
            members.update_member(leader, profile.pk, {"name": name}, match(version))

    assert while_held(partial(rename, "Atieno", 1), partial(disable_user, admin, leader.pk, "Left")) == "ok"
    with pytest.raises(AuthRequiredError):
        rename("Too late", 2)
    profile.refresh_from_db()
    assert profile.name == "Atieno"
