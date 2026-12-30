"""What every service for committee budgets shares: who may open one, whose seat counts and what to lock.

These follow the committees' way of working: a person's own access decides what they find, and the server then writes
with system rights while still naming them. Locks follow ``apps.finance.locks``: the pool, the motion, the change
being agreed to, then budgets and lines in order of id, and the encumbrance last.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime

from django.db.models import Model, Q, QuerySet

from apps.finance.domain.errors import MotionAlreadyUsedError
from apps.finance.locks import Step, before_locking
from apps.finance.models import (
    Budget,
    BudgetEncumbrance,
    BudgetLine,
    BudgetVarianceOverrideApproval,
    BudgetVirement,
    FundPool,
)
from apps.finance.services.context import check_totals_at_the_end
from apps.identity.domain.policy import RULES, Action, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.identity.services.custody import refuse_own_appointee, require_still_trusted
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError
from apps.workspaces.domain.offices import Office
from apps.workspaces.domain.quorum import MotionCategory, MotionStatus
from apps.workspaces.domain.sharing import ResourceType
from apps.workspaces.models import CommitteeMotion, CommitteeWorkspace
from apps.workspaces.services.access import holds_office
from apps.workspaces.services.locks import Caller, committee_scope, writing

BUDGET = "finance_budget"
OVERRIDE = "finance_variance_override"
VIREMENT = "finance_virement"
ENCUMBRANCE = "finance_encumbrance"
APPROVERS = (Office.CHAIR, Office.APPROVER)
_USED_IN = (Budget, BudgetVirement, BudgetVarianceOverrideApproval)


@contextmanager
def changing(user: AppUser, now: datetime, *, people: Iterable[uuid.UUID | None] = ()) -> Iterator[Caller]:
    """``people`` took the earlier steps, so their accounts are held too."""
    with writing(user, now, people=[person for person in people if person is not None]) as caller:
        check_totals_at_the_end()
        yield caller


# --- What the person may open ---------------------------------------------------------------------


def keeps_the_funds(caller: Caller) -> bool:
    """Whoever keeps the organization's money sees every budget that is not a safeguarding committee's."""
    return any(
        grant.is_live(caller.now)
        and grant.scope.kind == ScopeType.ORGANIZATION
        and grant.role in RULES[Action.FINANCE_POOL_VIEW].roles
        for grant in load_actor(caller.user).grants
    )


def of_own_committees(caller: Caller, committee: str) -> Q:
    """Records of the person's own committees, or of every ordinary one for the keepers of the funds."""
    own = Q(**{f"{committee}__in": caller.reach.committee_ids})
    if keeps_the_funds(caller):
        own |= Q(**{f"{committee}__is_safeguarding_compartment": False})
    return own


def open_budgets(caller: Caller) -> QuerySet[Budget]:
    """Budgets of the person's committees, those shared with them by name, and the keepers' view."""
    shared = caller.reach.records(ResourceType.FINANCE_BUDGET, caller.now)
    return Budget.objects.filter(of_own_committees(caller, "workspace") | shared)


def open_lines(caller: Caller) -> QuerySet[BudgetLine]:
    return BudgetLine.objects.filter(budget__in=open_budgets(caller))


def open_virements(caller: Caller) -> QuerySet[BudgetVirement]:
    return BudgetVirement.objects.filter(
        of_own_committees(caller, "source_workspace")
        | Q(target_workspace__in=caller.reach.committee_ids, approved_by__isnull=False)
    )


def found[M: Model](rows: QuerySet[M], record_id: uuid.UUID, what: str) -> M:
    row = rows.filter(pk=record_id).first()
    if row is None:
        raise NotFoundError(f"{what} not found.")
    return row


# --- Whose seat counts ----------------------------------------------------------------------------


def require_office(caller: Caller, action: Action, workspace: CommitteeWorkspace, *offices: Office) -> PolicyDecision:
    decision = caller.authorize(action, workspace)
    if not holds_office(caller.seat(workspace), *offices):
        named = " or ".join(office.value for office in offices)
        raise PermissionDeniedError(
            f"Only the committee's {named} can do this.", details={"policy_id": f"{decision.policy_id}:office"}
        )
    return decision


def as_treasurer(caller: Caller, workspace_id: uuid.UUID) -> tuple[CommitteeWorkspace, PolicyDecision]:
    workspace = caller.own_workspace(workspace_id)
    return workspace, require_office(caller, Action.FINANCE_BUDGET_KEEP, workspace, Office.TREASURER)


def still_trusted(caller: Caller, *earlier: uuid.UUID | None) -> list[AppUser]:
    """Whoever took the earlier steps, once each. All of them can still sign in."""
    people = []
    for person_id in dict.fromkeys(earlier):
        if person_id is None:
            continue
        person = caller.held.get(person_id)
        if person is None:
            raise ConflictError("This record changed while you were working. Load it again and retry.")
        require_still_trusted(person)
        people.append(person)
    return people


def require_second_person(caller: Caller, workspace: CommitteeWorkspace, *earlier: uuid.UUID | None) -> None:
    """Whoever took the earlier steps can still sign in, and neither appointed the other a moment ago."""
    for person in still_trusted(caller, *earlier):
        refuse_own_appointee(
            caller.user,
            person,
            Action.FINANCE_BUDGET_APPROVE,
            now=caller.now,
            second_action=Action.FINANCE_BUDGET_KEEP,
            scope=committee_scope(workspace),
        )


# --- Locks. Call these with system rights, once the person was shown to reach the record ----------


def lock_pool(pool_id: uuid.UUID) -> FundPool:
    before_locking(Step.POOL, [pool_id])
    return found(FundPool.objects.select_for_update(no_key=True), pool_id, "Fund pool")


def lock_budgets(*ids: uuid.UUID) -> dict[uuid.UUID, Budget]:
    before_locking(Step.BUDGET, ids)
    return {row.pk: row for row in Budget.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by("pk")}


def lock_lines(*ids: uuid.UUID) -> dict[uuid.UUID, BudgetLine]:
    before_locking(Step.GOVERNANCE_LINE, ids)
    return {row.pk: row for row in BudgetLine.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by("pk")}


def lock_line(budget_id: uuid.UUID, line_id: uuid.UUID) -> tuple[Budget, BudgetLine]:
    budget = lock_budgets(budget_id)[budget_id]
    return budget, lock_lines(line_id)[line_id]


def lock_encumbrance(encumbrance_id: uuid.UUID) -> BudgetEncumbrance:
    before_locking(Step.ENCUMBRANCE, [encumbrance_id])
    return found(BudgetEncumbrance.objects.select_for_update(no_key=True), encumbrance_id, "Reservation")


def lock_change[M: Model](model: type[M], record_id: uuid.UUID, what: str) -> M:
    """An override or a virement."""
    before_locking(Step.BUDGET_CHANGE, [record_id])
    return found(model._default_manager.select_for_update(no_key=True), record_id, what)


def use_motion(workspace: CommitteeWorkspace, motion_id: uuid.UUID) -> CommitteeMotion:
    """A finance motion this committee adopted and has not used yet, held so that nobody else can use it meanwhile."""
    before_locking(Step.COMMITTEE_GOVERNANCE_RECORD, [motion_id])
    rows = CommitteeMotion.objects.select_for_update(no_key=True, of=("self",)).filter(workspace=workspace)
    motion = found(rows, motion_id, "Motion")
    if motion.category != MotionCategory.FINANCE:
        raise ConflictError("Choose a motion about money.")
    if motion.status != MotionStatus.ADOPTED:
        raise ConflictError("Only a motion the committee adopted can authorize this.")
    if any(model._default_manager.filter(ratified_motion=motion).exists() for model in _USED_IN):
        raise MotionAlreadyUsedError()
    return motion


def unused_motions(workspace_id: uuid.UUID) -> QuerySet[CommitteeMotion]:
    rows = CommitteeMotion.objects.filter(
        workspace_id=workspace_id, category=MotionCategory.FINANCE.value, status=MotionStatus.ADOPTED.value
    )
    for model in _USED_IN:
        used = model._default_manager.filter(ratified_motion__isnull=False)
        rows = rows.exclude(pk__in=used.values("ratified_motion_id"))
    return rows.order_by("-finalized_at", "-pk")
