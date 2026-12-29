"""The general ledger as finance staff use it, over the API and as the database role the server runs with."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.finance.domain.rules import local_day
from apps.finance.models import JournalBatch
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import register_scope
from tests.finance.support import REASON, Treasury, across, count
from tests.people import send as send_to
from tests.people import signed_in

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


def posted(officer: Client, approver: Client) -> Any:
    row = ok(send(officer, "journal-vouchers", voucher_body(officer)), 201)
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


def test_only_someone_cleared_for_safeguarding_seals_or_sees_a_sealed_voucher(officer: Client) -> None:
    refused(send(officer, "journal-vouchers", voucher_body(officer, is_safeguarding_sealed=True)), 403)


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
    assert ok(send(officer, path, {"reason": REASON}), 201)["id"] != asked["id"]


def test_money_of_a_pool_or_an_event_is_corrected_where_it_was_recorded(treasury: Treasury, officer: Client) -> None:
    treasury.fund(5_000)
    treasury.record()
    entries = read(officer, "journal-batches")["items"]
    assert {entry["source_kind"] for entry in entries} == {"POOL_DEPOSIT", "EVENT_RECORD"}
    for entry in entries:
        assert entry["reversal_target"] is None
        assert entry["reversal_refusal"]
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


def test_the_trial_balance_adds_up_to_the_day_asked_for(treasury: Treasury, officer: Client, approver: Client) -> None:
    treasury.fund(70_000)
    treasury.record()
    posted(officer, approver)
    found = read(officer, "trial-balance")
    assert found["functional_debit_minor"] == found["functional_credit_minor"] > 0
    bank = next(row for row in found["rows"] if row["account_code"] == "1020-KES")
    assert (bank["debit_minor"], bank["credit_minor"]) == (70_000, 0)
    assert found["has_sealed_entries"] is False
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
