"""A receipt proves one payment on its own event, once and for good."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db import DatabaseError
from django.utils import timezone

from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.finance.models import FinancialRecord
from apps.identity.domain.roles import Role, ScopeType
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import Treasury, across, fresh, new_event, new_receipt, on_event, yesterday
from tests.people import send, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]


def attach(treasury: Treasury, record: FinancialRecord, document_id: uuid.UUID) -> Any:
    return send(
        signed_in(treasury.budgeter),
        f"/api/v1/finance/records/{record.pk}",
        {"receipt_document_id": str(document_id)},
        version=fresh(record).version,
        method="patch",
    )


def test_attaching_a_receipt_binds_it_to_the_record(treasury: Treasury) -> None:
    receipt, record = new_receipt(treasury.event, treasury.budgeter), treasury.record()
    response = attach(treasury, record, receipt.pk)
    assert response.status_code == 200, response.content
    assert response.json()["receipt_document_id"] == str(receipt.pk)
    bound = fresh(receipt)
    assert (bound.subject_type, bound.subject_id) == ("financial_record", record.pk)
    again = attach(treasury, record, receipt.pk)
    assert (again.status_code, again.json()["version"]) == (200, 2)


@pytest.mark.parametrize(
    "wrong",
    [
        {"purpose": Purpose.REPORT_CARD.value},
        {"status": Document.Status.UPLOADING, "output_key": "", "clean_size": None, "available_at": None},
        {"scope_type": ScopeType.ORGANIZATION.value, "scope_id": None},
        {"subject_type": "financial_record", "subject_id": uuid.uuid4()},
    ],
    ids=["another purpose", "not checked yet", "on no event", "of another record"],
)
def test_only_a_checked_and_unused_receipt_counts(treasury: Treasury, wrong: dict[str, Any]) -> None:
    receipt, record = new_receipt(treasury.event, treasury.budgeter, **wrong), treasury.record()
    assert attach(treasury, record, receipt.pk).status_code in {400, 404, 409}
    assert fresh(record).receipt_document_id is None


def test_a_receipt_of_another_event_looks_like_none_at_all(treasury: Treasury) -> None:
    elsewhere = new_event()
    receipt = new_receipt(elsewhere, on_event(Role.EVENT_COORDINATOR, elsewhere))
    record = treasury.record()
    unknown = attach(treasury, record, uuid.uuid4())
    refused = attach(treasury, record, receipt.pk)
    assert (refused.status_code, unknown.status_code) == (404, 404)
    assert refused.json()["error"]["message"] == unknown.json()["error"]["message"]
    everywhere = signed_in(across(Role.EVENT_COORDINATOR))
    body = {"receipt_document_id": str(receipt.pk)}
    path = f"/api/v1/finance/records/{record.pk}"
    assert send(everywhere, path, body, version=1, method="patch").status_code == 404


def test_a_receipt_is_never_used_twice_even_after_archiving(treasury: Treasury) -> None:
    receipt, first, second = new_receipt(treasury.event, treasury.budgeter), treasury.record(), treasury.record()
    assert attach(treasury, first, receipt.pk).status_code == 200
    assert attach(treasury, second, receipt.pk).status_code == 409
    client = signed_in(treasury.budgeter)
    path = f"/api/v1/finance/records/{first.pk}"
    assert send(client, f"{path}/archive", {"reason": "Entered twice"}, version=2).status_code == 200
    refused = attach(treasury, second, receipt.pk)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "receipt_in_use")
    body = {
        "kind": "EXPENSE",
        "description": "Hall deposit",
        "counterparty": "Synthetic Hall Ltd",
        "reference": "INV-900",
        "currency": "KES",
        "amount_minor": 100,
        "occurred_on": yesterday().isoformat(),
        "receipt_document_id": str(receipt.pk),
    }
    path = f"/api/v1/finance/events/{treasury.event.pk}/records"
    assert send(client, path, body).status_code == 409


def test_a_receipt_can_be_replaced_but_not_taken_away(treasury: Treasury) -> None:
    first, better, record = (
        new_receipt(treasury.event, treasury.budgeter),
        new_receipt(treasury.event, treasury.budgeter),
        treasury.record(),
    )
    assert attach(treasury, record, first.pk).status_code == 200
    assert attach(treasury, record, better.pk).status_code == 200
    client, path = signed_in(treasury.budgeter), f"/api/v1/finance/records/{record.pk}"
    assert send(client, path, {"receipt_document_id": None}, version=3, method="patch").status_code == 400
    assert fresh(record).receipt_document_id == better.pk


@pytest.mark.usefixtures("production_database")
def test_the_database_keeps_a_receipt_to_one_record_for_good(treasury: Treasury) -> None:
    receipt = new_receipt(treasury.event, treasury.budgeter)
    record, other = treasury.record(receipt_document_id=receipt.pk), treasury.record()
    with pytest.raises(DatabaseError, match="finance_record_unique_receipt"), rls_transaction(SYSTEM_CONTEXT):
        FinancialRecord.objects.filter(pk=other.pk).update(receipt_document_id=receipt.pk, version=2)
    with pytest.raises(DatabaseError, match="not taken away"), rls_transaction(SYSTEM_CONTEXT):
        FinancialRecord.objects.filter(pk=record.pk).update(receipt_document=None, version=2)
    with pytest.raises(DatabaseError, match="never in the future"), rls_transaction(SYSTEM_CONTEXT):
        FinancialRecord.objects.filter(pk=record.pk).update(
            occurred_on=timezone.localdate() + timedelta(days=2), version=2
        )
