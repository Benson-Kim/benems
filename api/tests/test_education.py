"""Academic records, graduate profiles, observations, surveys and transcripts."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.utils import timezone

from apps.beneficiaries.domain.values import ObservationAudience, ObservationTone
from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services import records
from apps.education.models import AcademicPeriod, AcademicRecord
from apps.education.services import academic, observations, submissions
from apps.education.services.files import set_transcript_files
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant
from apps.platform.domain.errors import (
    CompartmentRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import under
from tests.people import (
    expired,
    give,
    new_account,
    new_beneficiary,
    new_graduate,
    new_school,
    send,
    signed_in,
    staff,
)
from tests.stored_files import InMemoryFiles

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
V1 = ExpectedVersion(1)
FORM_2 = academic.TermResults("Form 2", average_grade="B", grade_points=Decimal("8.50"))
ANSWERS = {"work": "4", "goal": "Finish my course", "support": "A mentor"}


def add_term(actor: AppUser, row: Beneficiary, term: str = "Term 1") -> AcademicRecord:
    return academic.add_academic_record(actor, row.pk, "2025", term, FORM_2)


def transcript(
    files: InMemoryFiles, owner: AppUser, year: int = 2025, period: AcademicPeriod = AcademicPeriod.SEMESTER_1
) -> submissions.TranscriptDetails:
    return submissions.TranscriptDetails("Example College", year, period, document_id=files.upload(owner.pk))


# Academic records


def test_a_correction_keeps_the_earlier_version() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    first = add_term(steward, row)
    corrected = academic.correct_academic_record(
        steward, row.pk, first.pk, V1, academic.TermResults("Form 2", average_grade="A"), "Typing mistake"
    )
    assert (corrected.revision, corrected.supersedes_id) == (2, first.pk)
    assert [item.pk for item in academic.list_academic_records(steward, row.pk).items] == [corrected.pk]
    versions = academic.list_revisions(steward, row.pk, first.pk).items
    assert [(item.revision, item.average_grade) for item in versions] == [(2, "A"), (1, "B")]


def test_only_the_latest_version_can_be_corrected() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    first = add_term(steward, row)
    academic.correct_academic_record(steward, row.pk, first.pk, V1, FORM_2, "Checked again")
    with pytest.raises(ConflictError, match="newer version"):
        academic.correct_academic_record(steward, row.pk, first.pk, V1, FORM_2, "Again")
    with pytest.raises(PreconditionFailedError):
        academic.correct_academic_record(steward, row.pk, first.pk, ExpectedVersion(2), FORM_2, "Again")


def test_a_term_is_recorded_once_until_it_is_withdrawn() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    first = add_term(steward, row)
    with pytest.raises(ConflictError):
        add_term(steward, row)
    withdrawn = academic.withdraw_academic_record(steward, row.pk, first.pk, V1, "Wrong student")
    assert academic.list_academic_records(steward, row.pk).items == []
    with pytest.raises(ConflictError):
        academic.correct_academic_record(steward, row.pk, withdrawn.pk, ExpectedVersion(2), FORM_2, "Back")
    assert add_term(steward, row).revision == 3


@pytest.mark.security_authz
def test_a_school_liaison_reads_records_and_observes_but_does_not_record_results() -> None:
    school = new_school()
    row, liaison = new_beneficiary(school), staff(Role.SCHOOL_LIAISON, school)
    add_term(staff(Role.RECORDS_STEWARD), row)
    assert len(academic.list_academic_records(liaison, row.pk).items) == 1
    with pytest.raises(PermissionDeniedError):
        add_term(liaison, row, "Term 2")
    with pytest.raises(NotFoundError):
        academic.list_academic_records(staff(Role.SCHOOL_LIAISON, new_school()), row.pk)


def test_a_graduate_profile_is_created_once_then_changed_by_version() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    owner = staff(Role.MENTOR_SURVEY_COORDINATOR)
    made = academic.save_graduate_profile(steward, row.pk, None, {"kcse_year": 2020})
    with pytest.raises(ConflictError):
        academic.save_graduate_profile(steward, row.pk, None, {"kcse_year": 2021})
    changed = academic.save_graduate_profile(steward, row.pk, V1, {"follow_up_owner_id": owner.pk})
    assert (made.kcse_year, changed.kcse_year, changed.version) == (2020, 2020, 2)
    with pytest.raises(ValidationError):
        academic.save_graduate_profile(steward, row.pk, ExpectedVersion(2), {"follow_up_owner_id": new_account().pk})


@pytest.mark.security_authz
def test_observations_reach_only_their_audience_and_never_the_graduate() -> None:
    school = new_school()
    user, row = new_graduate(school)
    author = staff(Role.RECORDS_STEWARD, school)
    for audience in ObservationAudience:
        observations.add_observation(
            author, row.pk, observations.ObservationDetails(ObservationTone.NEUTRAL, audience.value, audience)
        )

    def read(person: AppUser) -> set[str]:
        return {item.title for item in observations.list_observations(person, row.pk).items}

    assert read(staff(Role.SCHOOL_LIAISON, school)) == {"teachers", "guardian"}
    assert read(staff(Role.MENTOR_SURVEY_COORDINATOR, school)) == {"teachers", "guardian", "staff"}
    with pytest.raises(PermissionDeniedError):
        read(user)


def test_an_observation_names_a_term_of_the_same_beneficiary() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    row, other = new_beneficiary(school), new_beneficiary(school)
    record = add_term(steward, other)
    details = observations.ObservationDetails(
        ObservationTone.POSITIVE, "Improved", ObservationAudience.STAFF, academic_record_id=record.pk
    )
    with pytest.raises(ValidationError):
        observations.add_observation(steward, row.pk, details)
    assert observations.add_observation(steward, other.pk, details).academic_record_id == record.pk


def test_the_api_names_the_term_of_an_observation_after_a_correction() -> None:
    row, client = new_beneficiary(new_school()), signed_in(staff(Role.RECORDS_STEWARD))
    records, seen = f"/api/v1/education/{row.pk}/records", f"/api/v1/beneficiaries/{row.pk}/observations"
    body = {"academic_year": "2025", "term": "Term 1", "level": "Form 2"}
    record = send(client, records, body).json()
    note = {"tone": "positive", "title": "Improved"}
    linked = send(client, seen, {**note, "academic_record_id": record["id"]})
    assert linked.status_code == 201, linked.content
    assert (linked.json()["academic_year"], linked.json()["term"]) == ("2025", "Term 1")
    assert send(client, seen, note).json()["term"] is None
    send(client, f"{records}/{record['id']}/correct", {"level": "Form 3", "reason": "Wrong form"}, version=1)
    listed = client.get(seen).json()["items"]
    assert [(item["academic_year"], item["term"]) for item in listed] == [(None, None), ("2025", "Term 1")]


# Surveys


def test_a_graduate_answers_an_assigned_survey_once() -> None:
    user, row = new_graduate(new_school())
    survey = submissions.assign_survey(staff(Role.MENTOR_SURVEY_COORDINATOR), row.pk, "INS-CHECKIN")
    assert survey.instrument_version == 2
    for answers in ({}, {**ANSWERS, "work": "9"}, {**ANSWERS, "extra": "x"}, {**ANSWERS, "goal": "a\u0000b"}):
        with pytest.raises(ValidationError):
            submissions.submit_own_survey(user, survey.pk, V1, answers)
    sent = submissions.submit_own_survey(user, survey.pk, V1, ANSWERS)
    assert (sent.status, sent.answers) == ("submitted", ANSWERS)
    with pytest.raises(ConflictError):
        submissions.submit_own_survey(user, survey.pk, ExpectedVersion(2), ANSWERS)


@pytest.mark.security_authz
def test_a_graduate_cannot_answer_or_see_another_graduates_survey() -> None:
    school = new_school()
    user, _ = new_graduate(school)
    _, other = new_graduate(school)
    survey = submissions.assign_survey(staff(Role.MENTOR_SURVEY_COORDINATOR), other.pk, "INS-CHECKIN")
    assert submissions.list_own_surveys(user).items == []
    with pytest.raises(NotFoundError):
        submissions.submit_own_survey(user, survey.pk, V1, ANSWERS)


@pytest.mark.security_authz
def test_staff_cannot_answer_for_a_graduate() -> None:
    _, row = new_graduate(new_school())
    admin = staff(Role.SYSTEM_ADMIN)
    survey = submissions.assign_survey(admin, row.pk, "INS-CHECKIN")
    with pytest.raises(NotFoundError):
        submissions.submit_own_survey(admin, survey.pk, V1, ANSWERS)


@pytest.mark.security_authz
def test_expired_access_is_refused_before_ownership_counts(stored_files: InMemoryFiles) -> None:
    user, row = new_graduate(new_school(), **expired())
    survey = submissions.assign_survey(staff(Role.SYSTEM_ADMIN), row.pk, "INS-CHECKIN")
    for call in (
        lambda: submissions.list_own_surveys(user),
        lambda: submissions.submit_own_survey(user, survey.pk, V1, ANSWERS),
        lambda: submissions.submit_own_transcript(user, transcript(stored_files, user)),
    ):
        with pytest.raises(CompartmentRequiredError):
            call()


def test_a_due_date_in_the_past_and_an_unknown_survey_are_refused() -> None:
    row, admin = new_beneficiary(new_school()), staff(Role.SYSTEM_ADMIN)
    with pytest.raises(ValidationError):
        submissions.assign_survey(admin, row.pk, "INS-CHECKIN", due_on=timezone.localdate() - timedelta(days=1))
    with pytest.raises(NotFoundError):
        submissions.assign_survey(admin, row.pk, "INS-NOPE")


@pytest.mark.security_authz
def test_staff_notes_never_reach_the_graduate(stored_files: InMemoryFiles) -> None:
    school = new_school()
    user, row = new_graduate(school)
    mentor = staff(Role.SCHOLARSHIP_COORDINATOR, school)
    survey = submissions.assign_survey(mentor, row.pk, "INS-CHECKIN")
    sent = submissions.submit_own_transcript(user, transcript(stored_files, user))
    submissions.add_survey_note(mentor, survey.pk, "SECRET survey remark")
    submissions.add_transcript_note(mentor, sent.pk, "SECRET transcript remark")
    assert len(submissions.list_survey_notes(mentor, survey.pk).items) == 1
    assert len(submissions.list_transcript_notes(mentor, sent.pk).items) == 1
    client = signed_in(user)
    for path in ("me/surveys", "me/transcripts", "me/beneficiary", "me/threads"):
        response = client.get(f"/api/v1/{path}")
        assert response.status_code == 200
        assert "SECRET" not in response.content.decode()
        assert "note" not in response.content.decode()
    for path in (f"surveys/{survey.pk}/notes", f"transcripts/{sent.pk}/notes", f"surveys/{survey.pk}"):
        assert client.get(f"/api/v1/{path}").status_code == 403


@pytest.mark.security_authz
def test_a_graduate_who_is_also_staff_does_not_read_notes_about_themself() -> None:
    school = new_school()
    user, row = new_graduate(school)
    with rls_transaction(SYSTEM_CONTEXT):
        portal = RoleGrant.objects.get(user=user)
    admin = give(user, Role.SYSTEM_ADMIN)
    survey = submissions.assign_survey(staff(Role.SYSTEM_ADMIN), row.pk, "INS-CHECKIN")
    submissions.add_survey_note(staff(Role.SYSTEM_ADMIN), survey.pk, "About you")
    with under(admin):
        assert submissions.list_surveys(user).items == []
        with pytest.raises(NotFoundError):
            submissions.list_survey_notes(user, survey.pk)
    with under(portal):
        assert [item.pk for item in submissions.list_own_surveys(user).items] == [survey.pk]


# Transcripts


@pytest.mark.usefixtures("production_database")
def test_a_returned_transcript_can_be_sent_again(stored_files: InMemoryFiles) -> None:
    school = new_school()
    user, _ = new_graduate(school)
    sent = submissions.submit_own_transcript(user, transcript(stored_files, user))
    with pytest.raises(ConflictError):
        submissions.submit_own_transcript(user, transcript(stored_files, user))
    coordinator = staff(Role.SCHOLARSHIP_COORDINATOR, school)
    returned = submissions.review_transcript(coordinator, sent.pk, V1, return_reason="Page two is missing")
    assert (returned.status, returned.reviewed_by_id) == ("returned", coordinator.pk)
    again = submissions.submit_own_transcript(user, transcript(stored_files, user))
    assert submissions.review_transcript(coordinator, again.pk, V1).status == "verified"
    with pytest.raises(ConflictError):
        submissions.review_transcript(coordinator, again.pk, ExpectedVersion(2))
    withdrawn = submissions.review_transcript(coordinator, again.pk, ExpectedVersion(2), return_reason="Wrong person")
    assert withdrawn.status == "returned"
    with pytest.raises(ConflictError):
        submissions.review_transcript(coordinator, again.pk, ExpectedVersion(3), return_reason="Again")


def test_a_year_out_of_range_is_refused(stored_files: InMemoryFiles) -> None:
    user, _ = new_graduate(new_school())
    for year in (1999, timezone.localdate().year + 1):
        with pytest.raises(ValidationError):
            submissions.submit_own_transcript(user, transcript(stored_files, user, year))


def test_a_document_is_attached_only_when_its_owner_uploaded_it(stored_files: InMemoryFiles) -> None:
    user, _ = new_graduate(new_school())
    mine, theirs = stored_files.upload(user.pk), stored_files.upload(new_account().pk)

    def attach(document_id: uuid.UUID) -> submissions.TranscriptDetails:
        return submissions.TranscriptDetails("Example College", 2025, AcademicPeriod.FULL_YEAR, document_id=document_id)

    set_transcript_files(None)
    with pytest.raises(ValidationError):
        submissions.submit_own_transcript(user, attach(mine))
    set_transcript_files(stored_files)
    with pytest.raises(ValidationError):
        submissions.submit_own_transcript(user, attach(theirs))
    sent = submissions.submit_own_transcript(user, attach(mine))
    assert (sent.document_id, sent.file_name) == (mine, "transcript.pdf")


@pytest.mark.security_authz
def test_only_those_who_act_on_a_survey_or_transcript_remark_on_it(stored_files: InMemoryFiles) -> None:
    school = new_school()
    user, row = new_graduate(school)
    survey = submissions.assign_survey(staff(Role.SYSTEM_ADMIN), row.pk, "INS-CHECKIN")
    sent = submissions.submit_own_transcript(user, transcript(stored_files, user))
    steward, reviewer = staff(Role.RECORDS_STEWARD, school), staff(Role.SCHOLARSHIP_REVIEWER, school)
    assert submissions.list_survey_notes(steward, survey.pk).items == []
    assert submissions.list_transcript_notes(reviewer, sent.pk).items == []
    with pytest.raises(PermissionDeniedError):
        submissions.add_survey_note(steward, survey.pk, "Read only")
    with pytest.raises(PermissionDeniedError):
        submissions.add_transcript_note(reviewer, sent.pk, "Read only")
    assert submissions.add_transcript_note(steward, sent.pk, "Checked").author_id == steward.pk


def test_an_archived_beneficiarys_surveys_and_transcripts_are_closed(stored_files: InMemoryFiles) -> None:
    user, row = new_graduate(new_school())
    admin = staff(Role.SYSTEM_ADMIN)
    survey = submissions.assign_survey(admin, row.pk, "INS-CHECKIN")
    sent = submissions.submit_own_transcript(user, transcript(stored_files, user))
    records.archive_beneficiary(admin, row.pk, V1, "Left")
    for call in (
        lambda: submissions.add_survey_note(admin, survey.pk, "Late"),
        lambda: submissions.add_transcript_note(admin, sent.pk, "Late"),
        lambda: submissions.review_transcript(admin, sent.pk, V1),
    ):
        with pytest.raises(ConflictError):
            call()


def test_versions_of_a_term_are_read_page_by_page() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    record = add_term(steward, row)
    for revision in range(1, 5):
        record = academic.correct_academic_record(
            steward, row.pk, record.pk, ExpectedVersion(revision), FORM_2, "Checked again"
        )
    client, path = signed_in(steward), f"/api/v1/education/{row.pk}/records/{record.pk}/versions?limit=2"
    found: list[int] = []
    cursor: str | None = ""
    while cursor is not None:
        page = client.get(f"{path}&cursor={cursor}" if cursor else path).json()
        found += [item["version"] for item in page["items"]]
        cursor = page["next_cursor"]
    assert found == [5, 4, 3, 2, 1]


@pytest.mark.security_authz
def test_only_its_author_or_a_steward_archives_an_observation() -> None:
    school = new_school()
    row, author = new_beneficiary(school), staff(Role.SCHOOL_LIAISON, school)

    def observe() -> uuid.UUID:
        details = observations.ObservationDetails(ObservationTone.NEUTRAL, "Seen", ObservationAudience.TEACHERS)
        return observations.add_observation(author, row.pk, details).pk

    seen = observe()
    with pytest.raises(PermissionDeniedError):
        observations.archive_observation(staff(Role.SCHOLARSHIP_COORDINATOR, school), row.pk, seen, V1, "Not mine")
    for person in (author, staff(Role.RECORDS_STEWARD, school)):
        assert observations.archive_observation(person, row.pk, observe(), V1, "Mistake").archived_at is not None
    records.archive_beneficiary(staff(Role.SYSTEM_ADMIN), row.pk, V1, "Left")
    with pytest.raises(ConflictError):
        observations.archive_observation(author, row.pk, seen, V1, "Late")


# API


def test_the_api_records_and_corrects_a_term() -> None:
    steward = staff(Role.RECORDS_STEWARD)
    row, client = new_beneficiary(new_school()), signed_in(steward)
    path = f"/api/v1/education/{row.pk}/records"
    body = {"academic_year": "2025", "term": "Term 1", "level": "Form 2", "grade_points": "8.50"}
    made = send(client, path, body)
    assert made.status_code == 201, made.content
    assert (made["ETag"], made.json()["grade_points"]) == ('"1"', "8.50")
    assert [r["recorded_by_name"] for r in client.get(path).json()["items"]] == [steward.display_name]
    fix = f"{path}/{made.json()['id']}/correct"
    change = {"level": "Form 3", "reason": "Wrong form"}
    assert send(client, fix, change).status_code == 428
    assert send(client, fix, change, version=4).status_code == 412
    assert send(client, fix, change, version=1).json()["version"] == 2
    assert len(client.get(f"{path}/{made.json()['id']}/versions").json()["items"]) == 2
    for bad in ({"grade_points": "8.555"}, {"position": 9, "total_in_class": 3}, {"academic_year": "abc"}):
        assert send(client, path, {**body, "term": "Term 2", **bad}).status_code == 400, bad


def test_the_api_takes_a_survey_from_assignment_to_answers() -> None:
    user, row = new_graduate(new_school())
    office, portal = signed_in(staff(Role.SYSTEM_ADMIN)), signed_in(user)
    made = send(office, "/api/v1/surveys", {"beneficiary_id": str(row.pk), "instrument_id": "INS-CHECKIN"})
    assert made.status_code == 201, made.content
    (mine,) = portal.get("/api/v1/me/surveys").json()["items"]
    assert [question["id"] for question in mine["questions"]] == ["work", "goal", "support"]
    assert not {"assigned_by_id", "beneficiary_id"} & set(mine)
    path = f"/api/v1/me/surveys/{mine['id']}/submit"
    assert send(portal, path, {"answers": ANSWERS}).status_code == 428
    first = send(portal, path, {"answers": ANSWERS}, version=1, key="once")
    again = send(portal, path, {"answers": ANSWERS}, version=1, key="once")
    assert (first.status_code, again.json()) == (200, first.json())
    assert (
        office.get(f"/api/v1/surveys?beneficiary_id={row.pk}&status=submitted").json()["items"][0]["answers"] == ANSWERS
    )


def test_the_api_refuses_a_transcript_with_no_file_or_two(settings: Any) -> None:
    user, _ = new_graduate(new_school())
    client = signed_in(user)
    body = {"institution": "Example College", "year": 2025, "period": "Semester 1"}
    file = {"name": "t.pdf", "size": 10, "content_type": "application/pdf"}
    assert send(client, "/api/v1/me/transcripts", body).status_code == 400
    both = {**body, "file": file, "document_id": str(uuid.uuid4())}
    assert send(client, "/api/v1/me/transcripts", both).status_code == 400
    for bad in ({"name": "../t.pdf"}, {"content_type": "text/html"}, {"size": 0}, {"path": "x"}):
        assert send(client, "/api/v1/me/transcripts", {**body, "file": {**file, **bad}}).status_code == 400
    # What the browser says about a file proves nothing, so only development takes its word.
    assert send(client, "/api/v1/me/transcripts", {**body, "file": file}).status_code == 400
    settings.DEBUG = True
    assert send(client, "/api/v1/me/transcripts", {**body, "file": file}).status_code == 201
