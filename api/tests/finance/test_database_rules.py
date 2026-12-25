"""What the database itself refuses, asked directly as a role that row-level security binds."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from functools import partial
from typing import Any

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import F, Model
from django.utils import timezone

from apps.finance.models import (
    EventBudgetLine,
    FinancialRecord,
    FundMovement,
    FundPool,
    FundPoolWithdrawal,
    MissionAllocation,
)
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, actor_context_for_user, rls_transaction
from tests.conftest import as_probe
from tests.finance.support import Treasury, across, new_event, new_pool, on_event

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.security_authz,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database", "probe_role"),
]
EVENT_TABLES: list[type[Model]] = [EventBudgetLine, FinancialRecord, MissionAllocation]


def context(user: AppUser) -> ActorContext:
    found = actor_context_for_user(user)
    assert found is not None
    return found


def refused(ctx: ActorContext | None, change: Callable[[], object], match: str = "") -> None:
    with pytest.raises(DatabaseError, match=match or None), transaction.atomic(), as_probe(ctx):
        change()


def refused_at_the_end(ctx: ActorContext, match: str, change: Callable[[], object]) -> None:
    def change_and_finish() -> None:
        with rls_transaction(ctx):
            change()
            settle()

    with pytest.raises(IntegrityError, match=match or None):
        change_and_finish()


def settle() -> None:
    """Run the checks that otherwise wait for the end of the transaction."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


@pytest.fixture
def full(treasury: Treasury) -> Treasury:
    treasury.line()
    treasury.record()
    treasury.paid()
    treasury.asked()
    return treasury


def test_each_event_sees_only_its_own_rows(full: Treasury) -> None:
    outsider = on_event(Role.MISSION_COORDINATOR, new_event())
    no_role = across(Role.SCHOLARSHIP_REVIEWER)
    tables: list[type[Model]] = [*EVENT_TABLES, FundMovement]
    for model in tables:
        rows = model._default_manager
        with as_probe(context(full.budgeter)):
            assert rows.count() == 1, model
        for ctx in (context(outsider), context(no_role), None):
            with as_probe(ctx):
                assert rows.count() == 0, model


def test_the_pools_are_closed_to_everyone_on_an_event(full: Treasury) -> None:
    leader_of_the_event = on_event(Role.LEADERSHIP_COORDINATOR, full.event)
    for user in (full.drafter, full.budgeter, leader_of_the_event):
        with as_probe(context(user)):
            assert not FundPool.objects.exists()
            assert not FundPoolWithdrawal.objects.exists()
            assert [row.kind for row in FundMovement.objects.all()] == ["ALLOCATION_DISBURSEMENT"]
            assert not FundMovement.objects.filter(fund_pool__isnull=False).exists()
    with as_probe(context(full.keeper)):
        assert FundPool.objects.count() == 1
        assert FundMovement.objects.filter(fund_pool=full.pool).count() == 2


def test_an_event_leg_can_never_name_the_pool(full: Treasury) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        event_leg = FundMovement.objects.get(event_id=full.event.pk)
        pool_leg = FundMovement.objects.get(kind="POOL_ALLOCATION_DEBIT")
    assert (event_leg.fund_pool_id, pool_leg.event_id) == (None, None)
    values = {
        name: getattr(event_leg, name)
        for name in ("transfer_group_id", "kind", "currency", "delta_minor", "allocation_id", "event_id")
    }
    with pytest.raises(IntegrityError), rls_transaction(context(full.keeper)):
        FundMovement.objects.create(
            **values, fund_pool=full.pool, recorded_by=full.keeper, recorded_at=timezone.now(), event_scope_kind="EVENT"
        )


def test_a_movement_never_changes_or_goes(full: Treasury) -> None:
    def everything() -> list[object]:
        with rls_transaction(SYSTEM_CONTEXT):
            return list(FundMovement.objects.order_by("pk").values_list())

    before = everything()
    changes: list[Callable[[], object]] = [
        lambda: FundMovement.objects.update(reference="Other"),
        lambda: FundMovement.objects.all()._raw_delete("default"),
    ]
    for change in changes:
        with as_probe(context(full.keeper)):
            assert change() == 0, "nobody's role reaches a movement to change it"
        for actor in (SYSTEM_CONTEXT, context(full.keeper)):
            with pytest.raises(DatabaseError), rls_transaction(actor):
                change()
    refused(SYSTEM_CONTEXT, changes[0])
    refused(SYSTEM_CONTEXT, changes[1])
    assert everything() == before


@pytest.mark.parametrize("ctx", ["keeper", "system"])
def test_a_paid_allocation_never_changes_or_goes(treasury: Treasury, ctx: str) -> None:
    row = treasury.paid()
    actor = SYSTEM_CONTEXT if ctx == "system" else context(treasury.keeper)
    mine = MissionAllocation.objects.filter(pk=row.pk)
    changes: list[dict[str, Any]] = [
        {"amount_minor": 1},
        {"description": "Other"},
        {"status": "DRAFT"},
        {"disbursement_reference": "Other"},
        {"archived_at": timezone.now(), "archived_by": treasury.keeper, "archive_reason": "Gone"},
    ]
    for change in changes:
        with pytest.raises(DatabaseError, match="a paid allocation never changes"), rls_transaction(actor):
            mine.update(**change, version=F("version") + 1)
    with pytest.raises(DatabaseError), rls_transaction(actor):
        mine._raw_delete("default")


@pytest.mark.parametrize(
    "change",
    [
        {"amount_minor": 1},
        {"currency": "USD"},
        {"description": "Other"},
        {"need_label": "Other"},
        {"recipient_count": 5},
        {"support_kind": "SCHOLARSHIP"},
    ],
    ids=str,
)
def test_an_approved_allocation_keeps_its_terms(treasury: Treasury, change: dict[str, Any]) -> None:
    row = treasury.approved()
    with (
        pytest.raises(DatabaseError, match="withdraw the approval before changing it"),
        rls_transaction(context(treasury.drafter)),
    ):
        MissionAllocation.objects.filter(pk=row.pk).update(**change, version=F("version") + 1)


def test_the_list_of_drafters_only_grows_by_the_person_acting(treasury: Treasury) -> None:
    row = treasury.draft()
    other = uuid.uuid4()
    for drafters in ([], [treasury.approver.pk], [treasury.drafter.pk, other], [other, treasury.drafter.pk]):
        with pytest.raises(DatabaseError), rls_transaction(context(treasury.approver)):
            MissionAllocation.objects.filter(pk=row.pk).update(drafted_by_ids=drafters, version=2)
    with (
        pytest.raises(DatabaseError, match="whoever changes it counts among its drafters"),
        rls_transaction(context(treasury.approver)),
    ):
        MissionAllocation.objects.filter(pk=row.pk).update(amount_minor=1, version=2)


def test_facts_about_where_a_record_belongs_never_change(full: Treasury) -> None:
    elsewhere = new_event()
    with rls_transaction(SYSTEM_CONTEXT):
        withdrawal = FundPoolWithdrawal.objects.get()
    tries: list[tuple[type[Model], dict[str, Any]]] = [
        (FundPool, {"currency": "USD"}),
        (FundPool, {"created_by": full.second}),
        (FundPoolWithdrawal, {"amount_minor": withdrawal.amount_minor + 1}),
        (FundPoolWithdrawal, {"requested_by": full.second}),
        *((model, {"event_id": elsewhere.pk}) for model in EVENT_TABLES),
        *((model, {"created_by": full.keeper}) for model in EVENT_TABLES),
        (EventBudgetLine, {"currency": "USD"}),
    ]
    for model, change in tries:
        with pytest.raises(DatabaseError), rls_transaction(SYSTEM_CONTEXT):
            model._default_manager.update(**change, version=F("version") + 1)


def test_a_settled_withdrawal_never_changes(treasury: Treasury) -> None:
    treasury.fund(60_000)
    row = treasury.execute(treasury.granted())
    with (
        pytest.raises(DatabaseError, match="a settled withdrawal never changes"),
        rls_transaction(context(treasury.keeper)),
    ):
        FundPoolWithdrawal.objects.filter(pk=row.pk).update(decision_note="Other", version=F("version") + 1)


def test_a_balance_without_its_movement_is_refused_at_the_end(treasury: Treasury) -> None:
    refused_at_the_end(
        context(treasury.keeper),
        "a pool holds what its movements add up to",
        lambda: FundPool.objects.filter(pk=treasury.pool.pk).update(balance_minor=5, version=2),
    )


def _leg(treasury: Treasury, **values: Any) -> FundMovement:
    return FundMovement.objects.create(
        **{
            "transfer_group_id": uuid.uuid4(),
            "currency": "KES",
            "recorded_by": treasury.keeper,
            "recorded_at": timezone.now(),
            **values,
        }
    )


def test_a_movement_without_the_balance_or_its_other_half_is_refused(treasury: Treasury) -> None:
    row = treasury.approved()
    treasury.fund(row.amount_minor)
    keeper = context(treasury.keeper)
    refused_at_the_end(
        keeper,
        "a pool holds what",
        lambda: _leg(treasury, kind="POOL_DEPOSIT", fund_pool=treasury.pool, delta_minor=5),
    )
    refused_at_the_end(
        keeper,
        "the legs of a movement",
        lambda: _leg(
            treasury,
            kind="ALLOCATION_DISBURSEMENT",
            event_id=treasury.event.pk,
            event_scope_kind="EVENT",
            allocation_id=row.pk,
            delta_minor=row.amount_minor,
        ),
    )


def test_marking_as_paid_without_moving_money_is_refused(treasury: Treasury) -> None:
    row, waiting, now = treasury.approved(), treasury.granted(), timezone.now()
    refused_at_the_end(
        context(treasury.keeper),
        "money that was paid",
        lambda: MissionAllocation.objects.filter(pk=row.pk).update(
            status="DISBURSED", disbursed_by=treasury.keeper, disbursed_at=now, version=F("version") + 1
        ),
    )
    refused_at_the_end(
        context(treasury.third),
        "money that was paid",
        lambda: FundPoolWithdrawal.objects.filter(pk=waiting.pk).update(
            status="EXECUTED", executed_by=treasury.third, executed_at=now, version=F("version") + 1
        ),
    )


def test_every_real_payment_passes_the_checks_at_the_end(full: Treasury) -> None:
    full.fund(60_000)
    full.execute(full.granted())
    settle()


def test_a_charge_never_uses_a_line_of_another_event_or_currency(treasury: Treasury) -> None:
    dollars, elsewhere = treasury.line(currency=Currency.USD), treasury.line(event=new_event())
    record, row = treasury.record(), treasury.draft()
    budgeter, drafter = context(treasury.budgeter), context(treasury.drafter)
    records = FinancialRecord.objects.filter(pk=record.pk)
    drafts = MissionAllocation.objects.filter(pk=row.pk)
    for line in (dollars, elsewhere):
        refused_at_the_end(budgeter, "on_its_events_line", partial(records.update, budget_line=line, version=2))
        refused_at_the_end(drafter, "on_its_events_line", partial(drafts.update, budget_line=line, version=2))


def test_people_write_only_in_their_own_name_and_reach(treasury: Treasury) -> None:
    other = new_event()
    line: dict[str, Any] = {
        "category": "MEALS",
        "description": "Lunch",
        "currency": "KES",
        "planned_minor": 5,
        "event_scope_kind": "EVENT",
    }
    budgeter = context(treasury.budgeter)
    refused(budgeter, lambda: EventBudgetLine.objects.create(**line, event_id=other.pk, created_by=treasury.budgeter))
    refused(
        budgeter,
        lambda: EventBudgetLine.objects.create(**line, event_id=treasury.event.pk, created_by=treasury.keeper),
    )
    viewer = on_event(Role.RETREAT_COORDINATOR, treasury.event)
    refused(
        context(viewer),
        lambda: EventBudgetLine.objects.create(**line, event_id=treasury.event.pk, created_by=viewer),
    )
    refused(
        budgeter,
        lambda: FundPool.objects.create(code="NEW", name="New", currency="KES", created_by=treasury.budgeter),
    )
    refused(
        context(treasury.drafter),
        lambda: _leg(
            treasury,
            kind="POOL_DEPOSIT",
            fund_pool=treasury.pool,
            delta_minor=5,
            recorded_by=treasury.drafter,
        ),
    )
    kept = treasury.line()
    with as_probe(context(viewer)):
        assert EventBudgetLine.objects.filter(pk=kept.pk).exists()
        assert EventBudgetLine.objects.filter(pk=kept.pk).update(planned_minor=1, version=2) == 0
        assert EventBudgetLine.objects.filter(pk=kept.pk)._raw_delete("default") == 0


def test_a_pool_starts_empty_whoever_opens_it(treasury: Treasury) -> None:
    pool = new_pool(treasury.keeper)
    with pytest.raises(DatabaseError, match="a pool starts empty"), rls_transaction(context(treasury.keeper)):
        FundPool.objects.create(code="FULL", name="Full", currency="KES", balance_minor=5, created_by=treasury.keeper)
    assert pool.balance_minor == 0
