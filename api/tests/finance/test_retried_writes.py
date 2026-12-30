"""Every finance write sent twice with one key: the retry says the same, and what is kept names nobody."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from apps.finance.domain.fx import FX_RATE_SCALE
from apps.finance.domain.rules import local_day
from apps.finance.models import Budget
from apps.identity.domain.roles import Role
from apps.platform.domain.money import Currency
from tests.finance.budget_support import figures, funded, lines_of, new_board
from tests.finance.support import REASON, Treasury, across, balance_matches, new_pool, new_student, yesterday
from tests.people import send, signed_in
from tests.test_retried_writes import FINANCE, Twice, retried_routes, stored

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role"), pytest.mark.security_authz]
LEDGER = tuple(
    f"/api/v1/finance/{name}"
    for name in ("accounts", "fiscal-years", "fiscal-periods", "period-reopens", "journal-vouchers", "journal-batches")
)
EXCHANGE = ("/api/v1/finance/fx-quotes", "/api/v1/finance/fx-transfers")
COMMITTEE_BUDGETS = tuple(
    f"/api/v1/finance/{name}"
    for name in ("budgets", "governance-lines", "encumbrances", "variance-overrides", "virements")
)


def test_every_write_answers_a_retry_the_same_and_stores_only_an_id(treasury: Treasury) -> None:
    keeper, second, third = (Twice(signed_in(user)) for user in (treasury.keeper, treasury.second, treasury.third))
    budgeter, drafter, approver = (
        Twice(signed_in(user)) for user in (treasury.budgeter, treasury.drafter, treasury.approver)
    )
    event = f"finance/events/{treasury.event.pk}"
    why = {"reason": REASON}

    spare = f"finance/pools/{keeper('finance/pools', {'code': 'SPARE', 'name': 'Spare', 'currency': 'KES'})['id']}"
    keeper(spare, {"name": "Spare pool"}, version=1, method="patch")
    keeper(f"{spare}/archive", why, version=2)
    keeper(f"{spare}/restore", {}, version=3)

    pool = f"finance/pools/{treasury.pool.pk}"
    keeper(f"{pool}/deposits", {"amount_minor": 90_000})
    ask = {"amount_minor": 1_000, "purpose": "Bank charges"}
    one, other = (f"finance/pool-withdrawals/{keeper(f'{pool}/withdrawals', ask)['id']}" for _ in range(2))
    second(f"{one}/approve", {}, version=1)
    third(f"{one}/execute", {}, version=2)
    second(f"{other}/reject", {"note": REASON}, version=1)

    meals = {"category": "MEALS", "description": "Lunch for volunteers", "currency": "KES", "planned_minor": 500}
    line = f"finance/budget-lines/{budgeter(f'{event}/budget-lines', meals)['id']}"
    budgeter(line, {"planned_minor": 600}, version=1, method="patch")
    budgeter(f"{line}/archive", why, version=2)
    budgeter(f"{line}/restore", {}, version=3)
    budgeter(f"{line}/archive", why, version=4)

    payment = {
        "kind": "EXPENSE",
        "description": "Lunch",
        "counterparty": "Amina Caterers",
        "currency": "KES",
        "amount_minor": 500,
        "occurred_on": yesterday().isoformat(),
    }
    record = f"finance/records/{budgeter(f'{event}/records', payment)['id']}"
    budgeter(record, {"amount_minor": 400}, version=1, method="patch")
    budgeter(f"{record}/archive", why, version=2)
    budgeter(f"{record}/restore", {}, version=3)

    fees = {
        "recipient": {"kind": "BENEFICIARY", "beneficiary_id": str(new_student("Zawadi Example").pk)},
        "support_kind": "SUPPORT",
        "description": "Fees for Zawadi",
        "currency": "KES",
        "amount_minor": 50_000,
    }
    paid = f"finance/allocations/{drafter(f'{event}/allocations', fees)['id']}"
    drafter(paid, {"amount_minor": 40_000}, version=1, method="patch")
    drafter(f"{paid}/archive", why, version=2)
    drafter(f"{paid}/restore", {}, version=3)
    approver(f"{paid}/approve", {}, version=4)
    approver(f"{paid}/withdraw-approval", why, version=5)
    approver(f"{paid}/approve", {}, version=6)
    keeper(f"{paid}/disburse", {"fund_pool_id": str(treasury.pool.pk)}, version=7)

    everyone = (keeper, second, third, budgeter, drafter, approver)
    bodies = stored()
    assert bodies
    assert all(set(body) == {"id"} for body in bodies), bodies

    dropped = treasury.draft()
    drafter(f"finance/allocations/{dropped.pk}/archive", why, version=1)
    deleted = _deleted_twice(line, 5) | _deleted_twice(f"finance/allocations/{dropped.pk}", 2)
    assert set.union(deleted, *(person.used for person in everyone)) == retried_routes(FINANCE) - retried_routes(
        LEDGER + EXCHANGE + COMMITTEE_BUDGETS
    )


def test_every_write_to_the_ledger_answers_a_retry_the_same(treasury: Treasury) -> None:
    officer, approver = (Twice(signed_in(user)) for user in (treasury.keeper, treasury.second))
    why = {"reason": REASON}
    expense = {"account_type": "EXPENSE", "functional_expense_class": "MANAGEMENT_AND_GENERAL"}
    fees, owed = (
        officer("finance/accounts", {"code": code, "name": name, **kind})["id"]
        for code, name, kind in (("5830", "Audit fees", expense), ("2020", "Audit owed", {"account_type": "LIABILITY"}))
    )
    officer(f"finance/accounts/{fees}", {"name": "Audit"}, version=1, method="patch")
    year = officer("finance/fiscal-years", {"name": "Later", "starts_on": "2060-01-01"})
    first, second = year["periods"][:2]

    body = {
        "description": "Audit",
        "fiscal_period_id": first["id"],
        "accounting_date": first["starts_on"],
        "lines": [
            {"account_id": fees, "currency": "KES", "debit_minor": 900},
            {"account_id": owed, "currency": "KES", "credit_minor": 900},
        ],
    }
    one, other = (f"finance/journal-vouchers/{officer('finance/journal-vouchers', body)['id']}" for _ in range(2))
    officer(one, {"description": "Audit fees"}, version=1, method="patch")
    officer(f"{one}/submit", {}, version=2)
    entry = approver(f"{one}/approve", {}, version=3)["batch_id"]
    officer(f"{other}/cancel", why, version=1)
    officer(f"finance/journal-batches/{entry}/reverse", why)

    period = f"finance/fiscal-periods/{second['id']}"
    officer(f"{period}/soft-close", {}, version=1)
    officer(f"{period}/request-hard-close", {}, version=2)
    approver(f"{period}/approve-hard-close", {}, version=3)
    asked = officer(f"{period}/reopen-requests", why)["id"]
    approver(f"finance/period-reopens/{asked}/approve", {}, version=1)

    assert all(set(body) == {"id"} for body in stored())
    assert officer.used | approver.used == retried_routes(LEDGER)


def test_every_write_of_an_exchange_answers_a_retry_the_same(treasury: Treasury) -> None:
    keeper, second, third = (Twice(signed_in(user)) for user in (treasury.keeper, treasury.second, treasury.third))
    dollars = new_pool(treasury.keeper, Currency.USD)
    treasury.fund(10_000, dollars)
    rate = {
        "base_currency": "USD",
        "quote_currency": "KES",
        "rate_scaled": 129 * FX_RATE_SCALE,
        "effective_date": local_day(timezone.now()).isoformat(),
        "quote_source": "Central bank",
    }
    quote = keeper("finance/fx-quotes", rate)["id"]
    second(f"finance/fx-quotes/{quote}/approve", {}, version=1)
    wire = {
        "source_pool_id": str(dollars.pk),
        "dest_pool_id": str(treasury.pool.pk),
        "rate_quote_id": quote,
        "source_debited_minor": 1_000,
    }
    one, other = (f"finance/fx-transfers/{keeper('finance/fx-transfers', wire)['id']}" for _ in range(2))
    second(f"{one}/approve", {}, version=1)
    third(f"{one}/settle", {}, version=2)
    keeper(f"{other}/cancel", {"reason": REASON}, version=1)

    assert all(set(body) == {"id"} for body in stored())
    assert keeper.used | second.used | third.used == retried_routes(EXCHANGE)
    assert (balance_matches(dollars), balance_matches(treasury.pool)) == (9_000, 129_000)


def test_every_write_of_a_committee_budget_answers_a_retry_the_same() -> None:
    board = new_board()
    treasurer, chair = (Twice(signed_in(user)) for user in (board.treasurer, board.chair))
    today = timezone.localdate()
    terms = {
        "title": "Travel this year",
        "starts_on": today.isoformat(),
        "ends_on": (today + timedelta(days=100)).isoformat(),
        "minor_virement_max_minor": 100_000,
        "parent_id": None,
        "subject_id": None,
    }
    level = {"workspace_id": str(board.place.pk), "hierarchy_level": "COMMITTEE", "currency": "KES"}
    lines = [
        {"category": kind, "description": kind.title(), "amount_minor": 1_000_000, "is_admin_overhead": False}
        for kind in ("TRAVEL", "MEALS")
    ]
    budget = treasurer("finance/budgets", {**terms, **level})
    path = f"finance/budgets/{budget['id']}"
    for name, body, method in (
        ("", {**terms, "title": "Travel"}, "put"),
        ("/lines", {"lines": lines}, "put"),
        ("/submit", {}, "post"),
        ("/return", {}, "post"),
        ("/submit", {}, "post"),
    ):
        budget = treasurer(f"{path}{name}", body, version=budget["version"], method=method)
    motion = {"motion_id": str(board.adopted().pk)}
    budget = chair(f"{path}/ratify", motion, version=budget["version"])

    source, target = (row["id"] for row in budget["lines"])
    order = {
        "fund_pool_id": str(funded().pk),
        "source_type": "PURCHASE_COMMITMENT",
        "source_id": None,
        "description": "Bus hire order",
        "amount_minor": 400_000,
    }
    held = treasurer(f"finance/governance-lines/{source}/encumbrances", order)
    back = {"amount_minor": 100_000, "reason": REASON}
    treasurer(f"finance/encumbrances/{held['id']}/release", back, version=held["version"])
    more = {"amount_minor": 50_000, "reason": REASON}
    asked = treasurer(f"finance/governance-lines/{source}/variance-overrides", more)["id"]
    chair(f"finance/variance-overrides/{asked}/approve", {"motion_id": None}, version=1)
    move = treasurer("finance/virements", {**more, "source_line_id": source, "target_line_id": target})["id"]
    chair(f"finance/virements/{move}/approve", {"motion_id": None}, version=1)

    assert all(set(body) == {"id"} for body in stored())
    assert treasurer.used | chair.used == retried_routes(COMMITTEE_BUDGETS)
    [first, second] = lines_of(Budget(pk=budget["id"]))
    assert (figures(first), figures(second)) == ((950_000, 300_000, 0), (1_050_000, 0, 0))
    assert first.variance_override_minor == 50_000


def _deleted_twice(path: str, version: int) -> set[str]:
    client, key = signed_in(across(Role.SYSTEM_ADMIN)), uuid.uuid4().hex
    first, again = (_delete(client, path, version, key) for _ in range(2))
    assert (first.status_code, again.status_code) == (204, 204), first.content
    assert (first.content, again.content) == (b"", b"")
    assert again["Idempotent-Replayed"] == "true"
    return {f"{first.resolver_match.url_name}:DELETE"}


def _delete(client: Any, path: str, version: int, key: str) -> Any:
    return send(client, f"/api/v1/{path}", version=version, key=key, method="delete")
