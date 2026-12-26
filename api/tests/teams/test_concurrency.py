"""Rules that must hold when requests arrive together. Every piece of work has its own connection."""

from __future__ import annotations

import threading
from collections.abc import Callable
from functools import partial
from typing import Any

import pytest
from django.db import transaction
from django.utils import timezone

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.identity.services.grants import disable_user
from apps.platform.services.audit import verify_audit_chain
from apps.platform.services.durable_store import FileStore
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.erasure import decide_erasure, request_erasure, run_erasure
from apps.teams.domain.enums import TaskCommand
from apps.teams.domain.errors import AccountLinkError
from apps.teams.models import Task, TaskChange, TaskCollaborator, TeamMember
from apps.teams.services import duties, members, tasks
from tests.teams.support import REASON, Team, fresh, match, new_team, person, run_together

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_race,
    pytest.mark.django_db(transaction=True),
    pytest.mark.usefixtures("production_database"),
]
ROUNDS = 3


@pytest.fixture
def team(transactional_db: None) -> Team:
    return new_team()


@pytest.fixture(autouse=True)
def the_audit_chain_stays_whole(transactional_db: None) -> object:
    yield
    assert verify_audit_chain()[1] is None


def _link(team: Team, member: TeamMember, account: AppUser) -> Callable[[], object]:
    return partial(
        members.link_account, team.admin, member.pk, account.pk, expected=match(member.version), now=timezone.now()
    )


def test_an_account_joins_one_member_only(team: Team) -> None:
    for _ in range(ROUNDS):
        account = person()
        outcomes = run_together([_link(team, team.member(), account) for _ in range(2)])
        assert sorted(outcomes) == ["AccountLinkError", "ok"]


def test_linking_an_account_and_disabling_it_take_turns(team: Team) -> None:
    for _ in range(ROUNDS):
        member, account = team.member(), person()
        outcomes = run_together(
            [
                _link(team, member, account),
                partial(disable_user, team.admin, account.pk, "Left", now=timezone.now()),
            ]
        )
        # Either order is fine; a link made to an account already closed is not.
        assert outcomes[1] == "ok"
        assert outcomes[0] in {"ok", "AccountLinkError"}
        assert (fresh(member).user_id is not None) == (outcomes[0] == "ok")


def _while_a_task_is_being_given(team: Team, member: TeamMember, work: Callable[[], object]) -> list[str]:
    """Start ``work`` while a task that names the member is written but not yet saved."""
    outcome: list[str] = []
    late = threading.Thread(target=lambda: outcome.extend(run_together([work])))
    with transaction.atomic():
        new = tasks.NewTask(title="Plan", owner_id=member.pk)
        tasks.create_task(team.manager, new, now=timezone.now())
        late.start()
        late.join(timeout=2)
        assert late.is_alive(), outcome
    late.join(timeout=60)
    return outcome


def test_an_unlink_waits_for_a_task_being_given_and_remembers_the_account(team: Team) -> None:
    member = team.member_with_account()
    unlink = partial(members.unlink_account, team.admin, member.pk, expected=match(member.version), now=timezone.now())
    assert _while_a_task_is_being_given(team, member, unlink) == ["ok"]
    assert (fresh(member).user_id, fresh(member).last_user_id) == (None, member.user_id)
    with pytest.raises(AccountLinkError):
        team.link(fresh(member), person())


def test_a_swap_waits_for_a_task_being_given_and_is_refused(team: Team) -> None:
    member, other = team.member_with_account(), person()

    def swap() -> None:
        with rls_transaction(SYSTEM_CONTEXT):
            TeamMember.objects.filter(pk=member.pk).update(user=other, last_user=other)

    assert _while_a_task_is_being_given(team, member, swap) == ["ProgrammingError"]
    assert fresh(member).user_id == member.user_id


def test_giving_a_task_and_unlinking_together_never_opens_a_named_member_to_a_swap(team: Team) -> None:
    for _ in range(ROUNDS):
        member = team.member_with_account()
        outcomes = run_together(
            [
                partial(tasks.create_task, team.manager, tasks.NewTask("Plan", owner_id=member.pk), now=timezone.now()),
                partial(
                    members.unlink_account,
                    team.admin,
                    member.pk,
                    expected=match(member.version),
                    now=timezone.now(),
                ),
            ]
        )
        assert outcomes == ["ok", "ok"]
        # Unlinked before the task was given, the member had no account that records could stand for.
        is_remembered = fresh(member).last_user_id is not None
        assert run_together([_link(team, fresh(member), person())]) == ["AccountLinkError" if is_remembered else "ok"]


def test_nobody_gains_an_account_or_work_while_they_are_erased(team: Team, tmp_path: object, settings: object) -> None:
    store = FileStore(tmp_path / "controls")  # type: ignore[operator]
    settings.RESTORE_CONTROL_DIRECTORY = str(store.root)  # type: ignore[attr-defined]
    second = person(Role.SYSTEM_ADMIN)
    for number in range(ROUNDS):
        member, account = team.member(), person()
        request = request_erasure(team.admin, "team_member", member.pk, REASON, now=timezone.now())
        decide_erasure(second, request.pk, approve=True, now=timezone.now())
        new = tasks.NewTask(title="Plan", owner_id=member.pk)
        joining = (
            _link(team, member, account)
            if number % 2
            else partial(tasks.create_task, team.manager, new, now=timezone.now())
        )
        outcomes = run_together([joining, partial(run_erasure, request.pk, store, now=timezone.now())])
        assert outcomes[1] == "ok"
        assert outcomes[0] in {"ok", "ConflictError", "MemberArchivedError", "MemberUnavailableError"}
        erased = fresh(member)
        assert (erased.name, erased.user_id, erased.archived_at is not None) == ("[erased]", None, True)


def test_two_people_adding_the_same_member_add_one(team: Team) -> None:
    for number in range(ROUNDS):
        new = members.NewMember(name=f"Amina Otieno{number}")
        add = [partial(members.create_member, user, new, now=timezone.now()) for user in (team.manager, team.admin)]
        assert sorted(run_together(add)) == ["DuplicateMemberNameError", "ok"]


def test_moving_a_task_to_another_event_and_completing_it_take_turns(team: Team) -> None:
    for _ in range(ROUNDS):
        task = team.task(event_id=team.event.pk)
        expected, now = match(task.version), timezone.now()
        elsewhere = {"event_id": team.other_event.pk}
        outcomes = run_together(
            [
                partial(tasks.update_task, team.manager, task.pk, elsewhere, expected=expected, now=now),
                partial(
                    tasks.transition_task, team.admin, task.pk, TaskCommand.COMPLETE, "", expected=expected, now=now
                ),
            ]
        )
        assert sorted(outcomes) == ["PreconditionFailedError", "ok"]
        after = fresh(task)
        assert after.version == 2
        assert (after.state == "DONE") != (after.event_scope_id == team.other_event.pk)


def test_reassigning_and_adding_collaborators_never_overlap(team: Team) -> None:
    for _ in range(ROUNDS):
        first, second = team.member(), team.member()
        task = team.task(first)
        expected, now = match(1), timezone.now()
        changes: tuple[dict[str, Any], ...] = ({"owner_id": second.pk}, {"collaborator_ids": [second.pk]})
        outcomes = run_together(
            [
                partial(tasks.update_task, user, task.pk, change, expected=expected, now=now)
                for user, change in zip((team.manager, team.admin), changes, strict=True)
            ]
        )
        assert sorted(outcomes) == ["PreconditionFailedError", "ok"]
        with rls_transaction(SYSTEM_CONTEXT):
            owner_id = Task.objects.values_list("owner_id", flat=True).get(pk=task.pk)
            assert not TaskCollaborator.objects.filter(task=task, member_id=owner_id).exists()


def test_archiving_someone_and_giving_them_work_take_turns(team: Team) -> None:
    for _ in range(ROUNDS):
        member, now = team.member(), timezone.now()
        new = tasks.NewTask(title="Plan", owner_id=member.pk)
        outcomes = run_together(
            [
                partial(members.archive_member, team.admin, member.pk, REASON, expected=match(1), now=now),
                partial(tasks.create_task, team.manager, new, now=now),
            ]
        )
        assert outcomes[0] == "ok"
        assert outcomes[1] in {"ok", "MemberUnavailableError"}


def test_a_duty_is_handed_over_once(team: Team) -> None:
    for _ in range(ROUNDS):
        duty, now = team.duty(), timezone.now()
        hand = [
            partial(
                duties.hand_over_duty,
                user,
                duty.pk,
                to_member_id=team.member().pk,
                until_date=now.date(),
                expected=match(1),
                now=now,
            )
            for user in (team.manager, team.admin)
        ]
        assert sorted(run_together(hand)) == ["PreconditionFailedError", "ok"]


def test_crossed_changes_never_wait_on_each_other(team: Team) -> None:
    """Each request names the same people and events, in a different order."""
    for _ in range(ROUNDS):
        one, two, now = team.member(), team.member(), timezone.now()
        first = team.task(one, event_id=team.event.pk)
        second = team.task(two, event_id=team.other_event.pk)
        outcomes = run_together(
            [
                partial(
                    tasks.update_task,
                    team.manager,
                    first.pk,
                    {"owner_id": two.pk, "event_id": team.other_event.pk},
                    expected=match(1),
                    now=now,
                ),
                partial(
                    tasks.update_task,
                    team.admin,
                    second.pk,
                    {"owner_id": one.pk, "event_id": team.event.pk},
                    expected=match(1),
                    now=now,
                ),
                partial(members.update_member, team.admin, one.pk, {"county": "Meru"}, expected=match(1), now=now),
                partial(members.update_member, team.manager, two.pk, {"county": "Embu"}, expected=match(1), now=now),
            ]
        )
        assert outcomes == ["ok"] * 4
        with rls_transaction(SYSTEM_CONTEXT):
            assert TaskChange.objects.filter(task__in=[first, second], kind="ASSIGNED").count() == 2
