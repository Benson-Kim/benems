"""Writes that meet a merge or each other, on real connections with committed data."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.beneficiaries.services import merges
from apps.education.models import SurveyStaffNote
from apps.education.services import submissions
from apps.identity.domain.roles import Role
from apps.platform.domain.errors import ConflictError
from apps.platform.models import RateLimitBucket
from apps.platform.services.audit import _AUDIT_CHAIN_LOCK
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.concurrency import blocked, together
from tests.people import new_beneficiary, new_school, on_server_database, send, signed_in, staff

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.security_race,
    pytest.mark.production_database,
]


@pytest.fixture(autouse=True)
def _real_connections(transactional_db: None) -> None:
    if not on_server_database():
        pytest.skip("Needs the production database engine")


def test_a_message_waiting_for_the_audit_chain_does_not_hold_its_allowance() -> None:
    author, row = staff(Role.MENTOR_SURVEY_COORDINATOR), new_beneficiary(new_school())
    client = signed_in(author)
    body = {"beneficiary_id": str(row.pk), "subject": "Welcome", "body": "Hello"}
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_AUDIT_CHAIN_LOCK])
        waiting = blocked(lambda: send(client, "/api/v1/threads", body).status_code)
        # The count is committed and its row free, so this person's other requests need not wait as well.
        assert len(RateLimitBucket.objects.select_for_update(nowait=True).filter(count=1)) == 1
    assert waiting() == 201


def test_a_remark_written_during_a_merge_lands_on_the_survey_or_is_refused() -> None:
    school, admin = new_school(), staff(Role.SYSTEM_ADMIN)
    source, target = new_beneficiary(school), new_beneficiary(school)
    survey = submissions.assign_survey(admin, source.pk, "INS-CHECKIN")
    item = merges.request_merge(
        staff(Role.RECORDS_STEWARD), source.pk, target.pk, source_version=1, target_version=1, reason="Same person"
    )
    merged, remark = together(
        lambda: merges.approve_merge(admin, item.pk),
        lambda: submissions.add_survey_note(admin, survey.pk, "Call them"),
    )
    assert merged == item, merged
    assert isinstance(remark, SurveyStaffNote | ConflictError), remark
    notes = submissions.list_survey_notes(admin, survey.pk).items
    assert len(notes) == isinstance(remark, SurveyStaffNote)
    assert submissions.get_survey(admin, survey.pk).beneficiary_id == target.pk


def test_a_remark_that_waited_for_a_merge_is_refused() -> None:
    school, admin = new_school(), staff(Role.SYSTEM_ADMIN)
    source, target = new_beneficiary(school), new_beneficiary(school)
    survey = submissions.assign_survey(admin, source.pk, "INS-CHECKIN")
    with rls_transaction(SYSTEM_CONTEXT):
        type(source).objects.select_for_update().get(pk=source.pk)
        waiting = blocked(lambda: submissions.add_survey_note(admin, survey.pk, "Call them"))
        type(survey).objects.filter(pk=survey.pk).update(beneficiary=target)
    assert isinstance(waiting(), ConflictError)
