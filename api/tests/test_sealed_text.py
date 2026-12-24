"""Text that can never be changed is stored sealed, so erasing the person's key erases it."""

from __future__ import annotations

import uuid

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage, BeneficiaryStatus
from apps.beneficiaries.models import Beneficiary, BeneficiaryStatusHistory
from apps.beneficiaries.services import merges, records
from apps.beneficiaries.services.sealed_text import ERASED, reveal, seal_text, set_text_sealer
from apps.education.models import AcademicRecord
from apps.education.services import academic
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.messaging.models import ThreadMessage
from apps.messaging.services import threads
from apps.platform.domain.errors import ConflictError
from apps.platform.models import AuditEvent
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import SchoolCategory
from apps.schools.services import schools
from tests.people import new_beneficiary, new_school, staff
from tests.sealing import InMemorySealer

pytestmark = pytest.mark.django_db
V1 = ExpectedVersion(1)
REMARK = "Lives with an aunt"


def write_everywhere(actor: AppUser, row: Beneficiary) -> uuid.UUID:
    records.change_status(actor, row.pk, V1, BeneficiaryStatus.ON_HOLD, note=REMARK)
    term = academic.add_academic_record(actor, row.pk, "2025", "Term 1", academic.TermResults("Form 2", notes=REMARK))
    academic.withdraw_academic_record(actor, row.pk, term.pk, V1, REMARK)
    return threads.open_thread(actor, row.pk, "Welcome", REMARK).pk


def read_everywhere(actor: AppUser, row: Beneficiary, thread: uuid.UUID) -> list[str]:
    term = AcademicRecord.objects.filter(is_withdrawn=True).get(beneficiary=row)
    revisions = academic.list_revisions(actor, row.pk, term.pk).items
    return [
        records.list_status_history(actor, row.pk).items[0].note,
        *(revision.notes for revision in revisions),
        revisions[0].change_reason,
        threads.read_thread(actor, thread)[1].items[0].body,
    ]


def test_the_database_holds_no_readable_text_and_an_erased_key_leaves_a_marker(text_sealer: InMemorySealer) -> None:
    actor, row = staff(Role.SYSTEM_ADMIN), new_beneficiary(new_school())
    thread = write_everywhere(actor, row)
    stored = (
        *BeneficiaryStatusHistory.objects.values_list("note", flat=True),
        *AcademicRecord.objects.values_list("notes", flat=True),
        *AcademicRecord.objects.values_list("change_reason", flat=True),
        *ThreadMessage.objects.values_list("body", flat=True),
    )
    written = [value for value in stored if value]
    assert len(written) == 5
    assert not [value for value in written if REMARK in value]
    assert read_everywhere(actor, row, thread) == [REMARK] * 5

    text_sealer.erase("beneficiary", row.pk)
    assert read_everywhere(actor, row, thread) == [ERASED] * 5
    with pytest.raises(ConflictError):
        threads.reply_as_staff(actor, thread, "Hello again")


def test_text_sealed_before_a_merge_still_opens_and_new_text_belongs_to_the_kept_record(
    text_sealer: InMemorySealer,
) -> None:
    school = new_school()
    source, target = new_beneficiary(school), new_beneficiary(school)
    admin = staff(Role.SYSTEM_ADMIN)
    thread = threads.open_thread(admin, source.pk, "Welcome", "Before").pk
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD), source.pk, target.pk, source_version=1, target_version=1, reason="Same person"
    )
    merges.approve_merge(admin, asked.pk)
    threads.reply_as_staff(admin, thread, "After")
    assert [row.body for row in threads.read_thread(admin, thread)[1].items] == ["After", "Before"]

    text_sealer.erase("beneficiary", target.pk)
    assert [row.body for row in threads.read_thread(admin, thread)[1].items] == [ERASED, "Before"]


def test_nothing_is_recorded_or_read_unsealed_outside_development() -> None:
    set_text_sealer(None)
    with pytest.raises(ImproperlyConfigured):
        seal_text(uuid.uuid4(), REMARK)
    # Showing it as it is stored would hide that the keys are missing.
    row = BeneficiaryStatusHistory(beneficiary_id=uuid.uuid4(), note=REMARK)
    with pytest.raises(ImproperlyConfigured):
        reveal([row], "note")
    assert seal_text(uuid.uuid4(), "  ") == ""


def test_an_import_can_save_rows_without_an_audit_event_for_each() -> None:
    actor, now = staff(Role.SYSTEM_ADMIN), timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        before = AuditEvent.objects.count()
        details = schools.SchoolDetails(code="IMP1", name="Imported School", category=SchoolCategory.COUNTY)
        school, _ = schools.register_school(actor, details, now)
        assert schools.revise_school(actor, school, {"county": "Meru"}, now) == ("county",)
        row = records.enrol(
            actor, records.BeneficiaryDetails(school.pk, "Baraka Example", BeneficiaryStage.GRADUATE), now
        )
        assert records.revise(actor, row, {"level": "Year 2"}, now) == ("level",)
        assert records.revise(actor, row, {"level": "Year 2"}, now) == ()
        assert (row.version, school.version) == (2, 2)
        assert AuditEvent.objects.count() == before
