"""Committees with a treasurer, and budgets taken through their steps the way the people on them would."""

from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone

from apps.finance.domain.budget_governance import (
    BudgetHierarchyLevel,
    EncumbranceSourceType,
    PoolRestrictionSpec,
)
from apps.finance.domain.enums import BudgetCategory
from apps.finance.models import (
    Budget,
    BudgetEncumbrance,
    BudgetLine,
    BudgetVarianceOverrideApproval,
    BudgetVirement,
    FundPool,
)
from apps.finance.services import ceilings, committee_budgets, encumbrances, pools
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.money import Currency
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.workspaces.domain.offices import Office
from apps.workspaces.domain.quorum import MotionCategory
from apps.workspaces.domain.sharing import LinkKind, ResourceType
from apps.workspaces.models import CommitteeMotion, CommitteeWorkspace, CrossCommitteeCollaborationLink
from apps.workspaces.services import collaborations, committees
from tests.finance.support import REASON, across, at, fresh, open_books
from tests.workspaces.support import administrator, close, committee, compartment_member, member, motion, vote

_serial = itertools.count(1)
PLAN = committee_budgets.PlannedLine(BudgetCategory.TRAVEL, "Buses", 1_000_000)
OTHER_PLAN = committee_budgets.PlannedLine(BudgetCategory.MEALS, "Lunches", 1_000_000)
ADMIN_PLAN = committee_budgets.PlannedLine(BudgetCategory.OTHER, "Office costs", 1_000_000, is_admin_overhead=True)


@dataclass(slots=True)
class Board:
    """A committee whose money four people handle."""

    place: CommitteeWorkspace
    chair: AppUser
    treasurer: AppUser
    approver: AppUser
    member: AppUser

    def adopted(self, category: MotionCategory = MotionCategory.FINANCE) -> CommitteeMotion:
        item = motion(self.treasurer, self.place, category)
        for person in (self.chair, self.member):
            vote(person, item)
        return close(self.chair, item).motion

    def draft(
        self,
        *plans: committee_budgets.PlannedLine,
        level: BudgetHierarchyLevel = BudgetHierarchyLevel.COMMITTEE,
        currency: Currency = Currency.KES,
        small: int = 100_000,
        **terms: Any,
    ) -> Budget:
        today = timezone.localdate()
        values = {
            "title": f"Budget {next(_serial)}",
            "starts_on": today - timedelta(days=10),
            "ends_on": today + timedelta(days=100),
            "minor_virement_max_minor": small,
            **terms,
        }
        budget = committee_budgets.create_budget(
            self.treasurer,
            self.place.pk,
            committee_budgets.BudgetTerms(**values),
            level=level,
            currency=currency,
            now=timezone.now(),
        )
        return committee_budgets.replace_lines(
            self.treasurer, budget.pk, plans or (PLAN, OTHER_PLAN), expected=at(1), now=timezone.now()
        )

    def sent(self, *plans: committee_budgets.PlannedLine, **extra: Any) -> Budget:
        budget = self.draft(*plans, **extra)
        return committee_budgets.submit_budget(
            self.treasurer, budget.pk, expected=at(budget.version), now=timezone.now()
        )

    def ratify(self, budget: Budget, item: CommitteeMotion | None = None, by: AppUser | None = None) -> Budget:
        return committee_budgets.ratify_budget(
            by or self.chair,
            budget.pk,
            (item or self.adopted()).pk,
            expected=at(fresh(budget).version),
            now=timezone.now(),
        )

    def active(self, *plans: committee_budgets.PlannedLine, **extra: Any) -> Budget:
        return self.ratify(self.sent(*plans, **extra))

    def encumber(self, line: BudgetLine, pool: FundPool, amount: int = 100_000, **extra: Any) -> BudgetEncumbrance:
        values: dict[str, Any] = {
            "source_type": EncumbranceSourceType.PURCHASE_COMMITMENT,
            "source_id": uuid.uuid4(),
            "description": "Bus hire order",
            **extra,
        }
        return encumbrances.encumber(
            self.treasurer,
            line.pk,
            encumbrances.Commitment(fund_pool_id=pool.pk, amount_minor=amount, **values),
            now=timezone.now(),
        )

    def release(self, row: BudgetEncumbrance, amount: int) -> BudgetEncumbrance:
        return encumbrances.release(
            self.treasurer,
            row.pk,
            amount_minor=amount,
            reason=REASON,
            expected=at(fresh(row).version),
            now=timezone.now(),
        )

    def end(self, by: AppUser | None = None, now: datetime | None = None) -> None:
        committees.archive_workspace(
            by or administrator(),
            self.place.pk,
            REASON,
            expected=at(fresh(self.place).version),
            now=now or timezone.now(),
        )

    def propose(self, source: BudgetLine, target: BudgetLine, amount: int) -> BudgetVirement:
        return ceilings.propose_virement(
            self.treasurer,
            source_line_id=source.pk,
            target_line_id=target.pk,
            amount_minor=amount,
            reason=REASON,
            now=timezone.now(),
        )

    def agree(
        self, row: BudgetVirement, item: CommitteeMotion | None = None, by: AppUser | None = None
    ) -> BudgetVirement:
        return ceilings.approve_virement(
            by or self.chair,
            row.pk,
            item.pk if item else None,
            expected=at(fresh(row).version),
            now=timezone.now(),
        )

    def ask_over(self, line: BudgetLine, amount: int) -> BudgetVarianceOverrideApproval:
        return ceilings.request_override(
            self.treasurer, line.pk, amount_minor=amount, reason=REASON, now=timezone.now()
        )

    def allow_over(
        self, row: BudgetVarianceOverrideApproval, item: CommitteeMotion | None = None, by: AppUser | None = None
    ) -> BudgetVarianceOverrideApproval:
        return ceilings.approve_override(
            by or self.chair,
            row.pk,
            item.pk if item else None,
            expected=at(fresh(row).version),
            now=timezone.now(),
        )

    def share(
        self, budget: Budget | None, other: Board, kind: LinkKind = LinkKind.RESOURCE
    ) -> CrossCommitteeCollaborationLink:
        now = timezone.now()
        proposal = collaborations.LinkProposal(
            source_committee_id=self.place.pk,
            target_code=other.place.code,
            link_type=kind,
            purpose="They pay for the same visit",
            days=30,
            resource_type=ResourceType.FINANCE_BUDGET if budget else None,
            resource_id=budget.pk if budget else None,
        )
        link = collaborations.propose_link(self.member, proposal, now=now).link
        collaborations.approve_source(self.chair, link.pk, expected=at(1), now=now)
        return collaborations.accept_target(other.chair, link.pk, expected=at(2), now=now).link


def new_board(**extra: Any) -> Board:
    place, by = committee(**extra), administrator()
    return Board(
        place, *(member(place, o, by) for o in (Office.CHAIR, Office.TREASURER, Office.APPROVER, Office.MEMBER))
    )


def safeguarding_board(pair: tuple[AppUser, AppUser]) -> Board:
    place = committee(is_safeguarding_compartment=True)
    return Board(
        place,
        *(
            compartment_member(place, pair, office)
            for office in (Office.CHAIR, Office.TREASURER, Office.APPROVER, Office.MEMBER)
        ),
    )


def lines_of(budget: Budget) -> list[BudgetLine]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(BudgetLine.objects.filter(budget=budget).order_by("position"))


def funded(amount: int = 10_000_000, currency: Currency = Currency.KES, **conditions: Any) -> FundPool:
    keeper = across(Role.LEADERSHIP_COORDINATOR)
    open_books(keeper)
    pool = pools.create_pool(
        keeper,
        code=f"committee-pool-{next(_serial)}",
        name="Committee money",
        currency=currency,
        restriction=PoolRestrictionSpec(**conditions),
        now=timezone.now(),
    )
    return pools.deposit(keeper, pool.pk, amount_minor=amount, reference="Bank slip", now=timezone.now())


def figures(line: BudgetLine) -> tuple[int, int, int]:
    """Approved, promised and paid."""
    row = fresh(line)
    return row.approved_minor, row.encumbered_minor, row.disbursed_minor
