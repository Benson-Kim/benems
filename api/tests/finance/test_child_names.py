"""An allocation for a schoolchild: who reads the name, and who reads the code in its place."""

from __future__ import annotations

from typing import Any

import pytest
from django.conf import LazySettings
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import Beneficiary
from apps.detection.models import ReadBudget, ReadMark
from apps.finance.models import MissionAllocation
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.finance.support import Treasury, a_student, across, new_student, on_event
from tests.people import signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
NAME = "Zawadi Child"
BY_NAME = frozenset({Role.SYSTEM_ADMIN, Role.LEADERSHIP_COORDINATOR, Role.MISSION_COORDINATOR})


@pytest.fixture
def child() -> Beneficiary:
    return new_student(NAME, stage=BeneficiaryStage.SECONDARY.value)


def _update(row: Beneficiary, **values: Any) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(**values)


def _shown(reader: AppUser, row: MissionAllocation) -> dict[str, Any]:
    """The recipient on the page of one allocation, which is also the one in the event's list."""
    client = signed_in(reader)
    listed = client.get(f"/api/v1/finance/events/{row.event_id}/allocations")
    one = client.get(f"/api/v1/finance/allocations/{row.pk}")
    assert (one.status_code, listed.status_code) == (200, 200), (one.content, listed.content)
    [in_list] = [item["recipient"] for item in listed.json()["items"] if item["id"] == str(row.pk)]
    assert one.json()["recipient"] == in_list
    if in_list["is_name_withheld"]:
        assert NAME not in one.content.decode() + listed.content.decode()
        assert in_list["name"] == in_list["code"]
    shown: dict[str, Any] = in_list
    return shown


@pytest.mark.parametrize("role", sorted(RULES[Action.FINANCE_VIEW].roles))
def test_each_role_reads_the_name_or_the_code(treasury: Treasury, child: Beneficiary, role: Role) -> None:
    reader = (
        across(role) if role in {Role.SYSTEM_ADMIN, Role.LEADERSHIP_COORDINATOR} else on_event(role, treasury.event)
    )
    shown = _shown(reader, treasury.draft(a_student(child)))
    assert (shown["name"], shown["is_name_withheld"]) == ((NAME, False) if role in BY_NAME else (child.kh_code, True))


@pytest.mark.parametrize("role", [Role.EVENT_COORDINATOR, Role.RETREAT_COORDINATOR])
def test_a_college_student_is_named_to_everyone_who_opens_the_allocation(treasury: Treasury, role: Role) -> None:
    shown = _shown(on_event(role, treasury.event), treasury.draft(a_student(new_student(NAME))))
    assert (shown["name"], shown["is_name_withheld"]) == (NAME, False)


def test_a_leadership_coordinator_of_one_event_reads_the_code(treasury: Treasury, child: Beneficiary) -> None:
    reader = on_event(Role.LEADERSHIP_COORDINATOR, treasury.event)
    assert _shown(reader, treasury.draft(a_student(child)))["is_name_withheld"]


def test_the_stage_of_today_decides(treasury: Treasury, child: Beneficiary) -> None:
    row, reader = treasury.draft(a_student(child)), on_event(Role.EVENT_COORDINATOR, treasury.event)
    assert _shown(reader, row)["is_name_withheld"]
    _update(child, stage=BeneficiaryStage.COLLEGE.value)
    assert _shown(reader, row)["name"] == NAME


def test_a_merged_record_follows_the_one_that_was_kept(treasury: Treasury) -> None:
    school, college = BeneficiaryStage.SECONDARY.value, BeneficiaryStage.COLLEGE.value
    reader = on_event(Role.EVENT_COORDINATOR, treasury.event)
    for merged, kept in ((college, school), (school, college)):
        source, target = new_student(NAME, stage=merged), new_student("Zawadi Kept", stage=kept)
        row = treasury.draft(a_student(source))
        archived = {"archived_at": timezone.now(), "archived_by": treasury.keeper, "archive_reason": "Same person"}
        _update(source, merged_into=target, **archived)
        assert _shown(reader, row)["is_name_withheld"] == (kept == school)


def test_a_childs_name_counts_as_reading_the_record(treasury: Treasury, child: Beneficiary) -> None:
    row = treasury.draft(a_student(child))
    named, by_code = across(Role.LEADERSHIP_COORDINATOR), on_event(Role.EVENT_COORDINATOR, treasury.event)
    for reader in (named, by_code):
        _shown(reader, row)
    with rls_transaction(SYSTEM_CONTEXT):
        marked = set(ReadMark.objects.filter(record_id=child.pk).values_list("actor_id", flat=True))
    assert marked == {named.pk}


def test_past_the_limit_the_codes_stand_in_and_the_page_opens(
    treasury: Treasury, child: Beneficiary, settings: LazySettings
) -> None:
    student = new_student("Neema At College")
    rows = [treasury.draft(a_student(one)) for one in (child, student)]
    reader = across(Role.LEADERSHIP_COORDINATOR)
    # Room for the two allocations and for nobody's record.
    settings.SENSITIVE_READ_LIMITS = {"default": {"hour": 2, "day": 9}}
    assert _shown(reader, rows[0])["is_name_withheld"]
    assert _shown(reader, rows[1])["name"] == "Neema At College"
    with rls_transaction(SYSTEM_CONTEXT):
        assert ReadMark.objects.filter(actor_id=reader.pk).count() == 2
        assert ReadBudget.objects.get(actor_id=reader.pk).blocked_at is None
