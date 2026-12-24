"""Which account stands behind a team profile. The person there sees and moves the tasks the profile is on."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.missions.services import retreats
from apps.platform.domain.errors import (
    ConflictError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.services.personal_data import ERASED_TEXT, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user
from apps.teams.models import TeamMember
from apps.teams.services import members, tasks
from tests.conftest import as_probe, change_account
from tests.programme import (
    Acting,
    as_person,
    make_day,
    make_event,
    make_session,
    match,
    member,
    new_user,
    refused,
    soon,
)

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz]


@pytest.fixture
def admin() -> AppUser:
    return new_user(Role.SYSTEM_ADMIN)


def test_only_whoever_manages_access_links_an_account(acting: Acting) -> None:
    profile, account = member(), new_user()
    leader = new_user(Role.LEADERSHIP_COORDINATOR)
    with acting(leader):
        assert members.update_member(leader, profile.pk, {"name": "Achieng"}, match(1)).version == 2
        with pytest.raises(PermissionDeniedError):
            members.link_account(leader, profile.pk, leader.pk, match(2))
    access = new_user(Role.ACCESS_ADMINISTRATOR)
    with acting(access):
        assert members.link_account(access, profile.pk, account.pk, match(2)).user_id == account.pk
        assert members.link_account(access, profile.pk, None, match(3)).user_id is None


@pytest.mark.parametrize(
    "closed", [{"is_active": False}, {"deactivated_at": timezone.now()}, {"recovery_pending": True}]
)
def test_an_account_that_cannot_sign_in_is_refused(admin: AppUser, acting: Acting, closed: dict[str, object]) -> None:
    profile, account = member(), new_user()
    change_account(account, **closed)
    with acting(admin), pytest.raises(ValidationError, match="sign in"):
        members.link_account(admin, profile.pk, account.pk, match(1))


def test_a_person_named_on_other_records_keeps_their_account(admin: AppUser, acting: Acting) -> None:
    owner, helper, former, guide = (member(user=new_user()) for _ in range(4))
    session = make_session(admin, make_day(admin, make_event(admin)), soon())
    with as_person(admin):
        draft = tasks.TaskDraft(title="Pack", owner_id=former.pk, collaborator_ids=(helper.pk,))
        task = tasks.create_task(admin, draft)
        tasks.update_task(admin, task.pk, {"owner_id": owner.pk}, match(1))
        retreats.assign_facilitator(admin, session.pk, guide.pk)
    someone = new_user()
    with acting(admin):
        for person in (owner, helper, former, guide):
            for target in (someone.pk, None):
                with pytest.raises(ConflictError, match="Other records"):
                    members.link_account(admin, person.pk, target, match(1))


def test_a_first_account_may_join_a_profile_that_already_has_tasks(admin: AppUser, acting: Acting) -> None:
    profile, account = member(), new_user()
    with as_person(admin):
        tasks.create_task(admin, tasks.TaskDraft(title="Pack", owner_id=profile.pk))
    with acting(admin):
        assert members.link_account(admin, profile.pk, account.pk, match(1)).user_id == account.pk


@pytest.mark.production_database
def test_erasing_a_person_takes_their_name_off_their_profile(
    admin: AppUser, production_database: None, probe_role: str
) -> None:
    account = new_user()
    profile, other = member("Zawadi Example", account), member("Baraka Example", new_user())
    with as_person(admin):
        members.archive_member(admin, profile.pk, "Zawadi moved away", match(1))
    change_account(account, is_active=False)
    subject = registry.load_subject("user", account.pk)
    assert subject is not None
    with as_probe(SYSTEM_CONTEXT):
        assert registry.erase(subject)["teams.TeamMember"] == 1
    profile.refresh_from_db()
    other.refresh_from_db()
    assert (profile.name, profile.archive_reason, profile.user_id) == (ERASED_TEXT, ERASED_TEXT, account.pk)
    assert (other.name, other.version) == ("Baraka Example", 1)
    with as_person(admin), pytest.raises(PreconditionFailedError):
        members.restore_member(admin, profile.pk, match(2))


@pytest.mark.production_database
def test_the_database_holds_the_same_rules(admin: AppUser, production_database: None, probe_role: str) -> None:
    free, named = member(), member(user=new_user())
    account, closed = new_user(), new_user()
    change_account(closed, is_active=False)
    with as_person(admin):
        tasks.create_task(admin, tasks.TaskDraft(title="Pack", owner_id=named.pk))
    leader = new_user(Role.LEADERSHIP_COORDINATOR)
    context = actor_context_for_user(leader)
    assert context is not None
    for actor in (context, context.as_system()):
        with as_probe(actor):
            refused("42501", TeamMember.objects.filter(pk=free.pk).update, user=leader)
            refused("42501", TeamMember.objects.create, name="Someone", user=leader)
    with as_probe(actor_context_for_user(admin)):
        refused("23514", TeamMember.objects.filter(pk=free.pk).update, user=closed)
        refused("23514", TeamMember.objects.filter(pk=named.pk).update, user=account)
        assert TeamMember.objects.filter(pk=free.pk).update(user=account) == 1
