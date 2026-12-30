"""The general ledger as finance staff use it, over the API and as the database role the server runs with."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.finance.adapters import register_rate_source
from apps.finance.domain.posting import ALWAYS_NEEDED
from apps.finance.domain.rules import local_day
from apps.finance.models import JournalBatch
from apps.finance.services import records as budgets
from apps.finance.services.rates import QuotedRates
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.platform.domain.days import day_text
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import grant, register_scope
from tests.finance.support import REASON, Treasury, across, at, count
from tests.people import new_account, signed_in
from tests.people import send as send_to

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]


def send(client: Client, path: str, body: object | None = None, **extra: Any) -> Any:
    return send_to(client, f"/api/v1/finance/{path}", body, **extra)


def read(client: Client, path: str, **query: Any) -> Any:
    response = client.get(f"/api/v1/finance/{path}", query)
    assert response.status_code == 200, response.content
    return response.json()


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.content
    return response.json()


def refused(response: Any, status: int, code: str = "") -> None:
    assert response.status_code == status, response.content
    if code:
        assert response.json()["error"]["code"] == code, response.content


@pytest.fixture
def officer(treasury: Treasury) -> Client:
    return signed_in(across(Role.FINANCE_OFFICER))


@pytest.fixture
def approver(treasury: Treasury) -> Client:
    return signed_in(across(Role.FINANCE_APPROVER))


def account(client: Client, code: str) -> str:
    found: str = next(row["id"] for row in read(client, "accounts", limit=100)["items"] if row["code"] == code)
    return found


def this_month(client: Client) -> Any:
    today = local_day(timezone.now()).isoformat()
    [year] = read(client, "fiscal-years")["items"]
    return next(one for one in year["periods"] if one["number"] != 13 and one["starts_on"] <= today <= one["ends_on"])


def voucher_body(client: Client, **extra: object) -> dict[str, object]:
    period = this_month(client)
    return {
        "description": "Bank fees for the month",
        "fiscal_period_id": period["id"],
        "accounting_date": period["starts_on"],
        "lines": [
            {"account_id": account(client, "5810"), "currency": "KES", "debit_minor": 900},
            {"account_id": account(client, "2010"), "currency": "KES", "credit_minor": 900},
        ],
        **extra,
    }


def posted(officer: Client, approver: Client, **extra: object) -> Any:
    row = ok(send(officer, "journal-vouchers", voucher_body(officer, **extra)), 201)
    row = ok(send(officer, f"journal-vouchers/{row['id']}/submit", version=row["version"]))
    return ok(send(approver, f"journal-vouchers/{row['id']}/approve", version=row["version"]))


# --- Vouchers -------------------------------------------------------------------------------------


def test_a_voucher_reaches_the_ledger_once_another_person_approves_it(officer: Client, approver: Client) -> None:
    response = send(officer, "journal-vouchers", voucher_body(officer))
    row = ok(response, 201)
    assert (row["status"], row["batch_id"], response["ETag"]) == ("DRAFT", None, f'"{row["version"]}"')
    path = f"journal-vouchers/{row['id']}"
    row = ok(send(officer, path, {"description": "Bank fees"}, version=row["version"], method="patch"))
    refused(send(approver, f"{path}/approve", version=row["version"]), 409)
    row = ok(send(officer, f"{path}/submit", version=row["version"]))
    assert row["status"] == "PENDING_APPROVAL"
    refused(send(officer, path, {"description": "Other"}, version=row["version"], method="patch"), 409)
    assert read(approver, "journal-batches")["items"] == []

    row = ok(send(approver, f"{path}/approve", version=row["version"]))
    assert row["status"] == "POSTED"
    entry = read(officer, f"journal-batches/{row['batch_id']}")
    assert (entry["source_kind"], entry["description"], entry["voucher_id"]) == (
        "MANUAL_VOUCHER",
        "Bank fees",
        row["id"],
    )
    assert [(one["account_code"], one["debit_minor"], one["credit_minor"]) for one in entry["lines"]] == [
        ("5810", 900, 0),
        ("2010", 0, 900),
    ]
    refused(send(approver, f"{path}/approve", version=row["version"]), 409)
    with rls_transaction(SYSTEM_CONTEXT):
        [event] = AuditEvent.objects.filter(action="finance.voucher.approve")
    assert event.metadata["entry_id"] == row["batch_id"]


def test_whoever_prepared_a_voucher_never_approves_it(treasury: Treasury) -> None:
    leader, other = signed_in(treasury.keeper), signed_in(treasury.second)
    row = ok(send(leader, "journal-vouchers", voucher_body(leader)), 201)
    path = f"journal-vouchers/{row['id']}"
    refused(send(other, path, {"description": "Mine"}, version=row["version"], method="patch"), 403)
    refused(send(other, f"{path}/submit", version=row["version"]), 403)
    row = ok(send(leader, f"{path}/submit", version=row["version"]))
    refused(send(leader, f"{path}/approve", version=row["version"]), 403)
    assert ok(send(other, f"{path}/approve", version=row["version"]))["status"] == "POSTED"


def test_a_voucher_that_does_not_balance_stays_a_draft(officer: Client) -> None:
    body = voucher_body(officer)
    lines = body["lines"]
    assert isinstance(lines, list)
    lines[1]["credit_minor"] = 899
    row = ok(send(officer, "journal-vouchers", body), 201)
    response = send(officer, f"journal-vouchers/{row['id']}/submit", version=row["version"])
    refused(response, 400, "unbalanced_entry")
    assert read(officer, f"journal-vouchers/{row['id']}")["status"] == "DRAFT"


def test_a_line_has_one_side_and_never_moves_money_of_a_pool(officer: Client) -> None:
    body = voucher_body(officer)
    lines = body["lines"]
    assert isinstance(lines, list)
    refused(send(officer, "journal-vouchers", {**body, "lines": [{**lines[0], "credit_minor": 5}]}), 400)
    refused(send(officer, "journal-vouchers", {**body, "lines": []}), 400)
    bank = {**lines[0], "account_id": account(officer, "1020-KES")}
    refused(send(officer, "journal-vouchers", {**body, "lines": [bank, lines[1]]}), 409)
    header = {**lines[0], "account_id": account(officer, "5400")}
    row = ok(send(officer, "journal-vouchers", {**body, "lines": [header, lines[1]]}), 201)
    refused(send(officer, f"journal-vouchers/{row['id']}/submit", version=row["version"]), 409)
    late = (date.fromisoformat(this_month(officer)["ends_on"]) + timedelta(days=1)).isoformat()
    refused(send(officer, "journal-vouchers", {**body, "accounting_date": late}), 400)


def test_a_cancelled_voucher_never_reaches_the_ledger(officer: Client, approver: Client) -> None:
    row = ok(send(officer, "journal-vouchers", voucher_body(officer)), 201)
    path = f"journal-vouchers/{row['id']}"
    row = ok(send(officer, f"{path}/submit", version=row["version"]))
    row = ok(send(approver, f"{path}/cancel", {"reason": REASON}, version=row["version"]))
    assert (row["status"], row["cancel_reason"]) == ("CANCELLED", REASON)
    refused(send(approver, f"{path}/approve", version=row["version"]), 409)
    assert count(JournalBatch) == 0


def test_a_voucher_may_name_a_committee_and_nothing_else(officer: Client, treasury: Treasury) -> None:
    committee = register_scope(ScopeType.COMMITTEE, "Finance committee")
    row = ok(send(officer, "journal-vouchers", voucher_body(officer, committee_id=str(committee.pk))), 201)
    assert row["committee_id"] == str(committee.pk)
    path = f"journal-vouchers/{row['id']}"
    assert (
        ok(send(officer, path, {"committee_id": None}, version=row["version"], method="patch"))["committee_id"] is None
    )
    refused(send(officer, "journal-vouchers", voucher_body(officer, committee_id=str(treasury.event.pk))), 404)
    assert read(officer, "journal-vouchers", committee_id=str(committee.pk))["items"] == []


def test_a_voucher_in_a_currency_without_a_rate_is_refused_before_anyone_approves_it(officer: Client) -> None:
    register_rate_source(QuotedRates())
    body = voucher_body(officer)
    lines = body["lines"]
    assert isinstance(lines, list)
    pounds = [{**line, "currency": "GBP"} for line in lines]
    row = ok(send(officer, "journal-vouchers", {**body, "lines": pounds}), 201)
    path = f"journal-vouchers/{row['id']}"
    refused(send(officer, f"{path}/submit", version=row["version"]), 409, "exchange_rate_missing")
    row = ok(send(officer, path, {"lines": lines}, version=row["version"], method="patch"))
    assert ok(send(officer, f"{path}/submit", version=row["version"]))["status"] == "PENDING_APPROVAL"


def test_a_stale_version_changes_no_voucher(officer: Client, approver: Client) -> None:
    row = ok(send(officer, "journal-vouchers", voucher_body(officer)), 201)
    path, first = f"journal-vouchers/{row['id']}", row["version"]
    row = ok(send(officer, path, {"description": "Other"}, version=first, method="patch"))
    refused(send(officer, path, {"description": "Late"}, version=first, method="patch"), 412)
    refused(send(officer, f"{path}/submit", version=first), 412)
    row = ok(send(officer, f"{path}/submit", version=row["version"]))
    refused(send(approver, f"{path}/approve", version=first), 412)
    refused(send(approver, f"{path}/cancel", {"reason": REASON}, version=first), 412)
    assert read(officer, path)["version"] == row["version"]
    assert count(JournalBatch) == 0


# --- Kept for safeguarding ------------------------------------------------------------------------


@pytest.fixture
def cleared(treasury: Treasury) -> tuple[Client, Client]:
    """An officer and an approver cleared for safeguarding matters."""
    roles = (Role.FINANCE_OFFICER, Role.FINANCE_APPROVER)
    officer, approver = (signed_in(across(role, has_safeguarding_grant=True)) for role in roles)
    return officer, approver


def balances(client: Client) -> dict[str, tuple[str, str]]:
    found = read(client, "trial-balance")
    assert found["functional_debit_minor"] == found["functional_credit_minor"]
    return {row["account_code"]: (row["debit_minor"], row["credit_minor"]) for row in found["rows"]}


def test_a_sealed_voucher_is_kept_from_everyone_who_is_not_cleared(
    officer: Client, approver: Client, cleared: tuple[Client, Client]
) -> None:
    keeper, second = cleared
    refused(send(officer, "journal-vouchers", voucher_body(officer, is_safeguarding_sealed=True)), 403)
    row = ok(send(keeper, "journal-vouchers", voucher_body(keeper, is_safeguarding_sealed=True)), 201)
    assert row["is_safeguarding_sealed"] is True
    path = f"journal-vouchers/{row['id']}"
    row = ok(send(keeper, f"{path}/submit", version=row["version"]))
    for person in (officer, approver):
        assert read(person, "journal-vouchers")["items"] == []
        assert person.get(f"/api/v1/finance/{path}").status_code == 404
    refused(send(approver, f"{path}/approve", version=row["version"]), 404)
    refused(send(approver, f"{path}/cancel", {"reason": REASON}, version=row["version"]), 404)
    assert [one["id"] for one in read(second, "journal-vouchers")["items"]] == [row["id"]]
    row = ok(send(second, f"{path}/approve", version=row["version"]))

    entry = f"journal-batches/{row['batch_id']}"
    assert read(second, entry)["source_kind"] == "SAFEGUARDING_VOUCHER"
    for person in (officer, approver):
        assert read(person, "journal-batches")["items"] == []
        assert person.get(f"/api/v1/finance/{entry}").status_code == 404
    refused(send(officer, f"{entry}/reverse", {"reason": REASON}), 404)


def test_the_trial_balance_never_gives_a_sealed_entry_away(
    officer: Client, approver: Client, cleared: tuple[Client, Client]
) -> None:
    posted(officer, approver)
    before = read(officer, "trial-balance")
    posted(*cleared, is_safeguarding_sealed=True)
    assert read(officer, "trial-balance") == before
    assert balances(officer) == {"2010": ("0", "900"), "5810": ("900", "0")}
    assert balances(cleared[0]) == {"2010": ("0", "1800"), "5810": ("1800", "0")}

    earlier = (date.fromisoformat(this_month(officer)["starts_on"]) - timedelta(days=1)).isoformat()
    for day in (earlier, local_day(timezone.now()).isoformat()):
        assert read(officer, "trial-balance", as_of=day)["leaves_out_sealed"] is True
        assert read(cleared[0], "trial-balance", as_of=day)["leaves_out_sealed"] is False


def marks(step: str = "") -> set[str | None]:
    with rls_transaction(SYSTEM_CONTEXT):
        found = AuditEvent.objects.filter(action__startswith=f"finance.voucher.{step}")
        return {event.metadata.get("sensitivity") for event in found}


def test_every_event_about_a_sealed_voucher_is_marked_for_safeguarding(cleared: tuple[Client, Client]) -> None:
    keeper, second = cleared
    entry = f"journal-batches/{posted(keeper, second, is_safeguarding_sealed=True)['batch_id']}"
    asked = ok(send(keeper, f"{entry}/reverse", {"reason": REASON}), 201)
    ok(send(second, f"journal-vouchers/{asked['id']}/cancel", {"reason": REASON}, version=asked["version"]))
    draft = ok(send(keeper, "journal-vouchers", voucher_body(keeper, is_safeguarding_sealed=True)), 201)
    unsealed = {"is_safeguarding_sealed": False}
    ok(send(keeper, f"journal-vouchers/{draft['id']}", unsealed, version=draft["version"], method="patch"))
    for step in ("create", "submit", "approve", "request_reversal", "cancel", "update"):
        assert marks(step) == {"safeguarding"}, step


def test_the_entry_that_undoes_a_sealed_one_is_sealed_as_well(officer: Client, cleared: tuple[Client, Client]) -> None:
    keeper, second = cleared
    before = read(officer, "trial-balance")
    entry = f"journal-batches/{posted(keeper, second, is_safeguarding_sealed=True)['batch_id']}"
    target = read(keeper, entry)["reversal_target"]
    asked = ok(send(keeper, f"{entry}/reverse", {"reason": REASON}), 201)
    seen = {name: target[name] for name in ("fiscal_period_id", "accounting_date")}
    done = ok(send(second, f"journal-vouchers/{asked['id']}/approve", seen, version=asked["version"]))
    undoing = f"journal-batches/{done['batch_id']}"
    assert read(keeper, undoing)["is_safeguarding_sealed"] is True
    refused(officer.get(f"/api/v1/finance/{undoing}"), 404)
    assert read(officer, "trial-balance") == before
    assert balances(keeper) == {"2010": ("900", "900"), "5810": ("900", "900")}


def test_an_event_about_any_other_voucher_carries_no_mark(officer: Client, approver: Client) -> None:
    posted(officer, approver)
    assert marks() == {None}


# --- Undoing an entry -----------------------------------------------------------------------------


def test_undoing_an_entry_takes_two_people_and_happens_once(officer: Client, approver: Client) -> None:
    entry = read(officer, f"journal-batches/{posted(officer, approver)['batch_id']}")
    period = this_month(officer)
    assert entry["reversal_target"] == {
        "fiscal_period_id": period["id"],
        "period_number": period["number"],
        "period_starts_on": period["starts_on"],
        "period_ends_on": period["ends_on"],
        "accounting_date": entry["accounting_date"],
    }
    path = f"journal-batches/{entry['id']}/reverse"
    asked = ok(send(officer, path, {"reason": REASON}), 201)
    assert (asked["status"], asked["reverses_batch_id"]) == ("PENDING_APPROVAL", entry["id"])
    assert [(one["account_code"], one["debit_minor"], one["credit_minor"]) for one in asked["lines"]] == [
        ("5810", 0, 900),
        ("2010", 900, 0),
    ]
    waiting = read(officer, f"journal-batches/{entry['id']}")
    assert (waiting["reversal_voucher_id"], waiting["reversal_refusal"]) == (asked["id"], None)
    assert waiting["reversal_target"] == entry["reversal_target"]
    refused(send(officer, path, {"reason": REASON}), 409)
    refused(send(approver, path, {"reason": REASON}), 403)
    voucher = f"journal-vouchers/{asked['id']}/approve"
    seen = {"fiscal_period_id": period["id"], "accounting_date": entry["accounting_date"]}
    refused(send(officer, voucher, seen, version=asked["version"]), 403)
    for other in ({}, {**seen, "accounting_date": period["ends_on"]}, {"accounting_date": entry["accounting_date"]}):
        refused(send(approver, voucher, other, version=asked["version"]), 409)
    done = ok(send(approver, voucher, seen, version=asked["version"]))
    entry = read(officer, f"journal-batches/{entry['id']}")
    assert (entry["reversed_by_batch_id"], entry["reversal_target"]) == (done["batch_id"], None)
    assert entry["reversal_refusal"]
    refused(send(officer, path, {"reason": REASON}), 409)
    refused(send(officer, f"journal-batches/{done['batch_id']}/reverse", {"reason": REASON}), 409)
    balance = read(officer, "trial-balance")
    assert all(row["debit_minor"] == row["credit_minor"] for row in balance["rows"])


def test_a_reversal_is_refused_when_its_period_closed_after_it_was_shown(officer: Client, approver: Client) -> None:
    path = f"journal-batches/{posted(officer, approver)['batch_id']}"
    asked = ok(send(officer, f"{path}/reverse", {"reason": REASON}), 201)

    def shown() -> dict[str, str]:
        target = read(approver, path)["reversal_target"]
        return {name: target[name] for name in ("fiscal_period_id", "accounting_date")}

    before = shown()
    ok(period_step(officer, this_month(officer), "soft-close"))
    approve = f"journal-vouchers/{asked['id']}/approve"
    refused(send(approver, approve, before, version=asked["version"]), 409)
    assert read(approver, path)["reversed_by_batch_id"] is None
    after = shown()
    assert after != before
    done = ok(send(approver, approve, after, version=asked["version"]))
    assert read(approver, f"journal-batches/{done['batch_id']}")["accounting_date"] == after["accounting_date"]


def test_a_cancelled_request_leaves_the_entry_free_to_be_undone(officer: Client, approver: Client) -> None:
    path = f"journal-batches/{posted(officer, approver)['batch_id']}/reverse"
    asked = ok(send(officer, path, {"reason": REASON}), 201)
    ok(send(officer, f"journal-vouchers/{asked['id']}/cancel", {"reason": REASON}, version=asked["version"]))
    assert read(officer, path.removesuffix("/reverse"))["reversal_voucher_id"] is None
    assert ok(send(officer, path, {"reason": REASON}), 201)["id"] != asked["id"]


def test_money_of_a_pool_or_an_event_is_corrected_where_it_was_recorded(treasury: Treasury, officer: Client) -> None:
    treasury.fund(5_000)
    row = treasury.record()
    budgets.update_record(
        treasury.budgeter, row.pk, {"amount_minor": 7_000}, expected=at(row.version), now=timezone.now()
    )
    entries = read(officer, "journal-batches")["items"]
    assert sorted(entry["source_kind"] for entry in entries) == [
        "EVENT_RECORD",
        "EVENT_RECORD",
        "POOL_DEPOSIT",
        "REVERSAL",
    ]
    for entry in entries:
        assert entry["reversal_target"] is None
        assert entry["reversal_refusal"]
        if entry["source_kind"] != "POOL_DEPOSIT":
            assert f"{day_text(row.occurred_on)} on {treasury.event.name}" in entry["reversal_refusal"]
        refused(send(officer, f"journal-batches/{entry['id']}/reverse", {"reason": REASON}), 409)


# --- Fiscal periods -------------------------------------------------------------------------------


def period_step(client: Client, period: Any, step: str) -> Any:
    return send(client, f"fiscal-periods/{period['id']}/{step}", version=period["version"])


def test_a_period_is_closed_for_good_and_opened_again_by_two_people(officer: Client, approver: Client) -> None:
    entry_id = posted(officer, approver)["batch_id"]
    period = this_month(officer)
    refused(period_step(officer, period, "request-hard-close"), 409)
    period = ok(period_step(officer, period, "soft-close"))
    assert (period["status"], period["takes_entries"]) == ("SOFT_CLOSE", False)
    refused(period_step(approver, period, "approve-hard-close"), 409)
    period = ok(period_step(officer, period, "request-hard-close"))
    refused(period_step(officer, period, "approve-hard-close"), 403)
    period = ok(period_step(approver, period, "approve-hard-close"))
    assert period["status"] == "HARD_CLOSED"
    assert period["close_requested"]["by"]["id"] != period["hard_closed"]["by"]["id"]

    target = read(officer, f"journal-batches/{entry_id}")["reversal_target"]
    assert target["fiscal_period_id"] != period["id"]
    assert target["accounting_date"] == target["period_starts_on"]

    path = f"fiscal-periods/{period['id']}/reopen-requests"
    refused(send(officer, path, {"reason": REASON, "hours": 73}), 400)
    asked = ok(send(officer, path, {"reason": REASON}), 201)
    assert (asked["hours"], asked["expires_at"]) == (48, None)
    assert [one["id"] for one in this_month(officer)["reopen_requests"]] == [asked["id"]]
    approve = f"period-reopens/{asked['id']}/approve"
    refused(send(officer, approve, version=asked["version"]), 403)
    granted = ok(send(approver, approve, version=asked["version"]))
    period = this_month(officer)
    assert (period["status"], period["takes_entries"]) == ("OPEN", True)
    assert period["reopen_expires_at"] == granted["expires_at"]
    assert period["reopen_requests"] == []
    refused(send(approver, approve, version=granted["version"]), 409)


def test_a_stale_version_moves_no_period(officer: Client, approver: Client) -> None:
    first = this_month(officer)
    period = ok(period_step(officer, first, "soft-close"))
    refused(period_step(officer, first, "request-hard-close"), 412)
    ok(period_step(officer, period, "request-hard-close"))
    refused(period_step(approver, period, "approve-hard-close"), 412)
    assert this_month(officer)["status"] == "SOFT_CLOSE"
    path = f"fiscal-periods/{period['id']}/reopen-requests"
    asked = ok(send(officer, path, {"reason": REASON}), 201)
    refused(send(approver, f"period-reopens/{asked['id']}/approve", version=asked["version"] + 1), 412)


def test_someone_appointed_this_week_approves_nothing(treasury: Treasury) -> None:
    now, helper = timezone.now(), new_account("Helper")
    grant(helper, Role.FINANCE_APPROVER, approved_by=across(Role.SYSTEM_ADMIN), created_at=now, valid_from=now)
    keeper, appointee = signed_in(treasury.keeper), signed_in(helper)
    row = ok(send(keeper, "journal-vouchers", voucher_body(keeper)), 201)
    row = ok(send(keeper, f"journal-vouchers/{row['id']}/submit", version=row["version"]))
    period = ok(period_step(keeper, this_month(keeper), "soft-close"))
    asked = ok(send(keeper, f"fiscal-periods/{period['id']}/reopen-requests", {"reason": REASON}), 201)
    period = ok(period_step(keeper, period, "request-hard-close"))
    for response in (
        send(appointee, f"journal-vouchers/{row['id']}/approve", version=row["version"]),
        send(appointee, f"period-reopens/{asked['id']}/approve", version=asked["version"]),
        period_step(appointee, period, "approve-hard-close"),
    ):
        refused(response, 403)
        assert "seven days" in response.json()["error"]["message"]


def test_a_request_from_before_the_latest_close_no_longer_counts(officer: Client, approver: Client) -> None:
    period = ok(period_step(officer, this_month(officer), "soft-close"))
    path = f"fiscal-periods/{period['id']}/reopen-requests"
    first, second = (ok(send(officer, path, {"reason": REASON}), 201) for _ in range(2))
    ok(send(approver, f"period-reopens/{first['id']}/approve", version=1))
    ok(period_step(officer, this_month(officer), "soft-close"))
    refused(send(approver, f"period-reopens/{second['id']}/approve", version=1), 409)
    assert this_month(officer)["status"] == "SOFT_CLOSE"


def test_a_voucher_for_a_closed_period_is_refused(officer: Client, approver: Client) -> None:
    row = ok(send(officer, "journal-vouchers", voucher_body(officer)), 201)
    row = ok(send(officer, f"journal-vouchers/{row['id']}/submit", version=row["version"]))
    period = ok(period_step(officer, this_month(officer), "soft-close"))
    period = ok(period_step(officer, period, "request-hard-close"))
    ok(period_step(approver, period, "approve-hard-close"))
    refused(send(approver, f"journal-vouchers/{row['id']}/approve", version=row["version"]), 409, "period_closed")
    assert read(officer, f"journal-vouchers/{row['id']}")["status"] == "PENDING_APPROVAL"


def test_a_year_is_added_whole_and_never_overlaps(officer: Client) -> None:
    [year] = read(officer, "fiscal-years")["items"]
    after = (date.fromisoformat(year["ends_on"]) + timedelta(days=1)).isoformat()
    refused(send(officer, "fiscal-years", {"name": "Overlap", "starts_on": year["starts_on"]}), 409)
    refused(send(officer, "fiscal-years", {"name": year["name"], "starts_on": after}), 409)
    refused(send(officer, "fiscal-years", {"name": "Middle", "starts_on": after[:8] + "02"}), 400)
    added = ok(send(officer, "fiscal-years", {"name": "Next", "starts_on": after}), 201)
    assert [one["number"] for one in added["periods"]] == list(range(1, 14))


# --- Accounts and the trial balance ---------------------------------------------------------------


def test_an_account_is_added_renamed_and_closed_to_entries(officer: Client) -> None:
    body = {"code": "5830", "name": "Audit fees", "account_type": "EXPENSE"}
    refused(send(officer, "accounts", body), 400)
    body["functional_expense_class"] = "MANAGEMENT_AND_GENERAL"
    row = ok(send(officer, "accounts", body), 201)
    assert (row["normal_balance"], row["is_system_control"]) == ("DEBIT", False)
    refused(send(officer, "accounts", body), 409)
    path = f"accounts/{row['id']}"
    refused(send(officer, path, {"code": "5831"}, version=1, method="patch"), 400)
    row = ok(send(officer, path, {"name": "Audit", "is_posting_allowed": False}, version=1, method="patch"))
    assert (row["name"], row["is_posting_allowed"], row["version"]) == ("Audit", False, 2)
    refused(send(officer, path, {"name": "Late"}, version=1, method="patch"), 412)
    under = {**body, "code": "5831", "parent_id": row["id"]}
    assert ok(send(officer, "accounts", under), 201)["parent_id"] == row["id"]
    refused(send(officer, path, {"is_posting_allowed": True}, version=2, method="patch"), 409)
    refused(send(officer, "accounts", {**under, "code": "5832", "parent_id": account(officer, "5810")}), 409)


def test_the_server_says_which_accounts_can_be_opened_or_closed(officer: Client) -> None:
    listed = {row["code"]: row for row in read(officer, "accounts", limit=100)["items"]}
    fixed = {code for code, row in listed.items() if row["posting_refusal"]}
    assert fixed == {*ALWAYS_NEEDED, "5400"}
    for code, status in {"1020-KES": 409, "2010": 409, "5400": 409, "5810": 409, "1095-USD": 409, "5910": 200}.items():
        row = listed[code]
        path, change = f"accounts/{row['id']}", {"is_posting_allowed": not row["is_posting_allowed"]}
        named = ok(send(officer, path, {"name": f"Account {code}"}, version=row["version"], method="patch"))
        assert named["posting_refusal"] == row["posting_refusal"]
        response = send(officer, path, change, version=named["version"], method="patch")
        assert response.status_code == status, response.content


def test_the_trial_balance_adds_up_to_the_day_asked_for(treasury: Treasury, officer: Client, approver: Client) -> None:
    treasury.fund(70_000)
    treasury.record()
    posted(officer, approver)
    found = read(officer, "trial-balance")
    assert found["functional_debit_minor"] == found["functional_credit_minor"] != "0"
    bank = next(row for row in found["rows"] if row["account_code"] == "1020-KES")
    assert (bank["debit_minor"], bank["credit_minor"]) == ("70000", "0")
    before = (date.fromisoformat(this_month(officer)["starts_on"]) - timedelta(days=60)).isoformat()
    assert read(officer, "trial-balance", as_of=before)["rows"] == []


# --- Who may do what ------------------------------------------------------------------------------


READS = ("accounts", "fiscal-years", "journal-vouchers", "journal-batches", "trial-balance")


@pytest.mark.parametrize(
    ("role", "status"),
    [
        (Role.FINANCE_OFFICER, 200),
        (Role.FINANCE_APPROVER, 200),
        (Role.LEADERSHIP_COORDINATOR, 200),
        (Role.US_BOARD_LIAISON, 200),
        (Role.SYSTEM_ADMIN, 403),
        (Role.EVENT_COORDINATOR, 403),
        (Role.SCHOLARSHIP_REVIEWER, 403),
    ],
)
def test_only_treasury_staff_read_the_ledger(treasury: Treasury, role: Role, status: int) -> None:
    client = signed_in(across(role))
    assert {path: client.get(f"/api/v1/finance/{path}").status_code for path in READS} == dict.fromkeys(READS, status)


def test_finance_staff_of_a_committee_read_what_is_theirs_and_nothing_else(
    treasury: Treasury, officer: Client, approver: Client
) -> None:
    mine, other = (register_scope(ScopeType.COMMITTEE, name) for name in ("Meals committee", "Sports committee"))
    seated = new_account("Committee finance")
    grant(seated, Role.FINANCE_OFFICER, ScopeType.COMMITTEE, scope_id=mine.pk, scope_ref=mine.name)
    theirs, others = (posted(officer, approver, committee_id=str(committee.pk)) for committee in (mine, other))
    posted(officer, approver)
    client = signed_in(seated)
    for path, key in (("journal-vouchers", "id"), ("journal-batches", "batch_id")):
        found = read(client, path, committee_id=str(mine.pk))["items"]
        assert [one["id"] for one in found] == [theirs[key]]
        assert read(client, f"{path}/{theirs[key]}")["committee_id"] == str(mine.pk)
        refused(client.get(f"/api/v1/finance/{path}/{others[key]}"), 404)
        refused(client.get(f"/api/v1/finance/{path}", {"committee_id": str(other.pk)}), 403)
    assert {client.get(f"/api/v1/finance/{path}").status_code for path in READS} == {403}
    refused(send(client, "journal-vouchers", voucher_body(officer, committee_id=str(mine.pk))), 403)


def test_a_liaison_reads_and_changes_nothing(treasury: Treasury, officer: Client) -> None:
    liaison = signed_in(across(Role.US_BOARD_LIAISON))
    period = this_month(liaison)
    refused(period_step(liaison, period, "soft-close"), 403)
    refused(send(liaison, "journal-vouchers", voucher_body(liaison)), 403)
    row = ok(send(officer, "journal-vouchers", voucher_body(officer)), 201)
    refused(send(liaison, f"journal-vouchers/{row['id']}/cancel", {"reason": REASON}, version=1), 403)


def test_the_writes_that_matter_most_ask_for_a_fresh_proof(treasury: Treasury) -> None:
    def tired(user: AppUser) -> Client:
        return signed_in(user, step_up=False)

    leader, someone = tired(treasury.keeper), uuid.uuid4()
    for path in (
        "accounts",
        "fiscal-years",
        f"fiscal-periods/{someone}/soft-close",
        f"fiscal-periods/{someone}/request-hard-close",
        f"fiscal-periods/{someone}/approve-hard-close",
        f"fiscal-periods/{someone}/reopen-requests",
        f"period-reopens/{someone}/approve",
        f"journal-vouchers/{someone}/approve",
        f"journal-batches/{someone}/reverse",
    ):
        refused(send(leader, path, {}, version=1), 403, "step_up_required")
