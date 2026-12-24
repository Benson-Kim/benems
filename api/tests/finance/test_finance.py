from __future__ import annotations

import importlib
import uuid
from collections.abc import Callable
from dataclasses import replace

import pytest
from django.db import DatabaseError, connection, transaction

from apps.finance.domain import allocations as rules
from apps.finance.domain.allocations import STEPS, AllocationStatus, AllocationStep, MovementKind, take_step
from apps.finance.domain.money import Currency
from apps.finance.domain.students import set_student_directory
from apps.finance.models import (
    EventBudgetLine,
    FundMovement,
    FundPool,
    MissionAllocation,
    RecipientKind,
)
from apps.finance.selectors import allocations as allocation_reads
from apps.finance.selectors import budgets as budget_reads
from apps.finance.selectors import pools as pool_reads
from apps.finance.services import allocations, budgets, pools
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.missions.domain.programme import EventPhase
from apps.missions.services import events
from apps.platform.domain.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.services.rls import ActorContext, actor_context_for_user
from tests.conftest import as_probe, register_scope
from tests.programme import (
    Acting,
    Funded,
    as_person,
    funded_mission,
    make_draft,
    make_event,
    make_line,
    make_mission,
    make_pool,
    match,
    need_terms,
    new_user,
    refused,
    scoped_user,
    step,
    undone,
    without_triggers,
)

pytestmark = pytest.mark.django_db


def _balances(pool: FundPool) -> tuple[int, int, int]:
    pool.refresh_from_db()
    assert pool_reads.ledger_totals(pool.pk).matches(pool)
    return pool.pool_balance_minor, pool.reserved_minor, pool.spent_minor


def test_money_moves_from_reserved_to_spent_and_back(acting: Acting) -> None:
    m = funded_mission()
    with acting(m.first):
        draft = allocations.create_allocation(m.first, m.mission.pk, need_terms(m.line, 30_000))
    assert _balances(m.pool) == (100_000, 0, 0)
    with acting(m.second):
        approved = allocations.take_allocation_step(m.second, draft.pk, AllocationStep.APPROVE, if_match=match(1))
    assert _balances(m.pool) == (100_000, 30_000, 0)
    with acting(m.second):
        paid = allocations.take_allocation_step(m.second, draft.pk, AllocationStep.PAY, if_match=match(2))
    assert _balances(m.pool) == (100_000, 0, 30_000)
    with acting(m.second):
        closed = allocations.take_allocation_step(
            m.second, draft.pk, AllocationStep.REVERSE, if_match=match(3), reason="Wrong payee"
        )
    assert _balances(m.pool) == (100_000, 0, 0)
    assert [approved.status, paid.status, closed.status] == ["APPROVED", "PAID", "REVERSED"]
    assert closed.approved_by_id == m.second.pk
    kinds = FundMovement.objects.filter(allocation=draft).order_by("created_at").values_list("kind", flat=True)
    assert list(kinds) == ["RESERVE", "SPEND", "REFUND"]
    m.line.refresh_from_db()
    assert (m.line.reserved_minor, m.line.spent_minor) == (0, 0)


def test_reversing_an_unpaid_approval_releases_the_reservation(acting: Acting) -> None:
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
    with acting(m.second):
        with pytest.raises(ValidationError):
            allocations.take_allocation_step(m.second, approved.pk, AllocationStep.REVERSE, if_match=match(2))
        allocations.take_allocation_step(
            m.second, approved.pk, AllocationStep.REVERSE, if_match=match(2), reason="Cancelled"
        )
    assert _balances(m.pool) == (100_000, 0, 0)


@pytest.mark.security_authz
def test_nobody_who_shaped_an_allocation_can_approve_it(acting: Acting) -> None:
    m = funded_mission()
    third, outsider = (scoped_user(Role.MISSION_COORDINATOR, m.mission.pk) for _ in range(2))
    draft = make_draft(m.first, m.line)
    with acting(m.second):
        draft = allocations.edit_allocation(m.second, draft.pk, {"amount_minor": 12_000}, match(1))
    with acting(third):
        draft = allocations.edit_allocation(third, draft.pk, {"purpose": "Two water tanks"}, match(2))
        # Saving the same terms again adds nobody.
        draft = allocations.edit_allocation(third, draft.pk, {"purpose": "Two water tanks"}, match(3))
    assert draft.contributor_user_ids == [m.first.pk, m.second.pk, third.pk]
    for contributor in (m.first, m.second, third):
        with acting(contributor), pytest.raises(PermissionDeniedError) as refusal:
            allocations.take_allocation_step(contributor, draft.pk, AllocationStep.APPROVE, if_match=match(4))
        assert refusal.value.details["policy_id"].endswith("separation-of-duties")
    assert _balances(m.pool)[1] == 0
    with acting(outsider):
        done = allocations.take_allocation_step(outsider, draft.pk, AllocationStep.APPROVE, if_match=match(4))
    assert done.approved_by_id == outsider.pk


def test_an_administrator_who_drafts_cannot_approve_either(acting: Acting) -> None:
    m = funded_mission()
    draft = make_draft(m.admin, m.line)
    with acting(m.admin), pytest.raises(PermissionDeniedError):
        allocations.take_allocation_step(m.admin, draft.pk, AllocationStep.APPROVE, if_match=match(1))


def test_a_drafter_keeps_editing_while_the_rule_allows_it(acting: Acting, monkeypatch: pytest.MonkeyPatch) -> None:
    m = funded_mission()
    draft = make_draft(m.first, m.line)
    with acting(m.first):
        allocations.edit_allocation(m.first, draft.pk, {"amount_minor": 1}, match(1))
        monkeypatch.setattr(rules, "DRAFTERS_KEEP_EDITING", False)
        with pytest.raises(PermissionDeniedError):
            allocations.edit_allocation(m.first, draft.pk, {"amount_minor": 2}, match(2))
    with acting(m.second):
        allocations.edit_allocation(m.second, draft.pk, {"amount_minor": 2}, match(2))


@pytest.mark.parametrize("taken", list(AllocationStep))
@pytest.mark.parametrize("status", list(AllocationStatus))
def test_only_listed_steps_are_legal(status: AllocationStatus, taken: AllocationStep) -> None:
    if (status, taken) in STEPS:
        assert take_step(status, taken).status != status
    else:
        with pytest.raises(ConflictError):
            take_step(status, taken)


def test_an_approved_allocation_is_reversed_never_edited(acting: Acting) -> None:
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
    with acting(m.first):
        with pytest.raises(ConflictError, match="Reverse it"):
            allocations.edit_allocation(m.first, approved.pk, {"amount_minor": 1}, match(2))
        with pytest.raises(ConflictError):
            allocations.take_allocation_step(
                m.first, approved.pk, AllocationStep.DISCARD, if_match=match(2), reason="No"
            )


def test_an_approval_needs_money_in_the_pool_and_room_in_the_plan(acting: Acting) -> None:
    poor = funded_mission(balance=9_999)
    tight = funded_mission(planned=9_999)
    for m, words in ((poor, "fund pool"), (tight, "budget line")):
        draft = make_draft(m.first, m.line)
        with acting(m.second), pytest.raises(ConflictError, match=words):
            allocations.take_allocation_step(m.second, draft.pk, AllocationStep.APPROVE, if_match=match(1))
        assert _balances(m.pool)[1:] == (0, 0)
    unfunded = make_draft(poor.first, make_line(poor.admin, poor.mission.pk))
    with acting(poor.second), pytest.raises(ConflictError, match="no fund pool"):
        allocations.take_allocation_step(poor.second, unfunded.pk, AllocationStep.APPROVE, if_match=match(1))


def test_a_withdrawal_leaves_what_is_committed(acting: Acting) -> None:
    m = funded_mission()
    step(m.second, make_draft(m.first, m.line, 60_000), AllocationStep.APPROVE)
    m.pool.refresh_from_db()
    leader = new_user(Role.LEADERSHIP_COORDINATOR)

    def withdraw(amount: int) -> FundPool:
        return pools.adjust_pool(
            leader,
            m.pool.pk,
            kind=MovementKind.WITHDRAWAL,
            amount_minor=amount,
            reason="Returned to donor",
            if_match=match(m.pool.version),
        )

    with acting(leader):
        with pytest.raises(ConflictError):
            withdraw(40_001)
        withdraw(40_000)
    assert _balances(m.pool) == (60_000, 60_000, 0)


@pytest.mark.security_authz
def test_an_event_role_reaches_only_the_finances_of_its_event(acting: Acting) -> None:
    mine, other = funded_mission(), funded_mission()
    foreign = make_draft(other.first, other.line)
    with acting(mine.first):
        assert [x.pk for x in budget_reads.list_lines(mine.first, mine.mission.pk, cursor=None, limit=9).items] == [
            mine.line.pk
        ]
        for attempt in (
            lambda: budget_reads.list_lines(mine.first, other.mission.pk, cursor=None, limit=9),
            lambda: budget_reads.get_line(mine.first, other.line.pk),
            lambda: budgets.update_line(mine.first, other.line.pk, {"planned_minor": 1}, match(2)),
            lambda: allocation_reads.list_allocations(mine.first, other.mission.pk, cursor=None, limit=9),
            lambda: allocation_reads.get_allocation(mine.first, foreign.pk),
            lambda: allocations.edit_allocation(mine.first, foreign.pk, {"amount_minor": 1}, match(1)),
            lambda: allocations.create_allocation(mine.first, other.mission.pk, need_terms(other.line)),
            lambda: allocations.take_allocation_step(mine.first, foreign.pk, AllocationStep.APPROVE, if_match=match(1)),
        ):
            with pytest.raises(NotFoundError):
                attempt()
        with pytest.raises(PermissionDeniedError):
            pool_reads.list_pools(mine.first, cursor=None, limit=9)
        with pytest.raises(PermissionDeniedError):
            pool_reads.get_pool(mine.first, mine.pool.pk)


@pytest.mark.security_authz
def test_only_pool_authority_commits_more_of_a_pool(acting: Acting) -> None:
    m = funded_mission(planned=50_000)
    with acting(m.first):
        with pytest.raises(PermissionDeniedError):
            budgets.update_line(m.first, m.line.pk, {"planned_minor": 50_001}, match(2))
        budgets.update_line(m.first, m.line.pk, {"planned_minor": 40_000}, match(2))
        with pytest.raises(PermissionDeniedError):
            budgets.fund_line(m.first, m.line.pk, None, match(3))
    with acting(m.admin):
        budgets.update_line(m.admin, m.line.pk, {"planned_minor": 90_000}, match(3))


def test_committed_money_keeps_its_line_and_pool(acting: Acting) -> None:
    m = funded_mission()
    step(m.second, make_draft(m.first, m.line, 20_000), AllocationStep.APPROVE)
    another = make_pool(m.admin)
    dollars = make_pool(m.admin, currency=Currency.USD)
    fresh = make_line(m.admin, m.mission.pk)
    with acting(m.admin):
        with pytest.raises(ConflictError, match="committed"):
            budgets.fund_line(m.admin, m.line.pk, another.pk, match(3))
        with pytest.raises(ConflictError, match="below"):
            budgets.update_line(m.admin, m.line.pk, {"planned_minor": 19_999}, match(3))
        with pytest.raises(ValidationError, match="currency"):
            budgets.fund_line(m.admin, fresh.pk, dollars.pk, match(1))


def test_a_cancelled_mission_takes_no_new_spending_but_gives_money_back(acting: Acting) -> None:
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
    waiting = make_draft(m.first, m.line)
    with as_person(m.admin):
        events.update_event(m.admin, m.mission.pk, {"phase": EventPhase.CANCELLED}, match(1))
    with acting(m.second):
        with pytest.raises(ConflictError):
            allocations.take_allocation_step(m.second, waiting.pk, AllocationStep.APPROVE, if_match=match(1))
        with pytest.raises(ConflictError):
            allocations.create_allocation(m.second, m.mission.pk, need_terms(m.line))
        allocations.take_allocation_step(
            m.second, approved.pk, AllocationStep.REVERSE, if_match=match(2), reason="Trip cancelled"
        )
    assert _balances(m.pool) == (100_000, 0, 0)


def test_an_allocation_names_one_recipient_that_exists(acting: Acting) -> None:
    m = funded_mission()
    school = register_scope(ScopeType.SCHOOL, "Hilltop School")
    known = uuid.uuid4()

    class Directory:
        def can_receive_support(self, student_id: uuid.UUID) -> bool:
            return student_id == known

    base = need_terms(m.line)

    def draft(**changes: object) -> MissionAllocation:
        return allocations.create_allocation(
            m.first,
            m.mission.pk,
            replace(base, **changes),  # type: ignore[arg-type]
        )

    student = {"recipient_kind": RecipientKind.BENEFICIARY, "need": "", "people_count": None}
    to_school = {"recipient_kind": RecipientKind.SCHOOL, "need": "", "people_count": 12}
    with acting(m.first):
        with pytest.raises(ValidationError, match="by name"):
            draft(**student, beneficiary_id=known)
        previous = set_student_directory(Directory())
        try:
            named = draft(**student, beneficiary_id=known)
            with pytest.raises(ConflictError, match="already"):
                draft(**student, beneficiary_id=known)
            with pytest.raises(ValidationError, match="by name"):
                draft(**student, beneficiary_id=uuid.uuid4())
        finally:
            set_student_directory(previous)
        assert named.beneficiary_id == known
        assert draft(**to_school, school_id=school.pk).school_kind == "SCHOOL"
        for wrong in (
            {"beneficiary_id": known},
            {"people_count": None},
            {**to_school},
            {**to_school, "school_id": m.mission.pk},
            {**to_school, "school_id": school.pk, "people_count": None},
        ):
            with pytest.raises(ValidationError):
                draft(**wrong)


def test_a_line_of_another_mission_is_refused_without_saying_it_exists(acting: Acting) -> None:
    mine, other = funded_mission(), funded_mission()
    messages = set()
    with acting(mine.first):
        for line_id in (other.line.pk, uuid.uuid4()):
            terms = replace(need_terms(mine.line), budget_line_id=line_id)
            with pytest.raises(ValidationError) as refusal:
                allocations.create_allocation(mine.first, mine.mission.pk, terms)
            messages.add(refusal.value.message)
    assert len(messages) == 1


def test_a_stale_version_is_refused(acting: Acting) -> None:
    m = funded_mission()
    draft = make_draft(m.first, m.line)
    with acting(m.first):
        allocations.edit_allocation(m.first, draft.pk, {"amount_minor": 1}, match(1))
    with acting(m.second), pytest.raises(PreconditionFailedError):
        allocations.take_allocation_step(m.second, draft.pk, AllocationStep.APPROVE, if_match=match(1))


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_refuses_an_allocation_across_events_or_currencies(acting: Acting) -> None:
    m, other = funded_mission(), funded_mission()
    dollars = make_line(m.admin, m.mission.pk, currency=Currency.USD)
    draft = make_draft(m.first, m.line)
    rows = MissionAllocation.objects.filter(pk=draft.pk)

    def copy(**changes: object) -> MissionAllocation:
        values = {f.attname: getattr(draft, f.attname) for f in MissionAllocation._meta.concrete_fields}
        return MissionAllocation.objects.create(**{**values, "id": uuid.uuid4(), **changes})

    with as_person(m.admin):
        for attempt in (
            lambda: copy(budget_line_id=other.line.pk),
            lambda: copy(mission_id=other.mission.pk),
            lambda: copy(currency="USD"),
            lambda: copy(budget_line_id=dollars.pk),
            lambda: rows.update(budget_line=other.line),
            lambda: rows.update(currency="USD"),
        ):
            refused("23503", attempt)
        refused("23503", lambda: EventBudgetLine.objects.filter(pk=dollars.pk).update(fund_pool=m.pool))
        refused("42501", lambda: rows.update(mission=other.mission.pk))
        assert copy().pk
        school_kind = register_scope(ScopeType.EVENT, "Not a school")
        refused(
            "23503",
            lambda: copy(
                recipient_kind="SCHOOL", school_id=school_kind.pk, school_kind="SCHOOL", need="", people_count=3
            ),
        )


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_keeps_contributors_and_the_approver_apart() -> None:
    m = funded_mission()
    draft = make_draft(m.first, m.line)
    with as_person(m.second):
        draft = allocations.edit_allocation(m.second, draft.pk, {"amount_minor": 9}, match(1))
    rows = MissionAllocation.objects.filter(pk=draft.pk)
    both = [m.first.pk, m.second.pk]
    with as_person(m.second):
        for shorter in ([], [m.second.pk], [uuid.uuid4()]):
            refused("42501", rows.update, contributor_user_ids=shorter)
        # A longer list sent by a client is ignored too: only the database adds names, and only for changes.
        rows.update(contributor_user_ids=[*both, m.admin.pk])
        assert rows.get().contributor_user_ids == both
    with as_person(m.admin):
        rows.update(purpose="Changed behind the service")
        assert rows.get().contributor_user_ids == [*both, m.admin.pk]
    approve = {"status": "APPROVED", "approved_at": draft.created_at}
    draft.refresh_from_db()
    for person in (m.first, m.second, m.admin):
        with as_person(person), undone():
            _reserve(m.pool, draft, person.pk)
            refused("23514", rows.update, **approve, approved_by=person)
    outsider = new_user(Role.SYSTEM_ADMIN)
    with as_person(outsider):
        refused("42501", lambda: rows.update(**approve, approved_by=m.admin))
        refused("42501", lambda: rows.update(**approve))
        refused("23514", lambda: rows.update(status="PAID"))
    for column, value in (("contributor_user_ids", []), ("approved_by_id", m.first.pk)):
        with transaction.atomic(), without_triggers():
            refused("23514", rows.update, **{column: value})


def _reserve(pool: FundPool, draft: MissionAllocation, actor_id: uuid.UUID, **changes: object) -> None:
    values: dict[str, object] = {
        "fund_pool": pool,
        "budget_line_id": draft.budget_line_id,
        "allocation": draft,
        "kind": "RESERVE",
        "amount_minor": draft.amount_minor,
        "actor_id": actor_id,
    }
    FundMovement.objects.create(**{**values, **changes})


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_refuses_balances_that_no_movement_explains() -> None:
    m, other = funded_mission(), funded_mission()
    draft = make_draft(m.first, m.line)
    pool, line = FundPool.objects.filter(pk=m.pool.pk), EventBudgetLine.objects.filter(pk=m.line.pk)

    def settled(change: Callable[..., object], *args: object, **kwargs: object) -> None:
        change(*args, **kwargs)
        connection.check_constraints()

    def half_an_approval() -> None:
        _reserve(m.pool, draft, m.admin.pk)
        pool.update(reserved_minor=draft.amount_minor)
        line.update(reserved_minor=draft.amount_minor)

    with as_person(m.admin):
        for unexplained in (
            lambda: pool.update(pool_balance_minor=200_000),
            lambda: pool.update(spent_minor=1),
            lambda: line.update(reserved_minor=1),
            lambda: FundPool.objects.create(name="Invented", currency="KES", pool_balance_minor=1),
            lambda: EventBudgetLine.objects.create(
                event_id=m.mission.pk, currency="KES", category="SUPPORT", planned_minor=9, reserved_minor=1
            ),
            lambda: FundMovement.objects.create(fund_pool=m.pool, kind="DEPOSIT", amount_minor=1, actor=m.admin),
            lambda: _reserve(m.pool, draft, m.admin.pk),
            half_an_approval,
        ):
            refused("23514", settled, unexplained)
        misfits: tuple[dict[str, object], ...] = (
            {"fund_pool": other.pool},
            {"budget_line_id": other.line.pk, "fund_pool": other.pool},
            {"amount_minor": 1},
            {"kind": "SPEND"},
            {"kind": "REFUND"},
        )
        for misfit in misfits:
            refused("23514", _reserve, m.pool, draft, m.admin.pk, **misfit)
        refused("42501", FundPool.objects.filter(pk=make_pool(m.admin, 0).pk).update, currency="USD")


@pytest.mark.security_authz
@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_limits_what_an_event_role_changes_in_its_own_event(probe_role: str) -> None:
    m = funded_mission(planned=50_000)
    make_draft(m.first, m.line)
    unfunded = make_line(m.admin, m.mission.pk)
    editor = scoped_user(Role.EVENT_COORDINATOR, m.mission.pk)
    line = EventBudgetLine.objects.filter(pk=m.line.pk)
    with as_probe(actor_context_for_user(editor)):
        refused("42501", line.update, planned_minor=50_001)
        refused("42501", line.update, fund_pool=None)
        refused("42501", EventBudgetLine.objects.filter(pk=unfunded.pk).update, fund_pool=m.pool)
        assert line.update(planned_minor=40_000) == 1
        assert MissionAllocation.objects.update(status="DISCARDED", closed_reason="Mine") == 0
        assert MissionAllocation.objects.update(amount_minor=1) == 0


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_reason_an_allocation_closed_is_final() -> None:
    m = funded_mission()
    closed = step(m.first, make_draft(m.first, m.line), AllocationStep.DISCARD, "Not needed")
    with as_person(m.admin):
        refused("42501", MissionAllocation.objects.filter(pk=closed.pk).update, closed_reason="Rewritten")


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_holds_the_money_rules() -> None:
    m = funded_mission()
    draft = make_draft(m.first, m.line, 40_000)
    rows = MissionAllocation.objects.filter(pk=draft.pk)
    with as_person(m.second):
        refused("23514", lambda: rows.update(status="APPROVED", approved_by=m.second, approved_at=draft.created_at))
    approved = step(m.second, draft, AllocationStep.APPROVE)
    pool = FundPool.objects.filter(pk=m.pool.pk)
    line = EventBudgetLine.objects.filter(pk=m.line.pk)
    with as_person(m.admin):
        balances: tuple[dict[str, int], ...] = (
            {"reserved_minor": 100_001},
            {"reserved_minor": -1},
            {"spent_minor": 60_001},
            {"pool_balance_minor": 39_999},
        )
        for balance in balances:
            refused("23514", pool.update, **balance)
        refused("23514", lambda: line.update(planned_minor=39_999))
        refused("23514", lambda: line.update(fund_pool=make_pool(m.admin).pk))
        refused("42501", lambda: line.update(event=make_event(m.admin).pk))
        edits: tuple[dict[str, object], ...] = ({"amount_minor": 1}, {"purpose": "Something else"}, {"need": "x"})
        for change in edits:
            refused("42501", rows.update, **change)
        refused("42501", lambda: rows.update(approved_by=m.admin))
        refused("23514", lambda: rows.update(status="DRAFT", approved_by=None, approved_at=None))
        refused("23514", lambda: rows.update(status="PAID"))
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic():
            FundMovement.objects.filter(allocation=approved).delete()
        reserve = FundMovement.objects.get(allocation=approved)
        reserve.pk = uuid.uuid4()
        reserve.actor = m.admin
        refused("23514", lambda: reserve.save(force_insert=True))
        with transaction.atomic(), without_triggers():
            refused("23505", lambda: reserve.save(force_insert=True))


def test_missions_only(acting: Acting) -> None:
    admin = new_user(Role.SYSTEM_ADMIN)
    retreat = make_event(admin)
    make_mission(admin)
    line = make_line(admin, retreat.pk)
    with acting(admin), pytest.raises(NotFoundError):
        allocations.create_allocation(admin, retreat.pk, need_terms(line))


@pytest.mark.security_authz
def test_only_mission_and_system_roles_record_a_payment(acting: Acting) -> None:
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
    bystander = scoped_user(Role.EVENT_COORDINATOR, m.mission.pk)
    with acting(bystander):
        # They edit the budget and read the allocation, which gives no say over its payment.
        assert allocation_reads.get_allocation(bystander, approved.pk).pk == approved.pk
        with pytest.raises(PermissionDeniedError) as refusal:
            allocations.take_allocation_step(bystander, approved.pk, AllocationStep.PAY, if_match=match(2))
    assert refusal.value.details["policy_id"].startswith("pol.allocation.pay.v1")
    assert _balances(m.pool) == (100_000, 10_000, 0)


@pytest.mark.security_authz
@pytest.mark.parametrize("drafter", ["first", "admin"])
def test_a_contributor_neither_records_a_payment_nor_takes_it_back(acting: Acting, drafter: str) -> None:
    m = funded_mission()
    author = getattr(m, drafter)
    approved = step(m.second, make_draft(author, m.line), AllocationStep.APPROVE)
    with acting(author), pytest.raises(PermissionDeniedError) as refusal:
        allocations.take_allocation_step(author, approved.pk, AllocationStep.PAY, if_match=match(2))
    assert refusal.value.details["policy_id"].endswith("separation-of-duties")
    paid = step(m.second, approved, AllocationStep.PAY)
    with acting(author), pytest.raises(PermissionDeniedError) as refusal:
        allocations.take_allocation_step(
            author, paid.pk, AllocationStep.REVERSE, if_match=match(3), reason="Wrong payee"
        )
    assert refusal.value.details["policy_id"].endswith("separation-of-duties")
    assert _balances(m.pool) == (100_000, 0, 10_000)


def test_a_contributor_may_let_go_of_an_unpaid_reservation(acting: Acting) -> None:
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
    with acting(m.first):
        allocations.take_allocation_step(
            m.first, approved.pk, AllocationStep.REVERSE, if_match=match(2), reason="No longer needed"
        )
    assert _balances(m.pool) == (100_000, 0, 0)


def _set_phase(m: Funded, phase: EventPhase) -> None:
    with as_person(m.admin):
        events.update_event(m.admin, m.mission.pk, {"phase": phase}, match(1))


def test_a_finished_mission_settles_its_costs_and_a_cancelled_one_does_not(acting: Acting) -> None:
    finished, cancelled, archived = funded_mission(), funded_mission(), funded_mission()
    waiting = {
        m.mission.pk: step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
        for m in (finished, cancelled, archived)
    }
    _set_phase(finished, EventPhase.COMPLETED)
    _set_phase(cancelled, EventPhase.CANCELLED)
    with as_person(archived.admin):
        events.archive_event(archived.admin, archived.mission.pk, "Duplicate", match(1))
    for m in (cancelled, archived):
        with acting(m.second), pytest.raises(ConflictError):
            allocations.take_allocation_step(m.second, waiting[m.mission.pk].pk, AllocationStep.PAY, if_match=match(2))
        assert _balances(m.pool) == (100_000, 10_000, 0)
    with acting(finished.second):
        allocations.take_allocation_step(
            finished.second, waiting[finished.mission.pk].pk, AllocationStep.PAY, if_match=match(2)
        )
    assert _balances(finished.pool) == (100_000, 0, 10_000)


def test_a_cancelled_mission_keeps_its_budget_as_it_was(acting: Acting) -> None:
    m = funded_mission()
    unfunded = make_line(m.admin, m.mission.pk)
    _set_phase(m, EventPhase.CANCELLED)
    with acting(m.admin):
        attempts: tuple[Callable[[], object], ...] = (
            lambda: budgets.update_line(m.admin, m.line.pk, {"planned_minor": 1}, match(2)),
            lambda: budgets.fund_line(m.admin, unfunded.pk, m.pool.pk, match(1)),
        )
        for attempt in attempts:
            with pytest.raises(ConflictError):
                attempt()


@pytest.mark.parametrize("amount", [0, -1])
def test_no_movement_of_nothing_or_less(acting: Acting, amount: int) -> None:
    m = funded_mission()
    for kind in MovementKind:
        with pytest.raises(ValidationError, match="more than zero"):
            m.pool.post_movement(kind, amount)
    with acting(m.admin), pytest.raises(ValidationError, match="more than zero"):
        pools.adjust_pool(
            m.admin,
            m.pool.pk,
            kind=MovementKind.DEPOSIT,
            amount_minor=amount,
            reason="Correction",
            if_match=match(m.pool.version),
        )
    assert _balances(m.pool) == (100_000, 0, 0)


def _system_of(user: AppUser) -> ActorContext:
    context = actor_context_for_user(user)
    assert context is not None
    return context.as_system()


@pytest.mark.security_authz
@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
@pytest.mark.parametrize(("first", "then"), [("RELEASE", "SPEND"), ("SPEND", "RELEASE"), ("RELEASE", "REFUND")])
def test_the_database_never_both_spends_and_releases_a_reservation(probe_role: str, first: str, then: str) -> None:
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line, 40_000), AllocationStep.APPROVE)
    with as_probe(_system_of(m.second)), undone():
        _reserve(m.pool, approved, m.second.pk, kind=first)
        refused("23514", _reserve, m.pool, approved, m.second.pk, kind=then)
        assert FundMovement.objects.filter(allocation=approved).count() == 2


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_refuses_balances_that_agree_with_a_spent_and_released_reservation(probe_role: str) -> None:
    """The balances alone add up here, so only the set of movements shows that the money left twice."""
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line, 40_000), AllocationStep.APPROVE)
    other = step(m.second, make_draft(m.first, m.line, 40_000), AllocationStep.APPROVE)
    assert other.status == "APPROVED"

    def both() -> None:
        with without_triggers():
            for kind in ("SPEND", "RELEASE"):
                _reserve(m.pool, approved, m.second.pk, kind=kind)
        for table in (FundPool.objects.filter(pk=m.pool.pk), EventBudgetLine.objects.filter(pk=m.line.pk)):
            table.update(reserved_minor=0, spent_minor=40_000)
        connection.check_constraints()
        MissionAllocation.objects.filter(pk=approved.pk).update(status="PAID")
        connection.check_constraints()

    with as_person(m.second):
        refused("23514", both)


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_every_status_has_exactly_its_own_movements() -> None:
    m = funded_mission()
    draft = make_draft(m.first, m.line)
    rows = MissionAllocation.objects.filter(pk=draft.pk)
    ledger = importlib.import_module("apps.finance.migrations.0002_finance_rules").LEDGER_OF_STATUS
    assert set(ledger) == {status.value for status in AllocationStatus}

    def settle(status: str) -> None:
        closed = {"closed_reason": "Because"} if status in {"REVERSED", "DISCARDED"} else {"closed_reason": ""}
        signed = {} if status in {"DRAFT", "DISCARDED"} else {"approved_by": m.second, "approved_at": draft.created_at}
        with without_triggers():
            rows.update(status=status, **closed, **signed)
        rows.update(updated_at=draft.updated_at)
        connection.check_constraints()

    with as_person(m.second):
        for status in ("APPROVED", "PAID", "REVERSED"):
            refused("23514", settle, status)
        for kinds in (["RESERVE"], ["RESERVE", "SPEND"], ["RESERVE", "SPEND", "REFUND"], ["RESERVE", "RELEASE"]):
            legal = {status for status, sets in ledger.items() if ",".join(sorted(kinds)) in sets}
            with undone():
                with without_triggers():
                    for kind in kinds:
                        _reserve(m.pool, draft, m.second.pk, kind=kind)
                for status in AllocationStatus:
                    if status.value in legal:
                        with undone():
                            settle(status.value)
                    else:
                        refused("23514", settle, status.value)


@pytest.mark.security_authz
@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_the_database_keeps_contributors_and_other_roles_from_the_payment(probe_role: str) -> None:
    m = funded_mission()
    approved = step(m.second, make_draft(m.first, m.line), AllocationStep.APPROVE)
    rows = MissionAllocation.objects.filter(pk=approved.pk)
    for person in (m.first, scoped_user(Role.EVENT_COORDINATOR, m.mission.pk)):
        with as_probe(_system_of(person)), undone():
            _reserve(m.pool, approved, person.pk, kind="SPEND")
            refused("42501", rows.update, status="PAID")
    step(m.second, approved, AllocationStep.PAY)


@pytest.mark.production_database
@pytest.mark.usefixtures("production_database")
def test_a_closing_reason_is_given_exactly_when_an_allocation_closes() -> None:
    m = funded_mission()
    rows = MissionAllocation.objects.filter(pk=make_draft(m.first, m.line).pk)
    with as_person(m.admin):
        for reason in ("", "   ", " padded "):
            refused("23514", rows.update, status="DISCARDED", closed_reason=reason)
        with transaction.atomic(), without_triggers():
            refused("23514", rows.update, closed_reason="Too early")
        assert rows.update(status="DISCARDED", closed_reason="Not needed") == 1
