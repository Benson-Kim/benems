"""How every finance service works: who is acting, which locks to take and how to finish.

A write runs as the person making it, so row-level security applies to everything they find and change. Only the
records of other modules, and other people's accounts, are read and locked with system rights.

Locks are taken in the order of ``apps.platform.services.lock_order``: the people a write names, accounts, the event,
then the records in the order of ``apps.finance.locks``. The key that seals text about a student is read once the
student is held. A row is read once without a lock to learn what it points at; ``require_unmoved`` then refuses if
that changed before the locks were held. The audit event is written last.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.db import IntegrityError, connection, transaction
from django.db.models import Model, QuerySet

from apps.finance.adapters import Gateways
from apps.finance.locks import Step, before_locking
from apps.finance.models import (
    ChartOfAccount,
    EventBudgetLine,
    FinancialRecord,
    FiscalPeriod,
    FundPool,
    FundPoolRefund,
    FundPoolWithdrawal,
    FXConversionTransfer,
    FXRateQuote,
    ManualJournalVoucher,
    MissionAllocation,
)
from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision, ScopeRef
from apps.identity.domain.roles import ScopeType, SensitivityTier
from apps.identity.models import AppUser
from apps.identity.services.authorization import acting_role, authorize, load_actor, require_current
from apps.identity.services.compartments import bound_compartment
from apps.identity.services.locking import hold_accounts
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.records import breaks
from apps.platform.services.audit import record_audit_event
from apps.platform.services.rls import ActorContext, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.retention.services.locks import lock_holds, lock_subject

POOL = "fund_pool"
WITHDRAWAL = "fund_pool_withdrawal"
REFUND = "fund_pool_refund"
LINE = "event_budget_line"
RECORD = "financial_record"
ALLOCATION = "mission_allocation"
MOVEMENT = "fund_movement"
LEDGER_ACCOUNT = "ledger_account"
FISCAL_YEAR = "fiscal_year"
FISCAL_PERIOD = "fiscal_period"
VOUCHER = "journal_voucher"
JOURNAL_ENTRY = "journal_entry"
FX_QUOTE = "exchange_rate"
FX_TRANSFER = "exchange_transfer"
FX_LOT = "cost_basis_lot"

_STEPS: dict[type[Model], Step] = {
    FundPool: Step.POOL,
    FundPoolWithdrawal: Step.WITHDRAWAL,
    FundPoolRefund: Step.REFUND,
    EventBudgetLine: Step.LINE,
    FinancialRecord: Step.RECORD,
    MissionAllocation: Step.ALLOCATION,
    ManualJournalVoucher: Step.VOUCHER,
    FXConversionTransfer: Step.FX_TRANSFER,
    FiscalPeriod: Step.FISCAL_PERIOD,
    ChartOfAccount: Step.LEDGER_ACCOUNT,
    FXRateQuote: Step.FX_QUOTE,
}

People = Callable[[], Iterable[uuid.UUID]]
# Kind and id of each person whose records a write reaches, as legal holds name them.
Subjects = Callable[[], Iterable[tuple[str, uuid.UUID]]]


def event_scope(event_id: uuid.UUID) -> ScopeRef:
    return ScopeRef(ScopeType.EVENT, event_id)


@dataclass(frozen=True, slots=True)
class Caller:
    user: AppUser
    now: datetime
    context: ActorContext
    # Everyone whose account is held until this work commits, by id.
    held: Mapping[uuid.UUID, AppUser] = field(default_factory=dict)

    @contextmanager
    def elevated(self) -> Iterator[None]:
        with rls_transaction(self.context.as_system()):
            yield

    def authorize(
        self,
        action: Action,
        *,
        event_id: uuid.UUID | None = None,
        committee_id: uuid.UUID | None = None,
        disallow: Iterable[uuid.UUID] = (),
        sealed: bool = False,
    ) -> PolicyDecision:
        """``sealed``: the record is about a safeguarding matter, so only someone cleared for those may act on it."""
        scope = event_scope(event_id) if event_id is not None else None
        if committee_id is not None:
            scope = ScopeRef(ScopeType.COMMITTEE, committee_id)
        return authorize(
            self.user,
            action,
            AuthorizationContext(
                now=self.now,
                required_scope=scope,
                disallow_actor_ids=frozenset(str(person) for person in disallow),
                sensitivity=SensitivityTier.SAFEGUARDING if sealed else SensitivityTier.STANDARD,
            ),
        )

    def is_cleared(self) -> bool:
        """For safeguarding matters, under the grant this work is done with."""
        grants = load_actor(self.user).grants
        return any(grant.is_live(self.now) and grant.clears(SensitivityTier.SAFEGUARDING) for grant in grants)

    def colleague(self, person_id: uuid.UUID) -> AppUser:
        """Someone who took an earlier step, held since before the record was locked."""
        person = self.held.get(person_id)
        if person is None:
            raise changed_meanwhile()
        return person

    def disclose(self, resource_type: str, ids: Iterable[uuid.UUID]) -> None:
        """Count what is about to be returned towards the caller's reading limits, which may refuse it."""
        found = tuple(ids)
        if found:
            guard_sensitive_read(actor_id=self.user.pk, resource_type=resource_type, record_ids=found, now=self.now)

    def finish(
        self,
        decision: PolicyDecision,
        action: str,
        resource_type: str,
        resource_id: uuid.UUID,
        metadata: Mapping[str, Any],
        *,
        sealed: bool = False,
    ) -> None:
        """``sealed`` keeps the event from everyone who is not cleared for safeguarding. An event never changes, so
        it cannot be marked later."""
        marked = {"sensitivity": SensitivityTier.SAFEGUARDING.value} if sealed else {}
        self.disclose(resource_type, [resource_id])
        record_audit_event(
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            outcome="success",
            actor_id=self.user.pk,
            actor_role=acting_role(decision),
            policy_id=decision.policy_id,
            metadata={**metadata, **marked},
        )


def changed_meanwhile() -> ConflictError:
    return ConflictError("This record changed while you were working. Load it again and retry.")


def _hold_accounts(caller: Caller, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, AppUser]:
    """Keep these people's access as it is until this work commits, and refuse a caller whose access has changed.

    Revoking a grant or closing an account updates the row, so it waits for the lock or is seen here."""
    wanted = {caller.user.pk, *ids}
    with caller.elevated():
        hold_accounts(*wanted)
        accounts = {account.pk: account for account in AppUser.objects.filter(pk__in=wanted)}
    require_current(caller.user, accounts.get(caller.user.pk))
    return accounts


@contextmanager
def reading(user: AppUser, now: datetime) -> Iterator[Caller]:
    with bound_compartment(user) as context, rls_transaction(context):
        yield Caller(user, now, context)


def _hold_subjects(subjects: Iterable[tuple[str, uuid.UUID]]) -> None:
    """Keep these people from being erased, or put under a legal hold, until this work commits."""
    named = sorted(set(subjects))
    for kind, subject_id in named:
        lock_subject(kind, subject_id)
    if named:
        lock_holds()


@contextmanager
def writing(user: AppUser, now: datetime, *, people: People = tuple, subjects: Subjects = tuple) -> Iterator[Caller]:
    """``people`` reads who took the earlier steps on a record, and ``subjects`` whom it is about. Both run as the
    caller, before any lock."""
    with bound_compartment(user) as context, rls_transaction(context):
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                # A payment and its two legs point at each other, so none can be checked before all exist. An
                # audit event written earlier in the same transaction turns the waiting off.
                cursor.execute("SET CONSTRAINTS ALL DEFERRED")
        caller = Caller(user, now, context)
        earlier = tuple(people())
        _hold_subjects(subjects())
        yield Caller(user, now, context, _hold_accounts(caller, earlier))


def find[M: Model](rows: QuerySet[M], record_id: uuid.UUID, what: str) -> M:
    """The row, if the caller may see it."""
    row = rows.filter(pk=record_id).first()
    if row is None:
        raise NotFoundError(f"{what} not found.")
    return row


def lock[M: Model](model: type[M], record_id: uuid.UUID, what: str) -> M:
    """Call after authorizing: people who may only read a row cannot lock it, and would be told it is missing."""
    before_locking(_STEPS[model], [record_id])
    return find(model._default_manager.select_for_update(), record_id, what)


def lock_for_ledger[M: Model](caller: Caller, model: type[M], record_id: uuid.UUID, what: str) -> M:
    """Call after authorizing. Nobody's own access changes these rows, so the server locks and writes them."""
    before_locking(_STEPS[model], [record_id])
    with caller.elevated():
        return find(model._default_manager.select_for_update(), record_id, what)


def require_unmoved(before: Model, after: Model, *names: str) -> None:
    if any(getattr(before, name) != getattr(after, name) for name in names):
        raise changed_meanwhile()


def hold_event(event_id: uuid.UUID, *, to_change: bool = True) -> None:
    """``to_change``: False for steps that only take something back, which a closed event still allows."""
    event = Gateways.events.hold(event_id)
    if event is None:
        raise NotFoundError("Event not found.")
    if to_change and not event.is_open:
        raise ConflictError("This event is closed, so its finances can no longer change.")


def hold_line(caller: Caller, line_id: uuid.UUID, event_id: uuid.UUID) -> EventBudgetLine:
    """An active budget line of this event, kept from being archived until the transaction ends."""
    before_locking(Step.LINE, [line_id])
    with caller.elevated():
        line = EventBudgetLine.objects.select_for_update().filter(pk=line_id, event_id=event_id).first()
    if line is None:
        raise NotFoundError("Budget line not found on this event.")
    if line.archived_at is not None:
        raise ConflictError("This budget line is archived. Restore it before charging anything to it.")
    return line


def hold_pool(pool_id: uuid.UUID) -> FundPool:
    return lock(FundPool, pool_id, "Fund pool")


def save_or_explain(save: Callable[[], None], refusals: Mapping[str, ConflictError]) -> None:
    """Save, and turn a broken rule named in ``refusals`` into its refusal. Any other error is a fault."""
    try:
        with transaction.atomic():
            save()
    except IntegrityError as error:
        for constraint, refusal in refusals.items():
            if breaks(error, constraint):
                raise refusal from None
        raise


def colleagues(caller: Caller, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    """Names of the people a record mentions. People cannot read each other's accounts, so this reads as the
    system."""
    wanted = {person for person in ids if person is not None}
    if not wanted:
        return {}
    with caller.elevated():
        return dict(AppUser.objects.filter(pk__in=wanted).values_list("pk", "display_name"))


Money = tuple[str, int]


def amount_change(before: Money, after: Money) -> dict[str, Any]:
    """For the audit event: a row keeps only its latest amount, so what it was is on record nowhere else."""
    if before == after:
        return {}
    return {
        "currency_before": before[0],
        "amount_minor_before": before[1],
        "currency": after[0],
        "amount_minor": after[1],
    }


def ids_of(rows: Sequence[Model]) -> list[uuid.UUID]:
    return [row.pk for row in rows]
