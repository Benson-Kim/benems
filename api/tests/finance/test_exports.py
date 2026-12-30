"""Finance records as files: who gets which rows, and what a spreadsheet makes of them."""

from __future__ import annotations

import csv
import io

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import Beneficiary
from apps.exports.domain.datasets import Reach, dataset
from apps.exports.models import Export, ExportFormat
from apps.exports.services.requests import ExportRequest, request_export
from apps.finance.exports import DATASETS
from apps.finance.services import pools
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.domain.errors import DomainError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import Treasury, a_student, across, new_student, on_event
from tests.people import send, signed_in

pytestmark = pytest.mark.django_db
FORMULA = '=HYPERLINK("http://x.invalid")'
ALL = [source.key for source in DATASETS]


def ask(user: AppUser, key: str) -> Export:
    source = dataset(key)
    assert source is not None
    columns = tuple(column.key for column in source.columns)
    return request_export(user, ExportRequest(key, ExportFormat.CSV, "Annual audit of the accounts", columns))


def written(user: AppUser, export: Export) -> list[dict[str, str]]:
    call_command("process_files", "--once")
    response = send(signed_in(user), f"/api/v1/exports/{export.pk}/download", key=None)
    assert response.status_code == 200, response.content
    text = b"".join(response.streaming_content).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text, newline="")))


@pytest.fixture
def books(treasury: Treasury) -> tuple[Treasury, Beneficiary]:
    student = new_student(FORMULA)
    treasury.line()
    treasury.record(description=FORMULA, counterparty="+254 700 000 000", reference="-7+3")
    treasury.paid(a_student(student), description=f"\t{FORMULA}")
    pools.deposit(treasury.keeper, treasury.pool.pk, amount_minor=5, reference="@SUM(A1)", now=timezone.now())
    return treasury, student


@pytest.mark.parametrize("key", ALL)
def test_every_dataset_is_written_without_live_formulas(books: tuple[Treasury, Beneficiary], key: str) -> None:
    admin = across(Role.SYSTEM_ADMIN)
    rows = written(admin, ask(admin, key))
    assert rows
    for row in rows:
        for column, cell in row.items():
            if column != "Amount in minor units":
                assert not cell.startswith(("=", "+", "-", "@", "\t")), (column, cell)
    if key == "finance_records":
        assert rows[0]["Description"] == f"'{FORMULA}"
    if key == "finance_allocations":
        assert (rows[0]["Recipient"], rows[0]["Amount in minor units"]) == (f"'{FORMULA}", "60000")
    if key == "finance_pool_movements":
        assert sorted(row["Amount in minor units"] for row in rows) == ["-60000", "5", "60000"]
        assert "Event" not in rows[0]


def test_an_export_counts_the_students_it_names(books: tuple[Treasury, Beneficiary]) -> None:
    treasury, student = books
    treasury.draft()
    source = dataset("finance_allocations")
    assert source is not None
    with rls_transaction(SYSTEM_CONTEXT):
        rows = list(source.rows(Reach(everything=True)))
    assert {subject for row in rows for subject in row.subjects} == {f"beneficiary:{student.pk}"}
    assert {row.scope.scope_id for row in rows} == {treasury.event.pk}


def test_an_export_names_a_schoolchild_only_to_whoever_opens_the_record(treasury: Treasury) -> None:
    child = new_student("Zawadi Child", stage=BeneficiaryStage.SECONDARY.value)
    treasury.draft(a_student(child))
    for reader, expected in (
        (across(Role.SYSTEM_ADMIN), child.full_name),
        (across(Role.LEADERSHIP_COORDINATOR), child.full_name),
        (on_event(Role.LEADERSHIP_COORDINATOR, treasury.event), child.kh_code),
    ):
        assert [row["Recipient"] for row in written(reader, ask(reader, "finance_allocations"))] == [expected]


def test_an_export_without_a_known_reader_names_no_child(treasury: Treasury) -> None:
    child = new_student("Zawadi Child", stage=BeneficiaryStage.SECONDARY.value)
    treasury.draft(a_student(child))
    source = dataset("finance_allocations")
    assert source is not None
    with rls_transaction(SYSTEM_CONTEXT):
        [row] = source.rows(Reach(everything=True))
    assert child.kh_code in row.values
    assert child.full_name not in row.values
    assert row.subjects == {f"beneficiary:{child.pk}"}


@pytest.mark.parametrize("key", ALL)
def test_nobody_exports_what_they_cannot_open(books: tuple[Treasury, Beneficiary], key: str) -> None:
    for role in (Role.RECORDS_STEWARD, Role.SCHOLARSHIP_COORDINATOR):
        with pytest.raises(DomainError):
            ask(across(role), key)
