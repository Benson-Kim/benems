"""Records written by one member of staff and read by another, whose role cannot see the first one's account."""

from __future__ import annotations

from typing import Any

import pytest

from apps.beneficiaries.domain.values import BeneficiaryStatus, NoteAudience, ObservationAudience, ObservationTone
from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services import household, records
from apps.education.domain.instruments import INSTRUMENTS
from apps.education.services import academic, observations, submissions
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser
from apps.platform.domain.errors import ValidationError
from apps.platform.models import AuditEvent
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.services import schools
from tests.conftest import grant
from tests.people import (
    graduate_account,
    new_account,
    new_beneficiary,
    new_graduate,
    new_school,
    send,
    signed_in,
    staff,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
V1 = ExpectedVersion(1)


@pytest.fixture
def writer() -> AppUser:
    return staff(Role.SYSTEM_ADMIN)


@pytest.fixture
def row() -> Beneficiary:
    return new_graduate(new_school())[1]


def _names(reader: AppUser, path: str, field: str) -> list[Any]:
    response = signed_in(reader).get(f"/api/v1/{path}")
    assert response.status_code == 200, response.content
    return [item[field] for item in response.json()["items"]]


def test_lists_keep_what_colleagues_wrote_and_name_them(writer: AppUser, row: Beneficiary) -> None:
    observations.add_observation(
        writer,
        row.pk,
        observations.ObservationDetails(ObservationTone.POSITIVE, "Helps others", ObservationAudience.STAFF),
    )
    household.add_family_note(writer, row.pk, household.NoteDetails("Called home", NoteAudience.ALL_STAFF))
    term = academic.add_academic_record(writer, row.pk, "2025", "Term 1", academic.TermResults("Form 2"))
    records.change_status(writer, row.pk, V1, BeneficiaryStatus.ON_HOLD, note="Moved away")
    survey = submissions.assign_survey(writer, row.pk, INSTRUMENTS[0].id)
    submissions.add_survey_note(writer, survey.pk, "Follow up")
    reader, one = staff(Role.LEADERSHIP_COORDINATOR), f"beneficiaries/{row.pk}"
    for path, field in (
        (f"{one}/observations", "author_name"),
        (f"{one}/notes", "author_name"),
        (f"education/{row.pk}/records", "recorded_by_name"),
        (f"education/{row.pk}/records/{term.pk}/versions", "recorded_by_name"),
        (f"{one}/status", "changed_by_name"),
        (f"surveys/{survey.pk}/notes", "author_name"),
    ):
        assert _names(reader, path, field) == [writer.display_name], path


def test_a_colleagues_note_and_observation_can_be_archived(writer: AppUser, row: Beneficiary) -> None:
    observation = observations.add_observation(
        writer,
        row.pk,
        observations.ObservationDetails(ObservationTone.POSITIVE, "Helps others", ObservationAudience.STAFF),
    )
    note = household.add_family_note(writer, row.pk, household.NoteDetails("Called home", NoteAudience.ALL_STAFF))
    client = signed_in(staff(Role.LEADERSHIP_COORDINATOR))
    for path in (f"observations/{observation.pk}", f"notes/{note.pk}"):
        response = send(
            client, f"/api/v1/beneficiaries/{row.pk}/{path}/archive", {"reason": "Entered twice"}, version=1
        )
        assert response.status_code == 200, response.content
        assert response.json()["author_name"] == writer.display_name


def test_only_a_usable_account_is_linked_or_given_follow_up(row: Beneficiary) -> None:
    steward, unlinked = staff(Role.RECORDS_STEWARD), new_beneficiary(new_school())
    graduate, owner = graduate_account(), staff(Role.LEADERSHIP_COORDINATOR)
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk__in=[graduate.pk, owner.pk]).update(is_active=False)
    spare, colleague = graduate_account(), staff(Role.LEADERSHIP_COORDINATOR)
    assert records.link_account(steward, new_beneficiary(new_school()).pk, V1, spare.pk).user_id == spare.pk
    saved = academic.save_graduate_profile(steward, row.pk, None, {"follow_up_owner_id": colleague.pk})
    assert saved.follow_up_owner_id == colleague.pk
    with pytest.raises(ValidationError):
        records.link_account(steward, unlinked.pk, V1, graduate.pk)
    with pytest.raises(ValidationError):
        academic.save_graduate_profile(steward, row.pk, V1, {"follow_up_owner_id": owner.pk})


def test_renaming_a_school_links_access_given_by_the_new_name_and_audits_it() -> None:
    admin, school = staff(Role.SYSTEM_ADMIN), new_school()
    liaison = new_account()
    grant(liaison, Role.SCHOOL_LIAISON, ScopeType.SCHOOL, scope_ref="Riverside School")
    schools.update_school(admin, school.pk, V1, {"name": "Riverside School"})
    with rls_transaction(SYSTEM_CONTEXT):
        event = AuditEvent.objects.filter(action="school.update").latest("sequence")
    assert event.metadata["linked"] == 1
    assert schools.get_school(liaison, school.pk).name == "Riverside School"
