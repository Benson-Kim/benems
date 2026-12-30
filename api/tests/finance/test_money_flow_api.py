"""The finance pages as staff use them, over the API and as the database role the server runs with."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db.models import Model
from django.test import Client
from django.utils import timezone

from apps.finance.models import EventBudgetLine, FundMovement, FundPool, FundPoolWithdrawal, MissionAllocation
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.money import Currency
from apps.platform.models import AuditEvent, IdempotencyRecord
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import SensitiveRead, register_sensitive_read_guard
from tests.conftest import choose, grant
from tests.finance.support import (
    Treasury,
    a_student,
    across,
    balance_matches,
    count,
    fresh,
    new_event,
    new_student,
    on_event,
    yesterday,
)
from tests.people import send as send_to
from tests.people import signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
NEED = {"kind": "NEED", "need_label": "Sanitary supplies", "recipient_count": 120}
SUPPLIES = {
    "recipient": NEED,
    "support_kind": "SUPPORT",
    "description": "One term of supplies",
    "currency": "KES",
    "amount_minor": 60_000,
}


def send(client: Client, path: str, body: object | None = None, **extra: Any) -> Any:
    return send_to(client, f"/api/v1/finance/{path}", body, **extra)


def read(client: Client, path: str, **query: Any) -> Any:
    response = client.get(f"/api/v1/finance/{path}", query)
    assert response.status_code == 200, response.content
    return response.json()


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.content
    return response.json() if response.content else None


def draft(treasury: Treasury, client: Client, **extra: object) -> Any:
    return send(client, f"events/{treasury.event.pk}/allocations", {**SUPPLIES, **extra})


def test_money_goes_from_a_deposit_to_a_paid_allocation(treasury: Treasury) -> None:
    keeper, drafter, approver = map(signed_in, (treasury.keeper, treasury.drafter, treasury.approver))
    pool = ok(send(keeper, "pools", {"code": " trip-27 ", "name": "Trips", "currency": "KES"}), 201)
    assert (pool["code"], pool["balance_minor"]) == ("TRIP-27", 0)
    pool = ok(send(keeper, f"pools/{pool['id']}/deposits", {"amount_minor": 100_000, "reference": "Slip"}), 201)
    assert (pool["balance_minor"], pool["version"]) == (100_000, 2)

    row = ok(draft(treasury, drafter), 201)
    assert row["status"] == "DRAFT"
    assert [person["id"] for person in row["drafted_by"]] == [str(treasury.drafter.pk)]
    path = f"allocations/{row['id']}"
    row = ok(send(approver, f"{path}/approve", version=row["version"]))
    assert row["approval"]["by"]["name"] == treasury.approver.display_name
    body = {"fund_pool_id": pool["id"], "reference": "TT-9"}
    response = send(keeper, f"{path}/disburse", body, version=row["version"])
    row = ok(response)
    assert response["ETag"] == f'"{row["version"]}"'
    assert (row["status"], row["payment"]["reference"]) == ("DISBURSED", "TT-9")

    assert read(keeper, "pools", archived=False)["items"][-1]["balance_minor"] in {0, 40_000}
    [debit, deposit] = read(keeper, f"pools/{pool['id']}/movements")["items"]
    assert (debit["kind"], debit["delta_minor"], debit["allocation_id"]) == (
        "POOL_ALLOCATION_DEBIT",
        -60_000,
        row["id"],
    )
    assert deposit["kind"] == "POOL_DEPOSIT"
    [paid] = read(drafter, f"events/{treasury.event.pk}/movements")["items"]
    assert (paid["kind"], paid["delta_minor"], paid["allocation_id"]) == ("ALLOCATION_DISBURSEMENT", 60_000, row["id"])
    assert not {"fund_pool_id", "transfer_group_id"} & paid.keys()
    assert pool["id"] not in str(read(drafter, f"events/{treasury.event.pk}/allocations"))


def test_a_withdrawal_takes_three_people(treasury: Treasury) -> None:
    keeper, second, third = map(signed_in, (treasury.keeper, treasury.second, treasury.third))
    treasury.fund(100_000)
    body = {"amount_minor": 30_000, "purpose": "Bank charges", "reference": "WD-1"}
    asked = ok(send(keeper, f"pools/{treasury.pool.pk}/withdrawals", body), 201)
    path = f"pool-withdrawals/{asked['id']}"
    for client, step in ((keeper, "approve"), (third, "execute")):
        assert send(client, f"{path}/{step}", version=1).status_code in {403, 409}
    granted = ok(send(second, f"{path}/approve", {"note": "Checked"}, version=1))
    for client in (keeper, second):
        assert send(client, f"{path}/execute", version=granted["version"]).status_code == 403
    done = ok(send(third, f"{path}/execute", version=granted["version"]))
    assert (done["status"], done["executed_by"]["id"]) == ("EXECUTED", str(treasury.third.pk))
    assert send(second, f"{path}/reject", {"note": "Too late"}, version=done["version"]).status_code == 409
    assert fresh(treasury.pool).balance_minor == 70_000
    [listed] = read(keeper, f"pools/{treasury.pool.pk}/withdrawals")["items"]
    assert listed == done


def test_a_rejected_withdrawal_is_settled_for_good(treasury: Treasury) -> None:
    treasury.fund(100_000)
    row = treasury.granted()
    client = signed_in(treasury.second)
    assert send(client, f"pool-withdrawals/{row.pk}/reject", {"note": ""}, version=row.version).status_code == 400
    done = ok(send(client, f"pool-withdrawals/{row.pk}/reject", {"note": "Not needed"}, version=row.version))
    assert (done["status"], done["decision_note"]) == ("REJECTED", "Not needed")
    third = signed_in(treasury.third)
    assert send(third, f"pool-withdrawals/{row.pk}/execute", version=done["version"]).status_code == 409


@pytest.mark.usefixtures("production_database")
def test_a_pool_closes_only_when_it_is_empty_and_settled(treasury: Treasury) -> None:
    keeper, path = signed_in(treasury.keeper), f"pools/{treasury.pool.pk}"
    treasury.fund(50_000)
    version = fresh(treasury.pool).version
    assert send(keeper, f"{path}/archive", {"reason": "Not used"}, version=version).status_code == 409
    waiting = treasury.granted(50_000)
    treasury.execute(waiting)
    pending = treasury.asked(10)
    version = fresh(treasury.pool).version
    assert send(keeper, f"{path}/archive", {"reason": "Not used"}, version=version).status_code == 409
    ok(send(signed_in(treasury.second), f"pool-withdrawals/{pending.pk}/reject", {"note": "Closing"}, version=1))
    closed = ok(send(keeper, f"{path}/archive", {"reason": "Not used"}, version=version))
    assert closed["archive_reason"] == "Not used"
    assert send(keeper, f"{path}/deposits", {"amount_minor": 1}).status_code == 409
    assert send(keeper, f"{path}/withdrawals", {"amount_minor": 1, "purpose": "No"}).status_code == 409
    assert [row["id"] for row in read(keeper, "pools", archived=True)["items"]] == [closed["id"]]
    ok(send(keeper, f"{path}/restore", version=closed["version"]))
    renamed = ok(send(keeper, path, {"name": "Reopened"}, version=closed["version"] + 1, method="patch"))
    assert renamed["name"] == "Reopened"
    assert send(keeper, path, {"currency": "USD"}, version=renamed["version"], method="patch").status_code == 400
    assert send(keeper, "pools", {"code": renamed["code"], "name": "Twin", "currency": "KES"}).status_code == 409


def test_a_budget_line_and_what_is_charged_to_it(treasury: Treasury) -> None:
    client, event = signed_in(treasury.budgeter), f"events/{treasury.event.pk}"
    body = {"category": "MEALS", "description": "Lunch", "currency": "KES", "planned_minor": 500}
    line = ok(send(client, f"{event}/budget-lines", body), 201)
    path = f"budget-lines/{line['id']}"
    assert send(client, path, {"currency": "USD"}, version=1, method="patch").status_code == 400
    line = ok(send(client, path, {"planned_minor": 900}, version=1, method="patch"))
    assert send(client, path, {"planned_minor": 1}, version=1, method="patch").status_code == 412

    payment = {
        "kind": "EXPENSE",
        "description": "Bread",
        "counterparty": "Synthetic Bakery",
        "reference": "INV-7",
        "currency": "KES",
        "amount_minor": 300,
        "occurred_on": yesterday().isoformat(),
        "budget_line_id": line["id"],
    }
    record = ok(send(client, f"{event}/records", payment), 201)
    assert send(client, f"{event}/records", {**payment, "reference": " inv-7 "}).status_code == 409
    assert send(client, f"{event}/records", {**payment, "reference": "X", "kind": "INCOME"}).status_code == 400
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    assert send(client, f"{event}/records", {**payment, "reference": "X", "occurred_on": tomorrow}).status_code == 400
    assert send(client, f"{path}/archive", {"reason": "Not used"}, version=line["version"]).status_code == 409

    archived = ok(send(client, f"records/{record['id']}/archive", {"reason": "Entered twice"}, version=1))
    line = ok(send(client, f"{path}/archive", {"reason": "Not used"}, version=line["version"]))
    assert send(client, f"records/{record['id']}/restore", version=archived["version"]).status_code == 409
    admin = signed_in(across(Role.SYSTEM_ADMIN))
    assert send(client, path, version=line["version"], method="delete").status_code == 403
    assert send(admin, path, version=line["version"], method="delete").status_code == 409
    spare = treasury.line()
    assert send(admin, f"budget-lines/{spare.pk}", version=1, method="delete").status_code == 409
    ok(send(client, f"budget-lines/{spare.pk}/archive", {"reason": "Not used"}, version=1))
    ok(send(admin, f"budget-lines/{spare.pk}", version=2, method="delete"), 204)
    assert count(EventBudgetLine, pk=spare.pk) == 0


def test_a_line_in_another_currency_needs_the_currency_and_the_amount(treasury: Treasury) -> None:
    dollars = treasury.line(currency=Currency.USD)
    record = treasury.record()
    client, path = signed_in(treasury.budgeter), f"records/{record.pk}"
    move = {"budget_line_id": str(dollars.pk)}
    refused = send(client, path, move, version=1, method="patch")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "currency_mismatch")
    assert send(client, path, {**move, "currency": "USD"}, version=1, method="patch").status_code == 400
    moved = ok(send(client, path, {**move, "currency": "USD", "amount_minor": 150}, version=1, method="patch"))
    assert (moved["currency"], moved["amount_minor"], moved["budget_line_id"]) == ("USD", 150, str(dollars.pk))
    free = ok(send(client, path, {"budget_line_id": None}, version=2, method="patch"))
    assert free["budget_line_id"] is None

    allocation = treasury.draft()
    drafter, path = signed_in(treasury.drafter), f"allocations/{allocation.pk}"
    assert send(drafter, path, move, version=1, method="patch").json()["error"]["code"] == "currency_mismatch"
    ok(send(drafter, path, {**move, "currency": "USD", "amount_minor": 90}, version=1, method="patch"))


@pytest.mark.usefixtures("production_database")
def test_a_line_of_another_event_is_not_found(treasury: Treasury) -> None:
    elsewhere = treasury.line(event=new_event())
    record = treasury.record()
    body = {"budget_line_id": str(elsewhere.pk)}
    client = signed_in(treasury.budgeter)
    assert send(client, f"records/{record.pk}", body, version=1, method="patch").status_code == 404
    assert (
        send(client, f"budget-lines/{elsewhere.pk}", {"planned_minor": 1}, version=1, method="patch").status_code == 404
    )


def test_an_approved_allocation_changes_only_after_its_approval_is_withdrawn(treasury: Treasury) -> None:
    row = treasury.approved()
    drafter, approver = signed_in(treasury.drafter), signed_in(treasury.approver)
    path = f"allocations/{row.pk}"
    assert send(drafter, path, {"amount_minor": 1}, version=row.version, method="patch").status_code == 409
    assert send(drafter, f"{path}/archive", {"reason": "Not needed"}, version=row.version).status_code == 409
    back = ok(send(approver, f"{path}/withdraw-approval", {"reason": "Wrong amount"}, version=row.version))
    assert (back["status"], back["approval"], back["withdrawn_approval"]["reason"]) == ("DRAFT", None, "Wrong amount")
    changed = ok(send(drafter, path, {"amount_minor": 50_000}, version=back["version"], method="patch"))
    again = ok(send(approver, f"{path}/approve", version=changed["version"]))
    assert (again["withdrawn_approval"], again["amount_minor"]) == (None, 50_000)


def test_whoever_changes_an_allocation_becomes_a_drafter(treasury: Treasury) -> None:
    row = treasury.draft()
    approver, path = signed_in(treasury.approver), f"allocations/{row.pk}"
    same = ok(send(approver, path, {"amount_minor": row.amount_minor}, version=1, method="patch"))
    assert (same["version"], len(same["drafted_by"])) == (1, 1)
    changed = ok(send(approver, path, {"description": "Two terms"}, version=1, method="patch"))
    assert [p["id"] for p in changed["drafted_by"]] == [str(treasury.drafter.pk), str(treasury.approver.pk)]
    assert send(approver, f"{path}/approve", version=2).status_code == 403


def test_changing_the_recipient_needs_a_new_description(treasury: Treasury) -> None:
    student = new_student()
    row = treasury.draft(a_student(student), description="Fees for Zawadi")
    client, path = signed_in(treasury.drafter), f"allocations/{row.pk}"
    unchanged = send(client, path, {"description": "Fees for Zawadi"}, version=1, method="patch")
    assert ok(unchanged)["version"] == 1
    assert send(client, path, {"recipient": NEED}, version=1, method="patch").status_code == 400
    moved = ok(send(client, path, {"recipient": NEED, "description": "Books"}, version=1, method="patch"))
    assert (moved["recipient"]["name"], moved["recipient"]["beneficiary_id"]) == ("Sanitary supplies", None)
    assert fresh(row).description == "Books"


def test_one_student_has_one_active_allocation_of_a_kind(treasury: Treasury) -> None:
    student = new_student("Zawadi Example")
    client = signed_in(treasury.drafter)
    recipient = {"kind": "BENEFICIARY", "beneficiary_id": str(student.pk)}
    first = ok(draft(treasury, client, recipient=recipient), 201)
    assert (first["recipient"]["name"], first["recipient"]["code"]) == ("Zawadi Example", student.kh_code)
    assert draft(treasury, client, recipient=recipient).json()["error"]["code"] == "duplicate_allocation"
    ok(draft(treasury, client, recipient=recipient, support_kind="SCHOLARSHIP"), 201)
    gone = ok(send(client, f"allocations/{first['id']}/archive", {"reason": "Entered twice"}, version=1))
    assert gone["archive_reason"] == "Entered twice"
    ok(draft(treasury, client, recipient=recipient), 201)
    assert (
        send(client, f"allocations/{first['id']}/restore", version=2).json()["error"]["code"] == "duplicate_allocation"
    )
    admin = signed_in(across(Role.SYSTEM_ADMIN))
    assert send(client, f"allocations/{first['id']}", version=2, method="delete").status_code == 403
    ok(send(admin, f"allocations/{first['id']}", version=2, method="delete"), 204)
    assert count(MissionAllocation, pk=first["id"]) == 0


def test_only_a_draft_is_ever_deleted(treasury: Treasury) -> None:
    row = treasury.paid()
    admin = signed_in(across(Role.SYSTEM_ADMIN))
    assert send(admin, f"allocations/{row.pk}", version=row.version, method="delete").status_code == 409
    assert send(admin, f"allocations/{treasury.draft().pk}", version=1, method="delete").status_code == 409


def test_a_retry_writes_once_and_keeps_no_personal_text(treasury: Treasury) -> None:
    student = new_student("Zawadi Example")
    client, key = signed_in(treasury.drafter), uuid.uuid4().hex
    body = {
        "recipient": {"kind": "BENEFICIARY", "beneficiary_id": str(student.pk)},
        "support_kind": "SUPPORT",
        "description": "Fees for Zawadi",
        "currency": "KES",
        "amount_minor": 60_000,
    }
    path = f"events/{treasury.event.pk}/allocations"
    first, again = (send(client, path, body, key=key) for _ in range(2))
    assert (first.status_code, again.status_code) == (201, 201)
    assert again["Idempotent-Replayed"] == "true"
    assert again.json() == first.json()
    assert count(MissionAllocation) == 1
    with rls_transaction(SYSTEM_CONTEXT):
        kept = IdempotencyRecord.objects.get(key=key)
        assert kept.response_body == {"id": first.json()["id"]}
        assert "Zawadi" not in str(list(AuditEvent.objects.values_list("metadata", flat=True)))

    keeper, key = signed_in(treasury.keeper), uuid.uuid4().hex
    for _ in range(2):
        ok(send(keeper, f"pools/{treasury.pool.pk}/deposits", {"amount_minor": 500}, key=key), 201)
    assert fresh(treasury.pool).balance_minor == 500
    assert count(FundMovement) == 1


def test_a_retry_is_refused_once_the_person_has_lost_access(treasury: Treasury) -> None:
    client, key = signed_in(treasury.budgeter), uuid.uuid4().hex
    body = {"category": "MEALS", "description": "Lunch", "currency": "KES", "planned_minor": 500}
    path = f"events/{treasury.event.pk}/budget-lines"
    ok(send(client, path, body, key=key), 201)
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=treasury.budgeter).update(revoked_at=timezone.now())
    refused = send(client, path, body, key=key)
    assert (refused.status_code, refused.json()["error"]["code"]) == (400, "active_compartment_required")


def _writes(treasury: Treasury) -> list[tuple[AppUser, str, str, object, int | None]]:
    draft_row, approved = treasury.draft(), treasury.approved()
    asked, line = treasury.asked(), treasury.line()
    pool = f"pools/{treasury.pool.pk}"
    admin = across(Role.SYSTEM_ADMIN)
    pay = {"fund_pool_id": str(treasury.pool.pk)}
    return [
        (treasury.keeper, "post", "pools", {"code": "NEW", "name": "New", "currency": "KES"}, None),
        (treasury.keeper, "patch", pool, {"name": "New"}, 1),
        (treasury.keeper, "post", f"{pool}/archive", {"reason": "Not used"}, 1),
        (treasury.keeper, "post", f"{pool}/restore", {}, 1),
        (treasury.keeper, "post", f"{pool}/deposits", {"amount_minor": 1}, None),
        (treasury.keeper, "post", f"{pool}/withdrawals", {"amount_minor": 1, "purpose": "Fees"}, None),
        (treasury.second, "post", f"pool-withdrawals/{asked.pk}/approve", {}, 1),
        (treasury.second, "post", f"pool-withdrawals/{asked.pk}/reject", {"note": "No need"}, 1),
        (treasury.third, "post", f"pool-withdrawals/{asked.pk}/execute", {}, 1),
        (treasury.budgeter, "patch", f"budget-lines/{line.pk}", {"planned_minor": 1}, 1),
        (admin, "delete", f"budget-lines/{line.pk}", None, 1),
        (treasury.approver, "post", f"allocations/{draft_row.pk}/approve", {}, 1),
        (treasury.approver, "post", f"allocations/{approved.pk}/withdraw-approval", {"reason": "Wrong"}, 2),
        (treasury.keeper, "post", f"allocations/{approved.pk}/disburse", pay, 2),
        (admin, "delete", f"allocations/{draft_row.pk}", None, 1),
    ]


def test_moving_money_and_deleting_for_good_need_a_second_factor(treasury: Treasury) -> None:
    clients: dict[uuid.UUID, Client] = {}
    for user, method, path, body, version in _writes(treasury):
        client = clients.setdefault(user.pk, signed_in(user, step_up=False))
        response = send(client, path, body, version=version, method=method)
        assert (response.status_code, response.json()["error"]["code"]) == (403, "step_up_required"), path


def test_a_change_needs_the_version_it_is_made_from(treasury: Treasury) -> None:
    for user, method, path, body, version in _writes(treasury):
        if version is not None:
            assert send(signed_in(user), path, body, method=method).status_code == 428, path


def test_event_staff_never_open_the_pools(treasury: Treasury) -> None:
    pool = treasury.pool.pk
    local_leader = on_event(Role.LEADERSHIP_COORDINATOR, treasury.event)
    row = treasury.approved()
    treasury.fund(row.amount_minor)
    for user in (treasury.drafter, treasury.budgeter, local_leader):
        client = signed_in(user)
        for path in ("pools", f"pools/{pool}/movements", f"pools/{pool}/withdrawals"):
            assert client.get(f"/api/v1/finance/{path}").status_code == 403, (user, path)
        body = {"fund_pool_id": str(pool)}
        assert send(client, f"allocations/{row.pk}/disburse", body, version=row.version).status_code == 403
        assert send(client, f"pools/{pool}/deposits", {"amount_minor": 1}).status_code == 403
    assert count(FundPool, balance_minor=row.amount_minor) == 1


@pytest.mark.usefixtures("production_database")
def test_another_events_finances_are_out_of_reach(treasury: Treasury) -> None:
    line, record, row = treasury.line(), treasury.record(), treasury.draft()
    outsider = signed_in(on_event(Role.MISSION_COORDINATOR, new_event()))
    for part in ("budget-lines", "records", "allocations", "movements"):
        assert outsider.get(f"/api/v1/finance/events/{treasury.event.pk}/{part}").status_code == 403
    tries = [
        ("patch", f"budget-lines/{line.pk}", {"planned_minor": 1}),
        ("post", f"records/{record.pk}/archive", {"reason": "Not mine"}),
        ("patch", f"allocations/{row.pk}", {"amount_minor": 1}),
        ("post", f"allocations/{row.pk}/approve", {}),
    ]
    for method, path, body in tries:
        assert send(outsider, path, body, version=1, method=method).status_code == 404, path


def test_a_second_grant_opens_nothing_until_it_is_chosen_and_never_pays_for_oneself(treasury: Treasury) -> None:
    row = treasury.approved()
    treasury.fund(row.amount_minor)
    with rls_transaction(SYSTEM_CONTEXT):
        on_the_event = RoleGrant.objects.get(user=treasury.drafter)
    client = signed_in(treasury.drafter)
    leading = grant(treasury.drafter, Role.LEADERSHIP_COORDINATOR)
    pools, budget = "/api/v1/finance/pools", f"/api/v1/finance/events/{treasury.event.pk}/allocations"
    unchosen = client.get(pools)
    assert (unchosen.status_code, unchosen.json()["error"]["code"]) == (400, "active_compartment_required")

    choose(client, on_the_event)
    assert (client.get(pools).status_code, client.get(budget).status_code) == (403, 200)
    choose(client, leading)
    assert (client.get(pools).status_code, client.get(budget).status_code) == (200, 200)
    body = {"fund_pool_id": treasury.pool.pk, "reference": "TT-1"}
    assert send(client, f"allocations/{row.pk}/disburse", body, version=row.version).status_code == 403
    assert fresh(row).status == "APPROVED"


def two_ways_in(person: AppUser) -> tuple[Client, Client]:
    """The person under the grant they have, and under a second one that also lets them write."""
    with rls_transaction(SYSTEM_CONTEXT):
        first = RoleGrant.objects.get(user=person)
    second = grant(person, Role.SYSTEM_ADMIN)
    return choose(signed_in(person), first), choose(signed_in(person), second)


def refusal(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def test_a_payment_repeated_under_another_grant_pays_once(treasury: Treasury) -> None:
    row, asked = treasury.approved(), treasury.granted()
    treasury.fund(row.amount_minor + asked.amount_minor + 1)
    one, other = two_ways_in(treasury.third)
    key = uuid.uuid4().hex
    payments = [
        (f"allocations/{row.pk}/disburse", {"fund_pool_id": treasury.pool.pk, "reference": "TT-1"}, row.version),
        (f"pool-withdrawals/{asked.pk}/execute", {}, asked.version),
    ]
    for path, body, version in payments:
        ok(send(one, path, body, version=version, key=key))
        assert refusal(send(other, path, body, version=version, key=key)) == (409, "idempotency_conflict"), path
    assert balance_matches(treasury.pool) == 1


def test_an_entry_repeated_under_another_grant_is_recorded_once(treasury: Treasury) -> None:
    pool, event = f"pools/{treasury.pool.pk}", f"events/{treasury.event.pk}"
    line = {"category": "MEALS", "description": "Lunch", "currency": "KES", "planned_minor": 500}
    entries: list[tuple[AppUser, str, dict[str, Any], type[Model]]] = [
        (treasury.keeper, f"{pool}/deposits", {"amount_minor": 500}, FundMovement),
        (treasury.second, f"{pool}/withdrawals", {"amount_minor": 1, "purpose": "Fees"}, FundPoolWithdrawal),
        (treasury.budgeter, f"{event}/budget-lines", line, EventBudgetLine),
        (treasury.drafter, f"{event}/allocations", SUPPLIES, MissionAllocation),
    ]
    for person, path, body, model in entries:
        one, other = two_ways_in(person)
        key = uuid.uuid4().hex
        ok(send(one, path, body, key=key), 201)
        assert refusal(send(other, path, body, key=key)) == (409, "idempotency_conflict"), path
        assert count(model) == 1, path
        # Only the used key stands in the way: the second grant may make the same entry.
        ok(send(other, path, body, key=uuid.uuid4().hex), 201)
        assert count(model) == 2, path
    assert balance_matches(treasury.pool) == 1_000


def test_long_lists_come_in_pages(treasury: Treasury) -> None:
    made = [str(treasury.record(occurred_on=yesterday() - timedelta(days=n % 2)).pk) for n in range(5)]
    client, path = signed_in(treasury.budgeter), f"events/{treasury.event.pk}/records"
    seen: list[str] = []
    cursor: dict[str, str] = {}
    while True:
        page = read(client, path, limit=2, **cursor)
        seen += [row["id"] for row in page["items"]]
        if page["next_cursor"] is None:
            break
        cursor = {"cursor": page["next_cursor"]}
    assert sorted(seen) == sorted(made)
    assert len(seen) == len(set(seen))
    assert client.get(f"/api/v1/finance/events/{uuid.uuid4()}/records").status_code == 403


def test_every_list_counts_towards_the_reading_limit(treasury: Treasury) -> None:
    treasury.fund(200_000)
    treasury.asked()
    treasury.line()
    treasury.record()
    treasury.returned(treasury.spend(1_000), 500)
    seen: list[SensitiveRead] = []
    previous = register_sensitive_read_guard(seen.append)
    try:
        keeper, event, pool = signed_in(treasury.keeper), f"events/{treasury.event.pk}", f"pools/{treasury.pool.pk}"
        paths = [
            "pools",
            f"{pool}/movements",
            f"{pool}/withdrawals",
            f"{pool}/refunds",
            *(f"{event}/{part}" for part in ("budget-lines", "records", "allocations", "movements")),
        ]
        for path in paths:
            ids = {row["id"] for row in read(keeper, path)["items"]}
            assert ids, path
            assert set(seen[-1].record_ids) == ids, path
    finally:
        register_sensitive_read_guard(previous)
    assert {read.resource_type for read in seen} == {
        "fund_pool",
        "fund_movement",
        "fund_pool_withdrawal",
        "fund_pool_refund",
        "event_budget_line",
        "financial_record",
        "mission_allocation",
    }


def test_the_log_says_what_an_amount_was_before_it_changed(treasury: Treasury) -> None:
    budgeter, drafter = signed_in(treasury.budgeter), signed_in(treasury.drafter)
    line, record, draft = treasury.line(), treasury.record(), treasury.draft()
    ok(send(budgeter, f"budget-lines/{line.pk}", {"planned_minor": 700_000}, version=1, method="patch"))
    ok(send(budgeter, f"records/{record.pk}", {"amount_minor": 90_000}, version=1, method="patch"))
    ok(send(budgeter, f"records/{record.pk}", {"description": "Hall hire"}, version=2, method="patch"))
    ok(send(drafter, f"allocations/{draft.pk}", {"amount_minor": 65_000}, version=1, method="patch"))
    with rls_transaction(SYSTEM_CONTEXT):
        logged = {
            (event.action, event.metadata.get("amount_minor_before"), event.metadata.get("amount_minor"))
            for event in AuditEvent.objects.filter(resource_id__in=[str(row.pk) for row in (line, record, draft)])
        }
    assert logged == {
        ("finance.budget_line.create", None, 500_000),
        ("finance.budget_line.update", 500_000, 700_000),
        ("finance.record.create", None, 20_000),
        ("finance.record.update", 20_000, 90_000),
        ("finance.record.update", None, None),
        ("finance.allocation.create", None, 60_000),
        ("finance.allocation.edit", 60_000, 65_000),
    }
