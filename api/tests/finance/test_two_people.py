"""Who may take the next step after whom, for allocations and for money leaving a pool."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from functools import partial
from typing import Any

import pytest
from django.db import DatabaseError
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.finance.domain.enums import AllocationStatus, WithdrawalStatus
from apps.finance.domain.errors import InsufficientFundsError, RecipientNotEligibleError
from apps.finance.domain.fx import FX_RATE_SCALE
from apps.finance.models import FundPoolWithdrawal, MissionAllocation
from apps.finance.services import allocations, fx_quotes, fx_transfers, withdrawals
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant, ScopeNode
from apps.platform.domain.errors import ConflictError, PermissionDeniedError
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import change_account, context_of, grant
from tests.finance.support import REASON, Treasury, a_student, across, at, balance_matches, fresh, new_pool, new_student
from tests.people import new_account

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
LEADER = Role.LEADERSHIP_COORDINATOR


def appointed(by: AppUser, role: Role, days_ago: float = 0, event: ScopeNode | None = None) -> AppUser:
    """Whoever appoints someone is an administrator while they do it, and only that long."""
    user, since = new_account("A new colleague"), timezone.now() - timedelta(days=days_ago)
    extra: dict[str, Any] = {"approved_by": by, "created_at": since, "valid_from": since}
    if event is not None:
        extra |= {"scope_type": ScopeType.EVENT, "scope_id": event.pk, "scope_ref": event.name}
    authority = grant(by, Role.SYSTEM_ADMIN)
    grant(user, role, **extra)
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(pk=authority.pk).update(revoked_at=timezone.now())
    return user


def edit(treasury: Treasury, row: MissionAllocation, by: AppUser, amount: int) -> MissionAllocation:
    return allocations.edit_allocation(
        by, row.pk, {"amount_minor": amount}, recipient=None, expected=at(fresh(row).version), now=timezone.now()
    )


def test_nobody_who_drafted_an_allocation_approves_or_pays_it(treasury: Treasury) -> None:
    everyone = across(Role.SYSTEM_ADMIN)
    row = treasury.draft(by=everyone)
    with pytest.raises(PermissionDeniedError):
        treasury.approve(row, everyone)
    edit(treasury, row, treasury.approver, 50_000)
    with pytest.raises(PermissionDeniedError):
        treasury.approve(row, treasury.approver)
    treasury.approve(row, across(Role.SYSTEM_ADMIN))
    treasury.fund(50_000)
    with pytest.raises(PermissionDeniedError):
        treasury.pay(row, everyone)
    assert treasury.pay(row).status == AllocationStatus.DISBURSED


def test_whoever_approved_an_allocation_never_pays_it(treasury: Treasury) -> None:
    admin = across(Role.SYSTEM_ADMIN)
    row = treasury.approve(treasury.draft(), admin)
    treasury.fund(row.amount_minor)
    with pytest.raises(PermissionDeniedError):
        treasury.pay(row, admin)
    assert balance_matches(treasury.pool) == row.amount_minor
    treasury.pay(row)
    assert balance_matches(treasury.pool) == 0


@pytest.mark.parametrize("scoped", [True, False], ids=["on the event", "everywhere"])
def test_someone_the_drafter_has_just_appointed_cannot_approve(treasury: Treasury, scoped: bool) -> None:
    row = treasury.draft()

    def approver(days_ago: float) -> AppUser:
        return appointed(treasury.drafter, Role.MISSION_COORDINATOR, days_ago, event=treasury.event if scoped else None)

    with pytest.raises(PermissionDeniedError):
        treasury.approve(row, approver(days_ago=1))
    assert treasury.approve(row, approver(days_ago=8)).status == AllocationStatus.APPROVED


def test_someone_new_may_approve_when_nobody_involved_appointed_them(treasury: Treasury) -> None:
    fresh_face = appointed(treasury.keeper, Role.MISSION_COORDINATOR, event=treasury.event)
    assert treasury.approve(treasury.draft(), fresh_face).status == AllocationStatus.APPROVED


def test_the_payer_is_not_the_approvers_or_a_drafters_new_appointee(treasury: Treasury) -> None:
    row = treasury.approved()
    treasury.fund(row.amount_minor)
    for appointer in (treasury.approver, treasury.drafter):
        with pytest.raises(PermissionDeniedError):
            treasury.pay(row, appointed(appointer, LEADER))
    assert treasury.pay(row, appointed(treasury.third, LEADER)).status == AllocationStatus.DISBURSED


def test_everyone_deciding_a_withdrawal_has_held_the_role_for_a_week(treasury: Treasury) -> None:
    treasury.fund(100_000)
    newcomer = appointed(treasury.third, LEADER, days_ago=1)
    row = treasury.asked()
    with pytest.raises(PermissionDeniedError):
        withdrawals.approve_withdrawal(newcomer, row.pk, note="", expected=at(1), now=timezone.now())
    by_newcomer = treasury.asked(by=newcomer)
    with pytest.raises(PermissionDeniedError):
        withdrawals.approve_withdrawal(treasury.second, by_newcomer.pk, note="", expected=at(1), now=timezone.now())
    settled = appointed(treasury.third, LEADER, days_ago=8)
    done = withdrawals.approve_withdrawal(settled, row.pk, note="", expected=at(1), now=timezone.now())
    assert done.status == WithdrawalStatus.APPROVED
    with pytest.raises(PermissionDeniedError):
        treasury.execute(row, appointed(treasury.keeper, LEADER))
    assert treasury.execute(row).status == WithdrawalStatus.EXECUTED
    assert balance_matches(treasury.pool) == 40_000


def test_everyone_deciding_a_rate_or_a_wire_has_held_the_role_for_a_week(treasury: Treasury) -> None:
    dollars = new_pool(treasury.keeper, Currency.USD)
    newcomer, settled = (appointed(treasury.third, LEADER, days_ago=days) for days in (1, 8))
    now = timezone.now()
    quote = treasury.quote(Currency.USD, Currency.KES, 129 * FX_RATE_SCALE, approved=False)
    with pytest.raises(PermissionDeniedError):
        fx_quotes.approve_quote(newcomer, quote.pk, expected=at(quote.version), now=now)
    quote = fx_quotes.approve_quote(settled, quote.pk, expected=at(quote.version), now=now)
    treasury.fund(1_000, dollars)
    row = treasury.started(dollars, treasury.pool, quote, 1_000)
    with pytest.raises(PermissionDeniedError):
        fx_transfers.approve_fx_transfer(newcomer, row.pk, expected=at(row.version), now=now)
    treasury.agreed(row)
    with pytest.raises(PermissionDeniedError):
        treasury.settle(row, by=appointed(treasury.keeper, LEADER))
    assert balance_matches(dollars) == 1_000
    treasury.settle(row, by=newcomer)
    assert balance_matches(dollars) == 0


@pytest.mark.parametrize(("step", "who"), [("approve", "drafter"), ("pay", "drafter"), ("pay", "approver")])
def test_an_allocation_stops_when_someone_behind_it_loses_their_account(
    treasury: Treasury, step: str, who: str
) -> None:
    row = treasury.draft() if step == "approve" else treasury.approved()
    treasury.fund(row.amount_minor)
    change_account(getattr(treasury, who), is_active=False)
    forward: Callable[[MissionAllocation], object] = treasury.approve if step == "approve" else treasury.pay
    with pytest.raises(ConflictError):
        forward(row)
    assert balance_matches(treasury.pool) == row.amount_minor


@pytest.mark.parametrize("who", ["keeper", "second"])
def test_a_withdrawal_stops_when_someone_behind_it_loses_their_account(treasury: Treasury, who: str) -> None:
    treasury.fund(100_000)
    row = treasury.granted() if who == "second" else treasury.asked()
    change_account(getattr(treasury, who), is_active=False)
    approve = partial(withdrawals.approve_withdrawal, treasury.second, row.pk, note="", now=timezone.now())
    forward = partial(treasury.execute, row) if who == "second" else partial(approve, expected=at(1))
    with pytest.raises(ConflictError):
        forward()
    assert balance_matches(treasury.pool) == 100_000


def test_a_drafter_whose_role_has_ended_blocks_the_approval(treasury: Treasury) -> None:
    row = treasury.draft()
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=treasury.drafter).update(revoked_at=timezone.now())
    with pytest.raises(PermissionDeniedError):
        treasury.approve(row)


@pytest.mark.parametrize("change", [{"stage": "Graduate"}, {"status": "Inactive"}, {"archived": True}])
def test_the_student_is_checked_again_at_every_step(treasury: Treasury, change: dict[str, Any]) -> None:
    drafted, approved = new_student(), new_student()
    waiting, ready = treasury.draft(a_student(drafted)), treasury.approved(a_student(approved))
    treasury.fund(ready.amount_minor)
    if change.pop("archived", False):
        change = {"archived_at": timezone.now(), "archived_by": treasury.keeper, "archive_reason": REASON}
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk__in=[drafted.pk, approved.pk]).update(**change)
    with pytest.raises(RecipientNotEligibleError):
        treasury.approve(waiting)
    with pytest.raises(RecipientNotEligibleError):
        treasury.pay(ready)
    with pytest.raises(RecipientNotEligibleError):
        edit(treasury, waiting, treasury.drafter, 1)
    assert balance_matches(treasury.pool) == ready.amount_minor


def test_paying_more_than_the_pool_holds_changes_nothing(treasury: Treasury) -> None:
    row = treasury.approved()
    treasury.fund(row.amount_minor - 1)
    with pytest.raises(InsufficientFundsError):
        treasury.pay(row)
    assert fresh(row).status == AllocationStatus.APPROVED
    waiting = treasury.granted(row.amount_minor)
    with pytest.raises(InsufficientFundsError):
        treasury.execute(waiting)
    assert fresh(waiting).status == WithdrawalStatus.APPROVED
    assert balance_matches(treasury.pool) == row.amount_minor - 1


@pytest.mark.usefixtures("production_database")
def test_the_database_refuses_the_same_person_twice(treasury: Treasury) -> None:
    row, asked = treasury.draft(), treasury.asked()
    now = timezone.now()
    drafter, keeper = context_of(treasury.drafter), context_of(treasury.keeper)
    with pytest.raises(DatabaseError, match="finance_allocation_approver_never_drafted"), rls_transaction(drafter):
        MissionAllocation.objects.filter(pk=row.pk).update(
            status="APPROVED", approved_by=treasury.drafter, approved_at=now, version=2
        )
    with pytest.raises(DatabaseError, match="violates check constraint"), rls_transaction(keeper):
        FundPoolWithdrawal.objects.filter(pk=asked.pk).update(
            status="APPROVED", approved_by=treasury.keeper, approved_at=now, version=2
        )
