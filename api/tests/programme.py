"""Builders for programme records, made through the services by an organization-wide System Admin."""

from __future__ import annotations

import itertools
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

import pytest
from django.db import DatabaseError, connection, connections, transaction
from django.utils import timezone

from apps.finance.domain.allocations import AllocationStep, MovementKind
from apps.finance.domain.money import Currency
from apps.finance.models import (
    BudgetCategory,
    EventBudgetLine,
    FundPool,
    MissionAllocation,
    RecipientKind,
    SupportKind,
)
from apps.finance.services import allocations, budgets, pools
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.missions.domain.programme import EventType
from apps.missions.models import MissionTrip, ProgrammeEvent, RetreatDay, RetreatSession
from apps.missions.services import events, retreats
from apps.platform.http.etag import IfMatch, etag_for
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction
from apps.teams.models import TeamMember
from tests.conftest import grant

Acting = Callable[[AppUser], AbstractContextManager[None]]

_numbers = itertools.count(1)


class _Undo(Exception):
    pass


def match(version: int) -> IfMatch:
    return IfMatch(frozenset({etag_for(version)}))


def new_user(*roles: Role, name: str = "") -> AppUser:
    user = AppUser.objects.create_user(
        f"programme{next(_numbers)}@example.invalid", must_enroll_mfa=False, display_name=name
    )
    for role in roles:
        grant(user, role)
    return user


def change_account(account: AppUser, **fields: object) -> None:
    """Only the system may change what an account may do."""
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=account.pk).update(**fields)


def scoped_user(role: Role, scope_id: uuid.UUID, kind: ScopeType = ScopeType.EVENT, **extra: object) -> AppUser:
    user = new_user()
    grant(user, role, kind, scope_id=scope_id, **extra)
    return user


@contextmanager
def as_person(user: AppUser) -> Iterator[None]:
    context = actor_context_for_user(user)
    assert context is not None
    with rls_transaction(context):
        yield


def member(name: str = "", user: AppUser | None = None) -> TeamMember:
    with rls_transaction(SYSTEM_CONTEXT):
        return TeamMember.objects.create(name=name or f"Member {next(_numbers)}", user=user)


def make_event(admin: AppUser, type: EventType = EventType.RETREAT, title: str = "") -> ProgrammeEvent:
    with as_person(admin):
        return events.create_event(admin, events.EventDraft(type=type, title=title or f"Event {next(_numbers)}"))


def make_mission(admin: AppUser, title: str = "") -> MissionTrip:
    number = next(_numbers)
    with as_person(admin):
        return events.create_mission(
            admin,
            events.EventDraft(type=EventType.MISSION_TRIP, title=title or f"Mission {number}"),
            events.TripDraft(occurrence_code=f"M-{number}"),
        )


def make_day(admin: AppUser, event: ProgrammeEvent, number: int = 1) -> RetreatDay:
    with as_person(admin):
        return retreats.create_day(admin, event.pk, day_number=number)


def make_session(admin: AppUser, day: RetreatDay, starts_at: datetime, minutes: int = 60) -> RetreatSession:
    with as_person(admin):
        return retreats.create_session(
            admin,
            day.pk,
            retreats.SessionDraft(
                title=f"Session {next(_numbers)}", starts_at=starts_at, ends_at=starts_at + timedelta(minutes=minutes)
            ),
        )


def make_pool(admin: AppUser, balance: int = 100_000, currency: Currency = Currency.KES) -> FundPool:
    with as_person(admin):
        pool = pools.create_pool(admin, name=f"Pool {next(_numbers)}", currency=currency)
        if not balance:
            return pool
        return pools.adjust_pool(
            admin,
            pool.pk,
            kind=MovementKind.DEPOSIT,
            amount_minor=balance,
            reason="Opening balance",
            if_match=match(pool.version),
        )


def make_line(
    admin: AppUser,
    event_id: uuid.UUID,
    pool: FundPool | None = None,
    planned: int = 100_000,
    currency: Currency = Currency.KES,
) -> EventBudgetLine:
    with as_person(admin):
        line = budgets.create_line(
            admin, event_id, budgets.LineDraft(currency, BudgetCategory.SUPPORT, "Support", planned)
        )
        return budgets.fund_line(admin, line.pk, pool.pk, match(line.version)) if pool else line


def need_terms(line: EventBudgetLine, amount: int = 10_000) -> allocations.Terms:
    return allocations.Terms(
        budget_line_id=line.pk,
        amount_minor=amount,
        purpose="Water tanks",
        support_kind=SupportKind.SUPPORT,
        recipient_kind=RecipientKind.NEED,
        need="Clean water",
        people_count=40,
    )


def make_draft(author: AppUser, line: EventBudgetLine, amount: int = 10_000) -> MissionAllocation:
    with as_person(author):
        return allocations.create_allocation(author, line.event_id, need_terms(line, amount))


def step(user: AppUser, allocation: MissionAllocation, kind: AllocationStep, reason: str = "") -> MissionAllocation:
    with as_person(user):
        return allocations.take_allocation_step(
            user, allocation.pk, kind, if_match=match(allocation.version), reason=reason
        )


@dataclass(frozen=True, slots=True)
class Funded:
    """A mission with a funded line and two people who may draft and approve its allocations."""

    admin: AppUser
    first: AppUser
    second: AppUser
    mission: MissionTrip
    pool: FundPool
    line: EventBudgetLine


def funded_mission(balance: int = 100_000, planned: int = 100_000) -> Funded:
    admin = new_user(Role.SYSTEM_ADMIN)
    mission = make_mission(admin)
    pool = make_pool(admin, balance)
    return Funded(
        admin=admin,
        first=scoped_user(Role.MISSION_COORDINATOR, mission.pk),
        second=scoped_user(Role.MISSION_COORDINATOR, mission.pk),
        mission=mission,
        pool=pool,
        line=make_line(admin, mission.pk, pool, planned),
    )


def _delay_checks() -> None:
    """The audit entry of a change made earlier in the test leaves every check immediate. A test that writes
    rows itself would then be refused at its first half-finished step, not by the rule it is about."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


@contextmanager
def undone() -> Iterator[None]:
    """Run the block and roll it back, so one test can try many changes on the same rows."""
    try:
        with transaction.atomic():
            _delay_checks()
            yield
            raise _Undo
    except _Undo:
        pass


@contextmanager
def without_triggers() -> Iterator[None]:
    """Put a row into a state its triggers would refuse, to test what they allow from there."""
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = replica")
        yield
        cursor.execute("SET LOCAL session_replication_role = origin")


def refused(code: str, attempt: Callable[..., object], *args: object, **kwargs: object) -> None:
    """The database itself refuses ``attempt`` with this SQLSTATE."""
    _delay_checks()
    with pytest.raises(DatabaseError) as refusal, transaction.atomic():
        attempt(*args, **kwargs)
    assert getattr(refusal.value.__cause__, "sqlstate", "") == code


def run_together(works: Sequence[Callable[[], object]]) -> list[str]:
    """Start every callable at the same instant, each on its own connection. "ok" or the error's class name,
    in the order given; "stuck" for one that never finished."""
    barrier = threading.Barrier(len(works))
    outcomes = ["stuck"] * len(works)

    def run(index: int, work: Callable[[], object]) -> None:
        try:
            connection.ensure_connection()
            barrier.wait(timeout=30)
            work()
            outcomes[index] = "ok"
        except Exception as error:
            outcomes[index] = type(error).__name__
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=item, daemon=True) for item in enumerate(works)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return outcomes


def while_held(
    first: Callable[[], object], second: Callable[[], object], then: Callable[[], object] | None = None
) -> str:
    """Run ``first`` in an open transaction, prove that ``second`` waits for it on another connection, run
    ``then`` in the first transaction if given, and commit. Returns what became of ``second``: "ok" or its
    error's class name."""
    outcome: list[str] = []
    backend: list[int] = []

    def run() -> None:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                backend.append(cursor.fetchone()[0])
            second()
            outcome.append("ok")
        except Exception as error:
            outcome.append(type(error).__name__)
        finally:
            connections.close_all()

    other = threading.Thread(target=run, daemon=True)
    with transaction.atomic():
        first()
        other.start()
        deadline = time.monotonic() + 20
        waiting = False
        while not waiting and not outcome and time.monotonic() < deadline:
            time.sleep(0.02)
            with connection.cursor() as cursor:
                cursor.execute("SELECT cardinality(pg_blocking_pids(%s)) > 0", [backend[0] if backend else 0])
                waiting = cursor.fetchone()[0]
        if then is not None:
            then()
    other.join(timeout=30)
    assert waiting, f"the second change did not wait for the first: {outcome}"
    return outcome[0] if outcome else "stuck"


def soon(hours: int = 24) -> datetime:
    return (timezone.now() + timedelta(hours=hours)).replace(minute=0, second=0, microsecond=0)
