from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from apps.platform.domain.errors import ConflictError, PermissionDeniedError, ValidationError
from apps.teams.domain import rules
from apps.teams.domain.enums import DutyPeriod, DutyScopeType, TaskCommand, TaskState, TeamMemberStatus

TODAY = date(2026, 6, 15)
YESTERDAY, TOMORROW = TODAY - timedelta(days=1), TODAY + timedelta(days=1)
S, C = TaskState, TaskCommand
MOVES = {
    (S.TODO, S.IN_PROGRESS),
    (S.TODO, S.BLOCKED),
    (S.TODO, S.DONE),
    (S.TODO, S.CANCELLED),
    (S.IN_PROGRESS, S.BLOCKED),
    (S.IN_PROGRESS, S.DONE),
    (S.IN_PROGRESS, S.CANCELLED),
    (S.BLOCKED, S.IN_PROGRESS),
    (S.BLOCKED, S.CANCELLED),
    (S.DONE, S.TODO),
    (S.CANCELLED, S.TODO),
}
MANAGER = rules.Authority("Event coordinator", "pol.team.manage.v2")


def _member(**changes: object) -> rules.MemberFacts:
    facts = {"is_archived": False, "active_until": None, "on_leave": False} | changes
    return rules.MemberFacts(**facts)  # type: ignore[arg-type]


def _participant(*roles: str, **changes: object) -> rules.ParticipantFacts:
    return rules.ParticipantFacts(_member(**changes), frozenset(roles))


def test_the_day_is_the_one_where_the_organization_works() -> None:
    assert rules.organization_date(datetime(2026, 6, 14, 20, 59, tzinfo=UTC)) == date(2026, 6, 14)
    assert rules.organization_date(datetime(2026, 6, 14, 21, 0, tzinfo=UTC)) == TODAY


def test_a_member_has_a_first_and_a_last_name() -> None:
    assert rules.clean_member_name("  Amina   Otieno ") == "Amina Otieno"
    for name in ("Amina", "   ", "Amina " + "o" * rules.MAX_NAME):
        with pytest.raises(ValidationError):
            rules.clean_member_name(name)


@pytest.mark.parametrize(
    ("member", "status", "takes_work"),
    [
        (_member(), TeamMemberStatus.ACTIVE, True),
        (_member(active_until=TODAY), TeamMemberStatus.ACTIVE, True),
        (_member(on_leave=True), TeamMemberStatus.ON_LEAVE, True),
        (_member(active_until=YESTERDAY, on_leave=True), TeamMemberStatus.INACTIVE, False),
        (_member(is_archived=True), TeamMemberStatus.INACTIVE, False),
    ],
)
def test_who_is_active_and_who_takes_work(
    member: rules.MemberFacts, status: TeamMemberStatus, takes_work: bool
) -> None:
    assert member.status(TODAY) == status
    assert member.takes_work(TODAY) is takes_work


def test_work_goes_only_to_members_who_can_take_it() -> None:
    rules.check_takes_work([_member(), _member(on_leave=True)], TODAY)
    for member in (None, _member(is_archived=True), _member(active_until=YESTERDAY)):
        with pytest.raises(ConflictError):
            rules.check_takes_work([_member(), member], TODAY)


def test_dates_run_forwards() -> None:
    rules.check_member_dates(TODAY, TODAY)
    rules.check_duty_dates(None, TODAY)
    with pytest.raises(ValidationError):
        rules.check_member_dates(TODAY, YESTERDAY)
    with pytest.raises(ValidationError):
        rules.check_duty_dates(TODAY, YESTERDAY)


def test_a_duty_names_a_scope_unless_it_is_for_the_organization() -> None:
    rules.check_duty_scope(DutyScopeType.ORGANIZATION, None)
    rules.check_duty_scope(DutyScopeType.EVENT, uuid.uuid4())
    for kind, scope_id in ((DutyScopeType.ORGANIZATION, uuid.uuid4()), (DutyScopeType.SCHOOL, None)):
        with pytest.raises(ValidationError):
            rules.check_duty_scope(kind, scope_id)


@pytest.mark.parametrize(
    ("start", "end", "period"),
    [
        (None, None, DutyPeriod.CURRENT),
        (TODAY, TODAY, DutyPeriod.CURRENT),
        (TOMORROW, None, DutyPeriod.UPCOMING),
        (None, YESTERDAY, DutyPeriod.PAST),
    ],
)
def test_when_a_duty_applies(start: date | None, end: date | None, period: DutyPeriod) -> None:
    assert rules.duty_period(start, end, TODAY) == period


def test_the_next_person_starts_the_day_after() -> None:
    assert rules.handover_start(TODAY) == TOMORROW
    with pytest.raises(ValidationError):
        rules.handover_start(date.max)


def test_a_task_takes_exactly_the_eleven_steps() -> None:
    taken = set()
    for state in TaskState:
        for command in TaskCommand:
            try:
                taken.add((state, rules.move_task(state, command, "Because")))
            except ConflictError:
                continue
    assert taken == MOVES


def test_some_steps_need_a_reason() -> None:
    assert rules.move_task(S.TODO, C.START, "") == S.IN_PROGRESS
    assert rules.move_task(S.TODO, C.COMPLETE, "") == S.DONE
    for state, command in ((S.TODO, C.BLOCK), (S.TODO, C.CANCEL), (S.DONE, C.REOPEN)):
        with pytest.raises(ValidationError):
            rules.move_task(state, command, "  ")


@pytest.mark.parametrize("command", list(TaskCommand))
def test_a_manager_may_take_every_step(command: TaskCommand) -> None:
    taken = rules.decide_task_transition_authority(
        command, manager=MANAGER, participant=_participant("Graduate"), today=TODAY
    )
    assert taken == MANAGER


@pytest.mark.parametrize("command", [C.START, C.BLOCK, C.COMPLETE])
@pytest.mark.parametrize("member", [{}, {"on_leave": True}, {"active_until": TODAY}])
def test_people_on_the_task_move_it_along(command: TaskCommand, member: dict[str, object]) -> None:
    taken = rules.decide_task_transition_authority(
        command,
        manager=None,
        participant=_participant("Retreat coordinator", "Content editor", **member),
        today=TODAY,
    )
    assert taken == rules.Authority("Content editor", rules.PARTICIPANT_POLICY, as_participant=True)


@pytest.mark.parametrize(
    ("command", "participant"),
    [
        (C.CANCEL, _participant("Content editor")),
        (C.REOPEN, _participant("Content editor")),
        (C.START, None),
        (C.START, _participant()),
        (C.START, _participant("Content editor", is_archived=True)),
        (C.START, _participant("Content editor", active_until=YESTERDAY)),
    ],
)
def test_nobody_else_moves_a_task(command: TaskCommand, participant: rules.ParticipantFacts | None) -> None:
    with pytest.raises(PermissionDeniedError):
        rules.decide_task_transition_authority(command, manager=None, participant=participant, today=TODAY)


def test_a_task_names_its_people_and_place_consistently() -> None:
    owner, other, event, session = (uuid.uuid4() for _ in range(4))

    def check(
        people: list[uuid.UUID],
        *,
        event_id: uuid.UUID | None = None,
        session_id: uuid.UUID | None = None,
        required: bool = False,
    ) -> None:
        rules.check_task(
            owner_id=owner,
            collaborator_ids=people,
            required_for_event=required,
            event_id=event_id,
            session_id=session_id,
        )

    check([other], event_id=event, session_id=session, required=True)
    for people in ([owner], [other, other], [uuid.uuid4() for _ in range(rules.MAX_COLLABORATORS + 1)]):
        with pytest.raises(ValidationError):
            check(people)
    with pytest.raises(ValidationError):
        check([], session_id=session)
    with pytest.raises(ValidationError):
        check([], required=True)


def test_a_closed_task_is_never_overdue() -> None:
    assert rules.is_overdue(S.TODO, YESTERDAY, TODAY)
    assert not rules.is_overdue(S.DONE, YESTERDAY, TODAY)
    assert not rules.is_overdue(S.TODO, TODAY, TODAY)
    assert not rules.is_overdue(S.TODO, None, TODAY)
