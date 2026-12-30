"""Committee budgets as people read them: with names in place of ids, and only what their seat opens."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from django.db.models import Sum

from apps.finance.adapters import Gateways
from apps.finance.domain.budget_governance import NAMES_A_SUBJECT, BudgetHierarchyLevel, BudgetStatus
from apps.finance.models import (
    Budget,
    BudgetEncumbrance,
    BudgetLine,
    BudgetVarianceOverrideApproval,
    BudgetVirement,
    EncumbranceEvent,
    FundPool,
)
from apps.finance.selectors.pages import PageOf
from apps.finance.services import context
from apps.finance.services.budget_context import (
    BUDGET,
    ENCUMBRANCE,
    OVERRIDE,
    VIREMENT,
    as_treasurer,
    found,
    keeps_the_funds,
    of_own_committees,
    open_budgets,
    open_lines,
    open_virements,
    unused_motions,
)
from apps.finance.services.encumbrances import find_encumbrance
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.paging import Keyset, cursor_page
from apps.workspaces.domain.offices import Office
from apps.workspaces.models import CommitteeMotion, CommitteeWorkspace
from apps.workspaces.services.access import own_seat
from apps.workspaces.services.locks import Caller, names_of, reading
from apps.workspaces.services.shared_records import SharedKind

BUDGETS = Keyset("finance.committee-budgets", ("-created_at", "-id"))
ENCUMBRANCES = Keyset("finance.encumbrances", ("-created_at", "-id"))
STEPS = Keyset("finance.encumbrance-events", ("recorded_at", "id"))
OVERRIDES = Keyset("finance.overrides", ("-created_at", "-id"))
VIREMENTS = Keyset("finance.virements", ("-created_at", "-id"))
MAX_CHOICES = 100
TOTALS = (
    "approved_minor",
    "variance_override_minor",
    "encumbered_minor",
    "disbursed_minor",
)


@dataclass(frozen=True, slots=True)
class BudgetSummary:
    budget: Budget
    committee_name: str
    subject_name: str
    totals: Mapping[str, int]
    # Another committee showed it to the reader.
    is_shared: bool


@dataclass(frozen=True, slots=True)
class BudgetView:
    summary: BudgetSummary
    lines: Sequence[BudgetLine]
    people: Mapping[uuid.UUID, str]
    parent_title: str | None
    motion_title: str | None
    own_office: Office | None


@dataclass(frozen=True, slots=True)
class EncumbranceView:
    row: BudgetEncumbrance
    pool: FundPool
    people: Mapping[uuid.UUID, str]


@dataclass(frozen=True, slots=True)
class DecisionView[M: (BudgetVarianceOverrideApproval, EncumbranceEvent)]:
    row: M
    people: Mapping[uuid.UUID, str]


@dataclass(frozen=True, slots=True)
class VirementView:
    row: BudgetVirement
    source: BudgetLine
    target: BudgetLine
    committees: Mapping[uuid.UUID, str]
    people: Mapping[uuid.UUID, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CeilingView:
    """A line of a committee's budget for one event, as the event's own staff may see it."""

    line: BudgetLine
    committee_name: str


# --- Budgets --------------------------------------------------------------------------------------


def _committee_names(caller: Caller, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    with caller.elevated():
        return dict(CommitteeWorkspace.objects.filter(pk__in=set(ids)).values_list("pk", "name"))


def _subject_names(rows: Sequence[Budget]) -> dict[uuid.UUID, str]:
    names: dict[uuid.UUID, str] = {}
    for level in NAMES_A_SUBJECT:
        wanted = [row.subject_id for row in rows if row.hierarchy_level == level and row.subject_id is not None]
        if wanted:
            names |= Gateways.budget_subjects[level].names(wanted)
    return names


def _summaries(caller: Caller, rows: Sequence[Budget]) -> list[BudgetSummary]:
    committees = _committee_names(caller, (row.workspace_id for row in rows))
    subjects = _subject_names(rows)
    # Read as the person, so the lines answer to the same rule as the budgets.
    sums = {
        entry.pop("budget_id"): entry
        for entry in BudgetLine.objects.filter(budget__in=rows)
        .values("budget_id")
        .annotate(**{f"total_{name}": Sum(name) for name in TOTALS})
    }
    keeps = keeps_the_funds(caller)
    return [
        BudgetSummary(
            row,
            committees.get(row.workspace_id, ""),
            subjects.get(row.subject_id, "") if row.subject_id else "",
            {name: int(sums.get(row.pk, {}).get(f"total_{name}") or 0) for name in TOTALS},
            is_shared=not keeps and row.workspace_id not in caller.reach.committee_ids,
        )
        for row in rows
    ]


def list_budgets(
    user: AppUser,
    *,
    workspace_id: uuid.UUID | None,
    status: BudgetStatus | None,
    cursor: str | None,
    limit: int,
    now: datetime,
) -> PageOf[BudgetSummary]:
    with reading(user, now) as caller:
        rows = open_budgets(caller)
        if workspace_id is not None:
            rows = rows.filter(workspace=workspace_id)
        if status is not None:
            rows = rows.filter(status=status.value)
        page = cursor_page(rows, BUDGETS, cursor=cursor, limit=limit)
        caller.disclose(BUDGET, context.ids_of(page.items))
        return PageOf(_summaries(caller, page.items), page.next_cursor)


def _describe_budget(caller: Caller, budget: Budget) -> BudgetView:
    [summary] = _summaries(caller, [budget])
    # Who decided what stays with the committee; someone it is only shown to sees the figures.
    named = () if summary.is_shared else (budget.prepared_by_id, budget.submitted_by_id, budget.ratified_by_id)
    parent = open_budgets(caller).filter(pk=budget.parent_id).first() if budget.parent_id else None
    motion_title = None
    if budget.ratified_motion_id and not summary.is_shared:
        with caller.elevated():
            motion_title = CommitteeMotion.objects.values_list("title", flat=True).get(pk=budget.ratified_motion_id)
    seat = (
        own_seat(caller.user, budget.workspace_id, caller.reach, caller.now)
        if budget.workspace_id in caller.reach.committee_ids
        else None
    )
    return BudgetView(
        summary,
        list(BudgetLine.objects.filter(budget=budget).order_by("position")),
        names_of(caller, named),
        parent.title if parent else None,
        motion_title,
        Office(seat.office) if seat else None,
    )


def get_budget(user: AppUser, budget_id: uuid.UUID, *, now: datetime) -> BudgetView:
    with reading(user, now) as caller:
        budget = found(open_budgets(caller), budget_id, "Budget")
        caller.disclose(BUDGET, [budget.pk])
        return _describe_budget(caller, budget)


def describe_budget(user: AppUser, budget_id: uuid.UUID, *, now: datetime) -> BudgetView:
    """What a write has just changed and disclosed, for its answer."""
    with reading(user, now) as caller:
        return _describe_budget(caller, found(open_budgets(caller), budget_id, "Budget"))


class SharedBudgets(SharedKind):
    """Budgets, as the committees' sharing sees them."""

    def owns(self, workspace_id: uuid.UUID, record_id: uuid.UUID) -> bool:
        return Budget.objects.filter(pk=record_id, workspace_id=workspace_id).exists()

    def title(self, caller: Caller, record_id: uuid.UUID) -> str | None:
        return open_budgets(caller).filter(pk=record_id).values_list("title", flat=True).first()


# --- What a treasurer or an approver chooses from -------------------------------------------------


def list_subjects(
    user: AppUser, workspace_id: uuid.UUID, level: BudgetHierarchyLevel, search: str, *, now: datetime
) -> Mapping[uuid.UUID, str]:
    with reading(user, now) as caller:
        as_treasurer(caller, workspace_id)
        return Gateways.budget_subjects[level].search(search, MAX_CHOICES) if level in NAMES_A_SUBJECT else {}


def list_usable_pools(user: AppUser, budget_id: uuid.UUID, *, now: datetime) -> list[FundPool]:
    """Pools whose conditions let this budget's committee use them now, for choosing one. Never what they hold."""
    with reading(user, now) as caller:
        budget = found(open_budgets(caller), budget_id, "Budget")
        as_treasurer(caller, budget.workspace_id)
        with caller.elevated():
            rows = list(FundPool.objects.filter(archived_at__isnull=True, currency=budget.currency).order_by("code"))
        return [pool for pool in rows if _is_open_to(pool, budget.workspace_id)][:MAX_CHOICES]


def _is_open_to(pool: FundPool, workspace_id: uuid.UUID) -> bool:
    allowed = pool.restriction.allowed_committee_ids
    return not allowed or workspace_id in allowed


def list_unused_motions(user: AppUser, workspace_id: uuid.UUID, *, now: datetime) -> list[CommitteeMotion]:
    with reading(user, now) as caller:
        workspace = caller.own_workspace(workspace_id)
        with caller.elevated():
            rows = list(unused_motions(workspace.pk)[:MAX_CHOICES])
        caller.disclose("committee_motion", [row.pk for row in rows])
        return rows


def list_event_ceilings(user: AppUser, event_id: uuid.UUID, *, now: datetime) -> list[CeilingView]:
    """Lines of active committee budgets for this event, which its own budget lines can count against."""
    with context.reading(user, now) as caller:
        caller.authorize(Action.FINANCE_VIEW, event_id=event_id)
        if event_id not in Gateways.events.get_many([event_id]):
            raise NotFoundError("Event not found.")
        with caller.elevated():
            rows = BudgetLine.objects.filter(
                budget__status=BudgetStatus.ACTIVE.value,
                budget__hierarchy_level=BudgetHierarchyLevel.EVENT.value,
                budget__subject_id=event_id,
                budget__workspace__is_safeguarding_compartment=False,
            )
            lines = list(rows.select_related("budget__workspace").order_by("budget_id", "position")[:MAX_CHOICES])
        caller.disclose(BUDGET, {line.budget_id for line in lines})
        return [CeilingView(line, line.budget.workspace.name) for line in lines]


# --- Encumbrances and overrides -------------------------------------------------------------------


def _encumbrance_views(caller: Caller, rows: Sequence[BudgetEncumbrance]) -> list[EncumbranceView]:
    with caller.elevated():
        pools = FundPool.objects.in_bulk({row.fund_pool_id for row in rows})
    people = names_of(caller, (row.created_by_id for row in rows))
    return [EncumbranceView(row, pools[row.fund_pool_id], people) for row in rows]


def list_encumbrances(
    user: AppUser, line_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> PageOf[EncumbranceView]:
    with reading(user, now) as caller:
        line = found(open_lines(caller), line_id, "Budget line")
        rows = BudgetEncumbrance.objects.filter(
            of_own_committees(caller, "budget_line__budget__workspace"), budget_line=line
        )
        page = cursor_page(rows, ENCUMBRANCES, cursor=cursor, limit=limit)
        caller.disclose(ENCUMBRANCE, context.ids_of(page.items))
        return PageOf(_encumbrance_views(caller, page.items), page.next_cursor)


def describe_encumbrance(user: AppUser, encumbrance_id: uuid.UUID, *, now: datetime) -> EncumbranceView:
    with reading(user, now) as caller:
        return _encumbrance_views(caller, [find_encumbrance(caller, encumbrance_id)])[0]


def list_encumbrance_events(
    user: AppUser, encumbrance_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> PageOf[DecisionView[EncumbranceEvent]]:
    with reading(user, now) as caller:
        encumbrance = find_encumbrance(caller, encumbrance_id)
        rows = EncumbranceEvent.objects.filter(encumbrance=encumbrance)
        page = cursor_page(rows, STEPS, cursor=cursor, limit=limit)
        caller.disclose(ENCUMBRANCE, [encumbrance.pk])
        people = names_of(caller, (row.recorded_by_id for row in page.items))
        return PageOf([DecisionView(row, people) for row in page.items], page.next_cursor)


def _override_views(
    caller: Caller, rows: Sequence[BudgetVarianceOverrideApproval]
) -> list[DecisionView[BudgetVarianceOverrideApproval]]:
    people = names_of(caller, (person for row in rows for person in (row.requested_by_id, row.approved_by_id)))
    return [DecisionView(row, people) for row in rows]


def list_overrides(
    user: AppUser, line_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> PageOf[DecisionView[BudgetVarianceOverrideApproval]]:
    with reading(user, now) as caller:
        line = found(open_lines(caller), line_id, "Budget line")
        rows = BudgetVarianceOverrideApproval.objects.filter(
            of_own_committees(caller, "budget_line__budget__workspace"), budget_line=line
        )
        page = cursor_page(rows, OVERRIDES, cursor=cursor, limit=limit)
        caller.disclose(OVERRIDE, context.ids_of(page.items))
        return PageOf(_override_views(caller, page.items), page.next_cursor)


def describe_override(
    user: AppUser, override_id: uuid.UUID, *, now: datetime
) -> DecisionView[BudgetVarianceOverrideApproval]:
    with reading(user, now) as caller:
        rows = BudgetVarianceOverrideApproval.objects.filter(
            of_own_committees(caller, "budget_line__budget__workspace")
        )
        return _override_views(caller, [found(rows, override_id, "Override")])[0]


# --- Virements ------------------------------------------------------------------------------------


def _virement_views(caller: Caller, rows: Sequence[BudgetVirement]) -> list[VirementView]:
    """Both committees see what the two lines are called, which is what they agree about."""
    with caller.elevated():
        lines = BudgetLine.objects.select_related("budget").in_bulk(
            {line for row in rows for line in (row.source_line_id, row.target_line_id)}
        )
    committees = _committee_names(
        caller, (side for row in rows for side in (row.source_workspace_id, row.target_workspace_id))
    )
    people = names_of(
        caller, (person for row in rows for person in (row.proposed_by_id, row.approved_by_id, row.accepted_by_id))
    )
    return [VirementView(row, lines[row.source_line_id], lines[row.target_line_id], committees, people) for row in rows]


def list_virements(
    user: AppUser, *, budget_id: uuid.UUID | None, cursor: str | None, limit: int, now: datetime
) -> PageOf[VirementView]:
    with reading(user, now) as caller:
        rows = open_virements(caller)
        if budget_id is not None:
            with caller.elevated():
                lines = list(BudgetLine.objects.filter(budget=budget_id).values_list("pk", flat=True))
            rows = rows.filter(source_line__in=lines) | rows.filter(target_line__in=lines)
        page = cursor_page(rows, VIREMENTS, cursor=cursor, limit=limit)
        caller.disclose(VIREMENT, context.ids_of(page.items))
        return PageOf(_virement_views(caller, page.items), page.next_cursor)


def describe_virement(user: AppUser, virement_id: uuid.UUID, *, now: datetime) -> VirementView:
    with reading(user, now) as caller:
        return _virement_views(caller, [found(open_virements(caller), virement_id, "Virement")])[0]
