from __future__ import annotations

import uuid
from collections.abc import Mapping

from django.http import JsonResponse

from apps.finance.api import budget_schemas as s
from apps.finance.api.presenters import person, restriction, someone
from apps.finance.domain.budget_governance import (
    BudgetHierarchyLevel,
    BudgetStatus,
    EncumbranceEventKind,
    EncumbranceSourceType,
    OverrideStatus,
    VirementStatus,
    VirementTier,
)
from apps.finance.domain.enums import BudgetCategory
from apps.finance.models import BudgetLine, BudgetVarianceOverrideApproval, EncumbranceEvent, FundPool
from apps.finance.selectors.committee_budgets import (
    BudgetSummary,
    BudgetView,
    CeilingView,
    DecisionView,
    EncumbranceView,
    VirementView,
)
from apps.identity.api.endpoints import versioned_response
from apps.platform.domain.money import Currency
from apps.workspaces.models import CommitteeMotion


def budget_summary(view: BudgetSummary) -> s.CommitteeBudgetSummary:
    row = view.budget
    return s.CommitteeBudgetSummary(
        id=row.pk,
        version=row.version,
        workspace_id=row.workspace_id,
        committee_name=view.committee_name,
        is_shared=view.is_shared,
        hierarchy_level=BudgetHierarchyLevel(row.hierarchy_level),
        subject_id=row.subject_id,
        subject_name=view.subject_name,
        title=row.title,
        currency=Currency(row.currency),
        starts_on=row.starts_on,
        ends_on=row.ends_on,
        status=BudgetStatus(row.status),
        totals=s.BudgetTotals(**view.totals),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def governance_line(row: BudgetLine) -> s.GovernanceLineResponse:
    return s.GovernanceLineResponse(
        id=row.pk,
        version=row.version,
        position=row.position,
        category=BudgetCategory(row.category),
        description=row.description,
        currency=Currency(row.currency),
        is_admin_overhead=row.is_admin_overhead,
        original_approved_minor=row.original_approved_minor,
        approved_minor=row.approved_minor,
        variance_override_minor=row.variance_override_minor,
        encumbered_minor=row.encumbered_minor,
        disbursed_minor=row.disbursed_minor,
        cumulative_virement_out_minor=row.cumulative_virement_out_minor,
    )


def budget(view: BudgetView) -> s.CommitteeBudgetResponse:
    row, people, is_shared = view.summary.budget, view.people, view.summary.is_shared
    return s.CommitteeBudgetResponse(
        **dict(budget_summary(view.summary)),
        minor_virement_max_minor=row.minor_virement_max_minor,
        parent_id=None if is_shared else row.parent_id,
        parent_title=view.parent_title,
        prepared_by=None if is_shared else person(people, row.prepared_by_id),
        submitted_by=None if is_shared else someone(people, row.submitted_by_id),
        submitted_at=None if is_shared else row.submitted_at,
        ratified_by=None if is_shared else someone(people, row.ratified_by_id),
        ratified_at=None if is_shared else row.ratified_at,
        ratified_motion_id=None if is_shared else row.ratified_motion_id,
        ratified_motion_title=view.motion_title,
        own_office=view.own_office,
        lines=[governance_line(line) for line in view.lines],
    )


def choices(names: Mapping[uuid.UUID, str]) -> s.NamedChoices:
    return s.NamedChoices(items=[s.NamedChoice(id=key, name=name) for key, name in names.items()])


def usable_pool(row: FundPool) -> s.UsablePool:
    return s.UsablePool(
        id=row.pk, code=row.code, name=row.name, currency=Currency(row.currency), restriction=restriction(row)
    )


def unused_motion(row: CommitteeMotion) -> s.UnusedMotion:
    return s.UnusedMotion(id=row.pk, title=row.title, adopted_at=row.finalized_at)


def ceiling(view: CeilingView) -> s.EventCeiling:
    row = view.line
    return s.EventCeiling(
        id=row.pk,
        committee_name=view.committee_name,
        budget_title=row.budget.title,
        category=BudgetCategory(row.category),
        description=row.description,
        currency=Currency(row.currency),
        headroom_minor=row.figures.headroom_minor,
    )


def encumbrance(view: EncumbranceView) -> s.EncumbranceResponse:
    row = view.row
    return s.EncumbranceResponse(
        id=row.pk,
        version=row.version,
        budget_line_id=row.budget_line_id,
        fund_pool_id=row.fund_pool_id,
        fund_pool_code=view.pool.code,
        fund_pool_name=view.pool.name,
        currency=Currency(row.currency),
        source_type=EncumbranceSourceType(row.source_type),
        source_id=row.source_id,
        description=row.description,
        original_minor=row.original_minor,
        remaining_minor=row.remaining_minor,
        disbursed_minor=row.disbursed_minor,
        released_minor=row.released_minor,
        created_by=person(view.people, row.created_by_id),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def encumbrance_event(view: DecisionView[EncumbranceEvent]) -> s.EncumbranceEventResponse:
    row = view.row
    return s.EncumbranceEventResponse(
        id=row.pk,
        kind=EncumbranceEventKind(row.kind),
        amount_minor=row.amount_minor,
        reason=row.reason,
        recorded_by=person(view.people, row.recorded_by_id),
        recorded_at=row.recorded_at,
    )


def override(view: DecisionView[BudgetVarianceOverrideApproval]) -> s.OverrideResponse:
    row, people = view.row, view.people
    return s.OverrideResponse(
        id=row.pk,
        version=row.version,
        budget_line_id=row.budget_line_id,
        amount_minor=row.amount_minor,
        reason=row.reason,
        status=OverrideStatus(row.status),
        requested_by=person(people, row.requested_by_id),
        requested_at=row.created_at,
        approved_by=someone(people, row.approved_by_id),
        approved_at=row.approved_at,
        ratified_motion_id=row.ratified_motion_id,
    )


def _side(view: VirementView, line: BudgetLine, workspace_id: uuid.UUID) -> s.VirementSide:
    return s.VirementSide(
        line_id=line.pk,
        category=BudgetCategory(line.category),
        description=line.description,
        budget_id=line.budget_id,
        budget_title=line.budget.title,
        workspace_id=workspace_id,
        committee_name=view.committees.get(workspace_id, ""),
    )


def virement(view: VirementView) -> s.VirementResponse:
    row, people = view.row, view.people
    return s.VirementResponse(
        id=row.pk,
        version=row.version,
        source=_side(view, view.source, row.source_workspace_id),
        target=_side(view, view.target, row.target_workspace_id),
        currency=Currency(view.source.currency),
        amount_minor=row.amount_minor,
        reason=row.reason,
        tier=VirementTier(row.tier),
        status=VirementStatus(row.status),
        proposed_by=person(people, row.proposed_by_id),
        proposed_at=row.created_at,
        approved_by=someone(people, row.approved_by_id),
        approved_at=row.approved_at,
        ratified_motion_id=row.ratified_motion_id,
        accepted_by=someone(people, row.accepted_by_id),
        accepted_at=row.accepted_at,
        executed_at=row.executed_at,
    )


def budget_response(view: BudgetView, status: int = 200) -> JsonResponse:
    return versioned_response(budget(view), view.summary.budget.version, status)


def encumbrance_response(view: EncumbranceView, status: int = 200) -> JsonResponse:
    return versioned_response(encumbrance(view), view.row.version, status)


def override_response(view: DecisionView[BudgetVarianceOverrideApproval], status: int = 200) -> JsonResponse:
    return versioned_response(override(view), view.row.version, status)


def virement_response(view: VirementView, status: int = 200) -> JsonResponse:
    return versioned_response(virement(view), view.row.version, status)
