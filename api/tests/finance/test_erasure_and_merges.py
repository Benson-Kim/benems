"""A student on an allocation: erasing them, and merging a duplicate record of them into the one that is kept."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services import merges
from apps.finance.domain.enums import AllocationStatus, SupportKind
from apps.finance.domain.errors import DuplicateAllocationError
from apps.finance.models import FundMovement, MissionAllocation
from apps.finance.selectors import pages
from apps.finance.services import allocations
from apps.identity.domain.roles import Role
from apps.platform.domain.errors import ConflictError
from apps.platform.services.durable_store import FileStore
from apps.platform.services.personal_data import ERASED_TEXT
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.erasure import decide_erasure, request_erasure, run_erasure
from apps.retention.services.legal_holds import place_hold
from tests.finance.support import Treasury, a_student, at, balance_matches, count, fresh, new_student
from tests.people import send, signed_in, staff

pytestmark = [
    pytest.mark.production_database,
    pytest.mark.django_db,
    pytest.mark.usefixtures("production_database"),
]
WORD = "Zawadi"
at_school_or_college = pytest.mark.parametrize("stage", [BeneficiaryStage.SECONDARY, BeneficiaryStage.COLLEGE])


@pytest.fixture
def store(tmp_path: Path, settings: Any) -> FileStore:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")
    return FileStore(tmp_path / "controls")


def erase(student: Beneficiary, store: FileStore) -> None:
    steward, admin = staff(Role.RECORDS_STEWARD), staff(Role.SYSTEM_ADMIN)
    now = timezone.now()
    asked = request_erasure(steward, "beneficiary", student.pk, "They asked in writing", now=now)
    decided = decide_erasure(admin, asked.pk, approve=True, now=now)
    assert run_erasure(decided.pk, store, now=now).status == "completed"


def ask_to_merge(source: Beneficiary, target: Beneficiary) -> uuid.UUID:
    gone, kept = fresh(source), fresh(target)
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        gone.pk,
        kept.pk,
        source_version=gone.version,
        target_version=kept.version,
        reason="Same person",
    )
    return asked.pk


def merge(source: Beneficiary, target: Beneficiary) -> None:
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), ask_to_merge(source, target))


def shown(treasury: Treasury, row: MissionAllocation) -> pages.AllocationView:
    return pages.get_allocation(treasury.drafter, row.pk, now=timezone.now())


def tables_holding(word: str) -> set[str]:
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        found = set()
        for (table,) in cursor.fetchall():
            cursor.execute(f'SELECT EXISTS (SELECT 1 FROM "{table}" t WHERE t::text ILIKE %s)', [f"%{word}%"])  # noqa: S608
            if cursor.fetchone()[0]:
                found.add(table)
    return found


def archive(treasury: Treasury, row: MissionAllocation, reason: str) -> MissionAllocation:
    return allocations.archive_allocation(
        treasury.drafter, row.pk, reason, expected=at(fresh(row).version), now=timezone.now()
    )


@at_school_or_college
def test_what_is_written_about_a_student_is_kept_sealed(treasury: Treasury, stage: BeneficiaryStage) -> None:
    student = new_student(f"{WORD} Example", stage=stage.value)
    row = treasury.approved(a_student(student), description=f"Fees for {WORD}")
    row = allocations.withdraw_approval(
        treasury.approver, row.pk, f"{WORD} has other support", expected=at(row.version), now=timezone.now()
    )
    archive(treasury, row, f"{WORD} moved away")
    assert tables_holding(WORD) == {"beneficiaries_beneficiary"}
    view = shown(treasury, row).row
    assert (view.description, view.withdrawal_reason, view.archive_reason) == (
        f"Fees for {WORD}",
        f"{WORD} has other support",
        f"{WORD} moved away",
    )


@at_school_or_college
def test_erasing_a_student_keeps_the_accounts_and_loses_the_words(
    treasury: Treasury, store: FileStore, stage: BeneficiaryStage
) -> None:
    student = new_student(f"{WORD} Example", stage=stage.value)
    paid = treasury.paid(a_student(student), description=f"Fees for {WORD}")
    draft = treasury.draft(a_student(student), description=f"Books for {WORD}", support_kind=SupportKind.SCHOLARSHIP)
    before = fresh(paid)
    client, key, path = signed_in(treasury.drafter), uuid.uuid4().hex, f"/api/v1/finance/allocations/{draft.pk}"
    body = {"description": f"Two books for {WORD}"}
    assert send(client, path, body, version=1, key=key, method="patch").status_code == 200

    other = new_student(f"{WORD} Example")
    asked = {
        "recipient": {"kind": "BENEFICIARY", "beneficiary_id": str(other.pk)},
        "support_kind": "SUPPORT",
        "description": f"Shoes for {WORD}",
        "currency": "KES",
        "amount_minor": 5,
    }
    creating = f"/api/v1/finance/events/{treasury.event.pk}/allocations"
    made_key = uuid.uuid4().hex
    assert send(client, creating, asked, key=made_key).status_code == 201
    neighbour = {"kind": "BENEFICIARY", "beneficiary_id": str(new_student("Neema Example").pk)}
    unrelated = {**asked, "recipient": neighbour, "description": "Shoes for Neema"}
    first = send(client, creating, unrelated, key="unrelated")
    assert first.status_code == 201, first.content

    erase(student, store)
    erase(other, store)
    assert tables_holding(WORD) == set()
    after = fresh(paid)
    kept = [f.attname for f in MissionAllocation._meta.concrete_fields]
    assert [getattr(after, name) for name in kept] == [getattr(before, name) for name in kept]
    assert balance_matches(treasury.pool) == 0
    assert count(FundMovement, allocation=paid) == 2

    for again in (
        send(client, path, body, version=1, key=key, method="patch"),
        send(client, creating, asked, key=made_key),
        send(client, creating, {**asked, "amount_minor": 6}, key=made_key),
    ):
        assert (again.status_code, again.json()["error"]["code"]) == (409, "idempotency_conflict")
    answered = send(client, creating, unrelated, key="unrelated")
    assert (answered.status_code, answered.json(), answered["Idempotent-Replayed"]) == (201, first.json(), "true")
    assert count(MissionAllocation) == 4
    listed = client.get(f"/api/v1/finance/events/{treasury.event.pk}/allocations")
    assert listed.status_code == 200, listed.content
    rows = {row["id"]: row for row in listed.json()["items"]}
    assert rows.pop(first.json()["id"])["description"] == "Shoes for Neema"
    assert {row["description"] for row in rows.values()} == {ERASED_TEXT}
    assert rows[str(paid.pk)]["amount_minor"] == before.amount_minor
    assert WORD not in listed.content.decode()


def test_a_legal_hold_keeps_what_is_written_about_a_student(treasury: Treasury, store: FileStore) -> None:
    student = new_student()
    rows = [
        treasury.paid(a_student(student), description="Fees for one term"),
        treasury.draft(a_student(student), description="Two books", support_kind=SupportKind.SCHOLARSHIP),
    ]
    steward, admin = staff(Role.RECORDS_STEWARD), staff(Role.SYSTEM_ADMIN)
    now = timezone.now()
    asked = request_erasure(steward, "beneficiary", student.pk, "They asked in writing", now=now)
    decided = decide_erasure(admin, asked.pk, approve=True, now=now)
    place_hold(steward, "beneficiary", student.pk, "Court order", now=now)
    with pytest.raises(ConflictError, match="legal retention hold"):
        run_erasure(decided.pk, store, now=now)
    assert [shown(treasury, row).row.description for row in rows] == ["Fees for one term", "Two books"]


def test_nothing_new_is_given_to_someone_erased_but_a_draft_can_be_put_away(
    treasury: Treasury, store: FileStore
) -> None:
    student = new_student(f"{WORD} Example")
    draft = treasury.draft(a_student(student), description=f"Fees for {WORD}")
    erase(student, store)
    client = signed_in(treasury.drafter)
    body = {
        "recipient": {"kind": "BENEFICIARY", "beneficiary_id": str(student.pk)},
        "support_kind": "SCHOLARSHIP",
        "description": "One more term",
        "currency": "KES",
        "amount_minor": 5,
    }
    refused = send(client, f"/api/v1/finance/events/{treasury.event.pk}/allocations", body)
    assert refused.status_code == 409, refused.content
    with pytest.raises(ConflictError, match="has been erased"):
        treasury.approve(draft)
    archive(treasury, draft, f"{WORD} was erased")
    assert shown(treasury, draft).row.archive_reason == ERASED_TEXT
    assert tables_holding(WORD) == set()


def test_a_merge_waits_until_two_open_allocations_are_settled(treasury: Treasury) -> None:
    source, target = new_student(), new_student()
    duplicate = treasury.draft(a_student(source))
    treasury.draft(a_student(target))
    with pytest.raises(ConflictError, match="same kind of allocation"):
        merge(source, target)
    archive(treasury, duplicate, "Entered twice")
    merge(source, target)
    assert fresh(duplicate).beneficiary_id == target.pk


@pytest.mark.parametrize("paid", ["source", "target"])
def test_a_paid_and_an_open_allocation_of_one_kind_block_a_merge(treasury: Treasury, paid: str) -> None:
    people = {"source": new_student(), "target": new_student()}
    for name, student in people.items():
        if name == paid:
            treasury.paid(a_student(student))
        else:
            treasury.draft(a_student(student))
    with pytest.raises(ConflictError, match="same kind of allocation"):
        merge(people["source"], people["target"])


def test_a_payment_to_an_earlier_duplicate_still_blocks_a_second_one(treasury: Treasury) -> None:
    kept, first, second = new_student(), new_student(), new_student()
    treasury.paid(a_student(first))
    merge(first, kept)
    draft = treasury.draft(a_student(second))
    with pytest.raises(ConflictError, match="same kind of allocation"):
        merge(second, kept)
    archive(treasury, draft, "Already paid under an earlier record")
    merge(second, kept)
    assert fresh(draft).beneficiary_id == kept.pk


@at_school_or_college
def test_a_merge_moves_open_allocations_and_leaves_paid_ones(
    treasury: Treasury, store: FileStore, stage: BeneficiaryStage
) -> None:
    source, target = new_student(f"{WORD} One", stage=stage.value), new_student(f"{WORD} Two")
    paid = treasury.paid(a_student(source), description=f"Fees for {WORD}")
    approved = treasury.approved(
        a_student(source), description=f"Books for {WORD}", support_kind=SupportKind.SCHOLARSHIP
    )
    before = fresh(paid)
    merge(source, target)

    stays, moved = shown(treasury, paid), shown(treasury, approved)
    assert (stays.row.beneficiary_id, stays.row.version) == (source.pk, before.version)
    assert stays.student is not None
    assert stays.student.merged_into_id == target.pk
    assert stays.row.description == f"Fees for {WORD}"
    assert fresh(paid).description == before.description
    assert (moved.row.beneficiary_id, moved.row.status) == (target.pk, AllocationStatus.APPROVED)
    assert moved.row.description == f"Books for {WORD}"
    assert moved.row.version == approved.version + 1

    with pytest.raises(DuplicateAllocationError):
        treasury.draft(a_student(target))
    treasury.fund(approved.amount_minor)
    assert treasury.pay(approved).status == AllocationStatus.DISBURSED

    erase(target, store)
    assert tables_holding(WORD) == set()
    for row in (paid, approved):
        assert shown(treasury, row).row.description == ERASED_TEXT
    assert balance_matches(treasury.pool) == 0


def test_two_paid_allocations_do_not_block_a_merge(treasury: Treasury) -> None:
    source, target = new_student(), new_student()
    rows = [treasury.paid(a_student(student)) for student in (source, target)]
    merge(source, target)
    assert [fresh(row).beneficiary_id for row in rows] == [source.pk, target.pk]
