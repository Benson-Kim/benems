"""Finding the student or schoolchild an allocation is for: who may search, whom they find and what it tells them."""

from __future__ import annotations

from typing import Any

import pytest
from django.conf import LazySettings
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage, BeneficiaryStatus
from apps.beneficiaries.models import Beneficiary
from apps.finance.api.views.allocations import SEARCHES_PER_HOUR
from apps.finance.domain.errors import RecipientNotEligibleError
from apps.finance.selectors import pages
from apps.finance.services.student_search import MAX_FOUND
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.models import AuditEvent
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import Treasury, a_student, across, new_event, new_student, on_event
from tests.people import holder_of, new_account, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
CHILD = {"stage": BeneficiaryStage.SECONDARY.value}


def _search(treasury: Treasury, reader: AppUser, text: str = "zawadi") -> Any:
    return signed_in(reader).get(f"/api/v1/finance/events/{treasury.event.pk}/student-choices", {"search": text})


def _names(answer: Any) -> list[str]:
    assert answer.status_code == 200, answer.content
    return [one["name"] for one in answer.json()["items"]]


def test_whoever_drafts_allocations_finds_a_student_and_a_schoolchild(treasury: Treasury) -> None:
    child, student = new_student("Zawadi Child", **CHILD), new_student("Zawadi Student")
    schools = {row.pk: row.school.name for row in (child, student)}
    for reader in (treasury.drafter, across(Role.MISSION_COORDINATOR), across(Role.SYSTEM_ADMIN)):
        assert _search(treasury, reader).json() == {
            "items": [
                {
                    "id": str(row.pk),
                    "name": row.full_name,
                    "code": row.kh_code,
                    "school": schools[row.pk],
                    "stage": row.stage,
                }
                for row in (child, student)
            ]
        }


def test_a_code_is_searched_as_a_whole(treasury: Treasury) -> None:
    child = new_student("Zawadi Child", **CHILD)
    new_student("Zawadi Student")
    assert _names(_search(treasury, treasury.drafter, f" {child.kh_code.lower()} ")) == ["Zawadi Child"]
    for part in (child.kh_code[:-1], child.kh_code[1:], child.kh_code[-6:]):
        assert _names(_search(treasury, treasury.drafter, part)) == []


def test_past_the_reading_limit_a_search_names_nobody(treasury: Treasury, settings: LazySettings) -> None:
    for name in ("Neema One", "Neema Two", "Zawadi One", "Zawadi Two"):
        new_student(name)
    settings.SENSITIVE_READ_LIMITS = {"default": {"hour": 3, "day": 9}}
    assert _names(_search(treasury, treasury.drafter, "neema")) == ["Neema One", "Neema Two"]
    answer = _search(treasury, treasury.drafter, "zawadi")
    # Another check of who is reading lifts the limit
    assert answer.status_code == 428
    assert "Zawadi" not in answer.content.decode()


@pytest.mark.parametrize("role", sorted(set(Role) - RULES[Action.ALLOCATION_EDIT].roles))
def test_nobody_else_searches(treasury: Treasury, role: Role) -> None:
    new_student("Zawadi Child", **CHILD)
    answer = _search(treasury, holder_of(role))
    assert answer.status_code == 403
    assert "Zawadi" not in answer.content.decode()


def test_the_search_belongs_to_one_event(treasury: Treasury) -> None:
    new_student("Zawadi Child", **CHILD)
    assert _search(treasury, on_event(Role.MISSION_COORDINATOR, new_event())).status_code == 403


@pytest.mark.parametrize(
    "change",
    [
        {"stage": BeneficiaryStage.GRADUATE.value},
        *({"status": status.value} for status in BeneficiaryStatus if status != BeneficiaryStatus.ACTIVE),
        {"archived_at": timezone.now(), "archive_reason": "Left the programme"},
    ],
    ids=lambda change: "-".join(str(value) for value in change.values())[:30],
)
@pytest.mark.parametrize("stage", [BeneficiaryStage.SECONDARY, BeneficiaryStage.COLLEGE])
def test_only_current_records_are_found_and_named(
    treasury: Treasury, stage: BeneficiaryStage, change: dict[str, Any]
) -> None:
    row = new_student("Zawadi Former", stage=stage.value)
    if "archived_at" in change:
        change = {**change, "archived_by": treasury.keeper}
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(**change)
    assert _names(_search(treasury, treasury.drafter)) == []
    with pytest.raises(RecipientNotEligibleError):
        treasury.draft(a_student(row))


def test_a_schoolchild_is_named_and_stays_so_at_college(treasury: Treasury) -> None:
    child = new_student("Zawadi Child", **CHILD)
    row = treasury.draft(a_student(child))
    assert row.beneficiary_id == child.pk
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=child.pk).update(stage=BeneficiaryStage.COLLEGE.value)
    assert treasury.approve(row).beneficiary_id == child.pk


def test_what_is_written_about_a_schoolchild_is_still_read_at_college(treasury: Treasury) -> None:
    child = new_student("Zawadi Child", **CHILD)
    row = treasury.draft(a_student(child), description="Shoes for the new term")
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=child.pk).update(stage=BeneficiaryStage.COLLEGE.value)
    view = pages.get_allocation(treasury.drafter, row.pk, now=timezone.now())
    assert view.row.description == "Shoes for the new term"


def test_nobody_finds_their_own_record(treasury: Treasury) -> None:
    new_student("Zawadi Self", user=treasury.drafter)
    new_student("Zawadi Other", user=new_account("Zawadi Other"))
    assert _names(_search(treasury, treasury.drafter)) == ["Zawadi Other"]


@pytest.mark.parametrize("text", ["", "za", "z a", "%%%", "---"])
def test_a_search_needs_three_letters(treasury: Treasury, text: str) -> None:
    new_student()
    answer = _search(treasury, treasury.drafter, text)
    assert answer.status_code in {400, 422}
    assert "Zawadi" not in answer.content.decode()


def test_a_search_stops_at_twenty(treasury: Treasury) -> None:
    for number in range(MAX_FOUND + 2):
        new_student(f"Zawadi {number}")
    assert len(_names(_search(treasury, treasury.drafter))) == MAX_FOUND


def test_a_search_is_recorded_without_what_was_typed(treasury: Treasury) -> None:
    child = new_student("Zawadi Child", **CHILD)
    _search(treasury, treasury.drafter, "zawadi ch")
    with rls_transaction(SYSTEM_CONTEXT):
        event = AuditEvent.objects.get(action="finance.student.search")
    assert (event.actor_id, event.resource_id) == (treasury.drafter.pk, str(treasury.event.pk))
    assert event.metadata == {"found": 1, "beneficiary_ids": [str(child.pk)]}


def test_one_person_searches_so_often_an_hour(treasury: Treasury) -> None:
    client = signed_in(treasury.drafter)
    path = f"/api/v1/finance/events/{treasury.event.pk}/student-choices"
    answers = [client.get(path, {"search": "nobody"}).status_code for _ in range(SEARCHES_PER_HOUR + 1)]
    assert (set(answers[:-1]), answers[-1]) == ({200}, 429)
