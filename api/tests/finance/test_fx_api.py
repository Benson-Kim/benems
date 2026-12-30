"""Exchange rates, wires and lots as treasury staff use them over the API."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.finance.domain.fx import FX_RATE_SCALE, MAX_FX_RATE_SCALED
from apps.finance.domain.rules import local_day
from apps.finance.models import FundPool, FXConversionTransfer, FXRateQuote
from apps.identity.domain.roles import Role
from apps.platform.domain.money import Currency
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import Treasury, across, balance_matches, count, new_pool
from tests.people import send as send_to
from tests.people import signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
RATE = 129 * FX_RATE_SCALE + FX_RATE_SCALE // 2


def send(client: Client, path: str, body: object | None = None, **extra: Any) -> Any:
    return send_to(client, f"/api/v1/finance/{path}", body, **extra)


def read(client: Client, path: str, **query: Any) -> Any:
    response = client.get(f"/api/v1/finance/{path}", query)
    assert response.status_code == 200, response.content
    return response.json()


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.content
    return response.json()


def refused(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.content
    assert response.json()["error"]["code"] == code, response.content


def rate(**extra: Any) -> dict[str, Any]:
    return {
        "base_currency": "USD",
        "quote_currency": "KES",
        "rate_scaled": RATE,
        "effective_date": local_day(timezone.now()).isoformat(),
        "quote_source": "Central bank",
        **extra,
    }


@pytest.fixture
def dollars(treasury: Treasury) -> FundPool:
    pool = new_pool(treasury.keeper, Currency.USD)
    treasury.fund(1_000_000, pool)
    return pool


def test_a_wire_goes_from_a_rate_to_a_payment_that_shows_its_cost(treasury: Treasury, dollars: FundPool) -> None:
    keeper, second, third = (signed_in(person) for person in (treasury.keeper, treasury.second, treasury.third))
    quote = ok(send(keeper, "fx-quotes", rate()), 201)
    assert (quote["needs_approval"], quote["is_in_use"], quote["is_current"]) == (True, False, True)
    assert read(keeper, "fx-quotes", in_use="true")["items"] == []
    wire = {
        "source_pool_id": str(dollars.pk),
        "dest_pool_id": str(treasury.pool.pk),
        "rate_quote_id": quote["id"],
        "source_debited_minor": 1_000,
        "reference": "SWIFT 77",
    }
    refused(send(keeper, "fx-transfers", wire), 409, "exchange_rate_not_approved")
    refused(send(keeper, f"fx-quotes/{quote['id']}/approve", version=1), 403, "permission_denied")
    quote = ok(send(second, f"fx-quotes/{quote['id']}/approve", version=1))
    assert (quote["is_in_use"], quote["version"]) == (True, 2)
    assert (quote["in_use_rate_scaled"], quote["reviewed_rate_scaled"]) == (RATE, RATE)
    assert [row["id"] for row in read(keeper, "fx-quotes", in_use="true", base_currency="USD")["items"]] == [
        quote["id"]
    ]
    assert read(keeper, "fx-quotes", base_currency="EUR")["items"] == []

    row = ok(send(keeper, "fx-transfers", wire), 201)
    assert (row["status"], row["settled_dest_minor"], row["source_pool_code"]) == ("INITIATED", 129_500, dollars.code)
    assert row["rate_effective_date"] == quote["effective_date"]
    path = f"fx-transfers/{row['id']}"
    refused(send(keeper, f"{path}/approve", version=1), 403, "permission_denied")
    ok(send(second, f"{path}/approve", version=1))
    refused(send(keeper, f"{path}/settle", version=2), 403, "permission_denied")
    refused(send(third, f"{path}/settle", version=1), 412, "precondition_failed")
    done = ok(send(third, f"{path}/settle", version=2))
    assert (done["status"], done["journal_batch_id"] is not None) == ("SETTLED", True)
    assert read(keeper, "fx-transfers")["items"] == [done]
    assert balance_matches(treasury.pool) == 129_500

    treasury.pay(treasury.approved(amount=60_000))
    pool = f"pools/{treasury.pool.pk}"
    [lot] = read(keeper, f"{pool}/fx-lots")["items"]
    assert (lot["origin_currency"], lot["acquired_origin_basis_minor"], lot["remaining_lot_minor"]) == (
        "USD",
        1_000,
        69_500,
    )
    paid, brought = read(keeper, f"{pool}/movements")["items"]
    assert paid["cost_basis"] == [{"origin_currency": "USD", "origin_basis_minor": 463, "functional_kes_minor": 60_000}]
    assert (brought["kind"], brought["fx_transfer_id"], brought["cost_basis"]) == ("FX_TRANSFER_IN", row["id"], [])

    treasury.pay(treasury.approved(amount=69_500))
    assert read(keeper, f"{pool}/fx-lots")["items"] == []
    assert len(read(keeper, f"{pool}/fx-lots", spent="true")["items"]) == 1


def test_a_waiting_rate_is_turned_down_with_a_reason_and_stays_out_of_use(treasury: Treasury) -> None:
    keeper, second = signed_in(treasury.keeper), signed_in(treasury.second)
    mistaken = ok(send(keeper, "fx-quotes", rate()), 201)
    assert (mistaken["rejected_by"], mistaken["rejected_at"], mistaken["rejection_reason"]) == (None, None, "")
    path = f"fx-quotes/{mistaken['id']}"
    for reason in ({}, {"reason": " "}):
        assert send(second, f"{path}/reject", reason, version=1).status_code == 400
    refused(send(second, f"{path}/reject", {"reason": "Wrong day"}, version=2), 412, "precondition_failed")
    gone = ok(send(second, f"{path}/reject", {"reason": "Wrong day"}, version=1))
    assert (gone["is_in_use"], gone["rejection_reason"], gone["version"]) == (False, "Wrong day", 2)
    assert gone["rejected_by"]["id"] == str(treasury.second.pk)
    for step, body in (("approve", {}), ("reject", {"reason": "Again"})):
        refused(send(second, f"{path}/{step}", body, version=2), 409, "invalid_transition")

    mine = ok(send(keeper, "fx-quotes", rate()), 201)
    ok(send(keeper, f"fx-quotes/{mine['id']}/reject", {"reason": "Typed twice"}, version=1))
    used = treasury.quote(Currency.USD, Currency.KES, RATE)
    refused(
        send(second, f"fx-quotes/{used.pk}/reject", {"reason": "Late"}, version=used.version), 409, "invalid_transition"
    )
    assert [row["id"] for row in read(keeper, "fx-quotes", in_use="true")["items"]] == [str(used.pk)]
    with rls_transaction(SYSTEM_CONTEXT):
        turned_down = AuditEvent.objects.filter(action="finance.fxQuote.reject").values_list("resource_id", "actor_id")
        assert set(turned_down) == {(mistaken["id"], treasury.second.pk), (mine["id"], treasury.keeper.pk)}


def test_only_the_latest_rate_of_a_pair_is_in_use(treasury: Treasury) -> None:
    today = local_day(timezone.now())
    treasury.quote(Currency.USD, Currency.KES, RATE, day=today - timedelta(days=1))
    treasury.quote(Currency.USD, Currency.KES, RATE + 1, day=today)
    treasury.quote(Currency.USD, Currency.KES, 2 * RATE, day=today, approved=False)
    treasury.quote(Currency.EUR, Currency.KES, RATE, day=today, approved=False)
    rows = {
        (row["base_currency"], row["rate_scaled"]): row
        for row in read(signed_in(treasury.keeper), "fx-quotes")["items"]
    }
    assert {key for key, row in rows.items() if row["is_in_use"]} == {("USD", RATE + 1)}
    assert {
        (row["in_use_rate_scaled"], row["reviewed_rate_scaled"]) for key, row in rows.items() if key[0] == "USD"
    } == {(RATE + 1, RATE)}
    assert rows["EUR", RATE]["in_use_rate_scaled"] is None
    in_use = read(signed_in(treasury.keeper), "fx-quotes", in_use="true")["items"]
    assert [row["rate_scaled"] for row in in_use] == [RATE + 1]


def test_a_rate_or_wire_that_changed_meanwhile_is_left_alone(treasury: Treasury, dollars: FundPool) -> None:
    second = signed_in(treasury.second)
    waiting = treasury.quote(Currency.USD, Currency.KES, RATE, approved=False)
    refused(send(second, f"fx-quotes/{waiting.pk}/approve", version=2), 412, "precondition_failed")
    row = treasury.started(dollars, treasury.pool, treasury.quote(Currency.USD, Currency.KES, RATE), 1_000)
    path = f"fx-transfers/{row.pk}"
    refused(send(second, f"{path}/approve", version=2), 412, "precondition_failed")
    refused(send(second, f"{path}/cancel", {"reason": "Not needed"}, version=2), 412, "precondition_failed")


def test_a_wire_tells_that_its_rate_was_corrected(treasury: Treasury, dollars: FundPool) -> None:
    row = treasury.started(dollars, treasury.pool, treasury.quote(Currency.USD, Currency.KES, RATE), 1_000)
    client, path = signed_in(treasury.second), f"fx-transfers/{row.pk}"
    [shown] = read(client, "fx-transfers")["items"]
    assert (shown["corrected_rate_scaled"], shown["corrected_functional_rate_scaled"]) == (None, None)
    treasury.quote(Currency.USD, Currency.KES, RATE + 1)
    [shown] = read(client, "fx-transfers")["items"]
    assert (shown["corrected_rate_scaled"], shown["rate_scaled"]) == (RATE + 1, RATE)
    refused(send(client, f"{path}/approve", version=1), 409, "exchange_rate_corrected")
    wire = {
        "source_pool_id": str(dollars.pk),
        "dest_pool_id": str(treasury.pool.pk),
        "rate_quote_id": str(row.rate_quote_id),
        "source_debited_minor": 1_000,
    }
    refused(send(signed_in(treasury.keeper), "fx-transfers", wire), 409, "exchange_rate_replaced")


def test_a_repeated_request_changes_nothing_twice(treasury: Treasury, dollars: FundPool) -> None:
    keeper, key = signed_in(treasury.keeper), str(uuid.uuid4())
    first = ok(send(keeper, "fx-quotes", rate(), key=key), 201)
    assert ok(send(keeper, "fx-quotes", rate(), key=key), 201)["id"] == first["id"]
    assert count(FXRateQuote) == 1
    quote = treasury.quote(Currency.USD, Currency.KES, RATE)
    row = treasury.agreed(treasury.started(dollars, treasury.pool, quote, 1_000))
    third, key = signed_in(treasury.third), str(uuid.uuid4())
    for _ in range(2):
        ok(send(third, f"fx-transfers/{row.pk}/settle", version=row.version, key=key))
    assert balance_matches(treasury.pool) == 129_500


def test_a_wire_is_cancelled_with_a_reason(treasury: Treasury, dollars: FundPool) -> None:
    row = treasury.started(dollars, treasury.pool, treasury.quote(Currency.USD, Currency.KES, RATE), 1_000)
    client = signed_in(treasury.keeper)
    path = f"fx-transfers/{row.pk}/cancel"
    assert send(client, path, {}, version=1).status_code == 400
    gone = ok(send(client, path, {"reason": "Sent to the wrong bank"}, version=1))
    assert (gone["status"], gone["cancel_reason"]) == ("CANCELLED", "Sent to the wrong bank")


@pytest.mark.parametrize(
    "wrong",
    [
        {"rate_scaled": 0},
        {"rate_scaled": MAX_FX_RATE_SCALED + 1},
        {"rate_scaled": 129.5},
        {"base_currency": "UGX"},
        {"quote_source": " "},
        {"approved_by": "me"},
    ],
)
def test_a_rate_outside_its_range_is_refused(treasury: Treasury, wrong: dict[str, Any]) -> None:
    assert send(signed_in(treasury.keeper), "fx-quotes", rate(**wrong)).status_code == 400
    assert count(FXRateQuote) == 0


def test_only_treasury_staff_with_a_recent_code_change_anything(treasury: Treasury, dollars: FundPool) -> None:
    quote = treasury.quote(Currency.USD, Currency.KES, RATE)
    row = treasury.started(dollars, treasury.pool, quote, 1_000)
    wire = {
        "source_pool_id": str(dollars.pk),
        "dest_pool_id": str(treasury.pool.pk),
        "rate_quote_id": str(quote.pk),
        "source_debited_minor": 1_000,
    }
    writes: list[tuple[str, object, int | None]] = [
        ("fx-quotes", rate(), None),
        (f"fx-quotes/{quote.pk}/approve", {}, 1),
        (f"fx-quotes/{quote.pk}/reject", {"reason": "Not needed"}, 1),
        ("fx-transfers", wire, None),
        (f"fx-transfers/{row.pk}/approve", {}, 1),
        (f"fx-transfers/{row.pk}/settle", {}, 1),
        (f"fx-transfers/{row.pk}/cancel", {"reason": "Not needed"}, 1),
    ]
    stale, outsider = signed_in(treasury.second, step_up=False), signed_in(across(Role.FINANCE_OFFICER))
    for path, body, version in writes:
        assert send(stale, path, body, version=version).status_code == 403, path
        assert send(outsider, path, body, version=version).status_code == 403, path
    for path in ("fx-quotes", "fx-transfers", f"pools/{treasury.pool.pk}/fx-lots"):
        assert outsider.get(f"/api/v1/finance/{path}").status_code == 403, path
    assert (count(FXRateQuote), count(FXConversionTransfer)) == (1, 1)


def test_every_step_of_a_wire_is_on_record(treasury: Treasury, dollars: FundPool) -> None:
    quote = treasury.quote(Currency.USD, Currency.KES, RATE)
    row = treasury.settle(treasury.agreed(treasury.started(dollars, treasury.pool, quote, 1_000)))
    with rls_transaction(SYSTEM_CONTEXT):
        steps = AuditEvent.objects.filter(resource_id=str(row.pk)).values_list("action", "actor_id")
        assert set(steps) == {
            ("finance.fxTransfer.initiate", treasury.keeper.pk),
            ("finance.fxTransfer.approve", treasury.second.pk),
            ("finance.fxTransfer.settle", treasury.third.pk),
        }
