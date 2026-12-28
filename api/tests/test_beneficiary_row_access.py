"""What the database itself refuses, whatever the services do. Runs as a role without BYPASSRLS."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from functools import partial
from importlib import import_module
from typing import Any, cast

import pytest
from django.apps import apps
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import Model
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import (
    AdultDataConsentRecord,
    Beneficiary,
    BeneficiaryMergeRequest,
    BeneficiaryObservation,
    BeneficiarySponsorshipConsent,
    BeneficiaryStatusHistory,
    FamilyMember,
    FamilyNote,
    MajorityTransitionCase,
)
from apps.beneficiaries.services import merges
from apps.donors.models import ApprovedSponsorshipCard
from apps.education.models import (
    AcademicRecord,
    GraduateProfile,
    SurveyStaffNote,
    SurveySubmission,
    TranscriptStaffNote,
    TranscriptSubmission,
)
from apps.finance.models import MissionAllocation
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import ORGANIZATION_SCOPE_FORBIDDEN_ROLES, Role
from apps.identity.models import AppUser, RoleGrant
from apps.messaging.models import MessageThread, ThreadInboxState, ThreadMessage, chat
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.adapters.fact_sources import FactSubject, resolve_facts
from apps.scholarships.models import BeneficiaryFactAttestation, ScholarshipApplication
from apps.scholarships.services import applications
from apps.schools.models import School
from apps.surveys.models import SurveyAssignment
from apps.surveys.models import SurveySubmission as CampaignSubmission
from apps.workspaces.domain.sharing import ContactChannel
from apps.workspaces.models import BeneficiaryContactLoad
from apps.workspaces.services import coordination
from tests.conftest import PROBE_ROLE, as_probe, context_of
from tests.donors.support import ended_sponsorship
from tests.finance.support import a_student, new_treasury
from tests.people import (
    expired,
    give,
    new_account,
    new_beneficiary,
    new_graduate,
    new_school,
    on_server_database,
    staff,
)
from tests.scholarships.support import attest, new_office
from tests.surveys.support import World
from tests.workspaces.support import Team

pytestmark = [pytest.mark.production_database, pytest.mark.django_db, pytest.mark.usefixtures("probe_role")]

APPEND_ONLY = [
    "beneficiaries_adultdataconsentrecord",
    "beneficiaries_beneficiarystatushistory",
    "education_academicrecord",
    "messaging_threadmessage",
]
# Every table about a beneficiary, with the action whose roles may read it.
READERS: dict[type[Model], Action] = {
    Beneficiary: Action.BENEFICIARY_VIEW,
    BeneficiaryStatusHistory: Action.BENEFICIARY_VIEW,
    FamilyMember: Action.BENEFICIARY_VIEW_FAMILY,
    BeneficiaryMergeRequest: Action.BENEFICIARY_VIEW,
    AcademicRecord: Action.EDUCATION_VIEW,
    GraduateProfile: Action.EDUCATION_VIEW,
    SurveySubmission: Action.SURVEY_VIEW,
    SurveyStaffNote: Action.SURVEY_VIEW,
    TranscriptSubmission: Action.TRANSCRIPT_VIEW,
    TranscriptStaffNote: Action.TRANSCRIPT_VIEW,
    MessageThread: Action.THREAD_VIEW,
    ThreadMessage: Action.THREAD_VIEW,
    MajorityTransitionCase: Action.MAJORITY_VIEW,
    AdultDataConsentRecord: Action.MAJORITY_VIEW,
}
STAFF_ONLY: list[type[Model]] = [
    BeneficiaryStatusHistory,
    FamilyMember,
    FamilyNote,
    BeneficiaryObservation,
    BeneficiaryMergeRequest,
    AcademicRecord,
    GraduateProfile,
    SurveyStaffNote,
    TranscriptStaffNote,
]
OWNED: list[type[Model]] = [
    Beneficiary,
    SurveySubmission,
    TranscriptSubmission,
    MessageThread,
    ThreadMessage,
    MajorityTransitionCase,
    AdultDataConsentRecord,
]
EVERYTHING = [*STAFF_ONLY, *OWNED]


@pytest.fixture(autouse=True)
def _production_database_only() -> None:
    if not on_server_database():
        pytest.skip("Needs the production database engine")


def fill(row: Beneficiary) -> dict[type[Model], Model]:
    """One row about ``row`` in every table."""
    with rls_transaction(SYSTEM_CONTEXT):
        author = new_account()
        day = timezone.localdate()
        survey = SurveySubmission.objects.create(
            beneficiary=row, instrument_id="INS-CHECKIN", instrument_version=2, assigned_on=day, assigned_by=author
        )
        transcript = TranscriptSubmission.objects.create(
            beneficiary=row,
            institution="Example College",
            year=2025,
            period="Semester 1",
            file_name="t.pdf",
            file_size=1,
            file_type="application/pdf",
            uploaded_on=day,
        )
        thread = MessageThread.objects.create(beneficiary=row, subject="Hello", created_by=author)
        rows: list[Model] = [
            row,
            survey,
            transcript,
            thread,
            BeneficiaryStatusHistory.objects.create(
                beneficiary=row, to_status="Active", effective_on=day, changed_by=author
            ),
            FamilyMember.objects.create(
                beneficiary=row, full_name="Zawadi Example", relationship="Aunt", created_by=author
            ),
            FamilyNote.objects.create(beneficiary=row, body="Note", audience="all_staff", noted_on=day, author=author),
            BeneficiaryObservation.objects.create(
                beneficiary=row, title="Seen", tone="neutral", audience="staff", observed_on=day, author=author
            ),
            BeneficiaryMergeRequest.objects.create(
                source=row,
                target=new_beneficiary(row.school),
                source_version=1,
                target_version=1,
                reason="Same",
                requested_by=author,
            ),
            AcademicRecord.objects.create(
                beneficiary=row,
                academic_year="2025",
                term="Term 1",
                level="Form 2",
                recorded_on=day,
                recorded_by=author,
            ),
            GraduateProfile.objects.create(beneficiary=row, updated_by=author),
            SurveyStaffNote.objects.create(survey=survey, body="Note", author=author),
            TranscriptStaffNote.objects.create(transcript=transcript, body="Note", author=author),
            ThreadMessage.objects.create(
                thread=thread, author=author, from_staff=True, body="Hello", sealed_for=row.pk
            ),
            MajorityTransitionCase.objects.create(beneficiary=row, adult_user=row.user),
            AdultDataConsentRecord.objects.create(
                beneficiary=row,
                user=row.user or author,
                purpose_code="programme_contact",
                policy_version_code="adult-consent-1",
                consent_action="declined",
            ),
        ]
    return {type(item): item for item in rows}


def seen_by(user: AppUser | None, rows: dict[type[Model], Model], chosen: RoleGrant | None = None) -> set[type[Model]]:
    with as_probe(context_of(user, chosen) if user else None):
        return {model for model, row in rows.items() if model._default_manager.filter(pk=row.pk).exists()}


def refused(statement: Callable[[], object], user: AppUser | None) -> None:
    with pytest.raises(DatabaseError), as_probe(context_of(user) if user else None), transaction.atomic():
        statement()


def test_every_table_enables_and_forces_row_level_security() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT relname, relrowsecurity AND relforcerowsecurity,
                   EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid)
            FROM pg_class c
            WHERE relkind IN ('r', 'p') AND NOT relispartition AND relnamespace = 'public'::regnamespace
              AND relname ~ '^(schools|beneficiaries|education|messaging)_'
            """
        )
        rows = cursor.fetchall()
    # Who reads the tables of conversations depends on more than a role, so they have tests of their own.
    messaging = apps.get_app_config("messaging").get_models()
    conversations = {model._meta.db_table for model in messaging if model.__module__ == chat.__name__}
    others = {"schools_school", "messaging_threadinboxstate", BeneficiarySponsorshipConsent._meta.db_table}
    known = {model._meta.db_table for model in EVERYTHING} | conversations | others
    assert {name for name, _, _ in rows} == known
    assert [name for name, forced, has_policy in rows if not (forced and has_policy)] == []


@pytest.mark.security_authz
def test_each_role_reads_exactly_the_tables_the_server_rules_allow() -> None:
    school, elsewhere = new_school(), new_school()
    rows = fill(new_beneficiary(school))
    # A donor never holds access at a school. Their own tests show that they read none of these rows.
    for role in set(Role) - {Role.DONOR_PARTNER}:
        expected = {model for model, action in READERS.items() if role in RULES[action].roles}
        assert seen_by(staff(role, school), rows) & set(READERS) == expected, role
        assert seen_by(staff(role, elsewhere), rows) == set(), role
        assert seen_by(staff(role, school, **expired()), rows) == set(), role
        if role not in ORGANIZATION_SCOPE_FORBIDDEN_ROLES:
            assert seen_by(staff(role), rows) & set(READERS) == expected, role


@pytest.mark.security_authz
def test_no_actor_and_an_account_without_grants_see_nothing() -> None:
    rows = fill(new_beneficiary(new_school()))
    assert seen_by(None, rows) == seen_by(new_account(), rows) == set()


@pytest.mark.security_authz
def test_a_graduate_reads_their_own_rows_and_nothing_staff_wrote_about_them() -> None:
    school = new_school()
    user, own = new_graduate(school)
    neighbour, _ = new_graduate(school)
    rows = fill(own)
    assert seen_by(user, rows) == set(OWNED)
    assert seen_by(neighbour, rows) == set()


@pytest.mark.security_authz
def test_ownership_needs_a_live_grant() -> None:
    user, own = new_graduate(new_school(), **expired())
    assert seen_by(user, fill(own)) == set()


@pytest.mark.security_authz
def test_a_staff_grant_does_not_open_what_colleagues_wrote_about_its_holder() -> None:
    school = new_school()
    user, own = new_graduate(school)
    with rls_transaction(SYSTEM_CONTEXT):
        portal = RoleGrant.objects.get(user=user)
    admin = give(user, Role.SYSTEM_ADMIN)
    rows, others = fill(own), fill(new_beneficiary(school))
    assert seen_by(user, rows) == seen_by(user, others) == set()
    assert (seen_by(user, rows, portal), seen_by(user, others, portal)) == (set(OWNED), set())
    # What someone is asked and answers as a new adult opens under their portal access alone.
    under_admin = set(OWNED) - {MajorityTransitionCase, AdultDataConsentRecord}
    assert (seen_by(user, rows, admin), seen_by(user, others, admin)) == (under_admin, set(EVERYTHING))
    # Nor what is kept on a duplicate that was merged into their record.
    duplicate = new_beneficiary(school)
    kept = fill(duplicate)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=duplicate.pk).update(
            merged_into=own, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )
    assert seen_by(user, kept, admin) == set()
    assert seen_by(staff(Role.SYSTEM_ADMIN), kept) == set(EVERYTHING)


@pytest.mark.security_authz
def test_a_merged_duplicate_is_read_by_who_covers_the_record_it_belongs_to() -> None:
    old, new = new_school(), new_school()
    duplicate, kept = new_beneficiary(old), new_beneficiary(new)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=duplicate.pk).update(
            merged_into=kept, school=new, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )
    rows: dict[type[Model], Model] = {Beneficiary: duplicate}
    assert seen_by(staff(Role.RECORDS_STEWARD, new), rows) == {Beneficiary}
    assert seen_by(staff(Role.RECORDS_STEWARD, old), rows) == set()
    # The same holds when the function belongs to a role the table's policies bind.
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT CREATE ON SCHEMA public TO {PROBE_ROLE}")
        cursor.execute(f"ALTER FUNCTION app_is_staff_over(uuid, text[]) OWNER TO {PROBE_ROLE}")
    assert seen_by(staff(Role.RECORDS_STEWARD, new), rows) == {Beneficiary}
    assert seen_by(staff(Role.RECORDS_STEWARD, old), rows) == set()


@pytest.mark.security_authz
def test_the_helper_leaves_the_caller_outside_system_context() -> None:
    row, reader = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    with as_probe(context_of(reader)), connection.cursor() as cursor:
        cursor.execute("SELECT app_is_staff_over(%s, ARRAY['Records steward']), app_is_system()", [row.pk])
        assert cursor.fetchone() == (True, False)
        cursor.execute("SELECT app_is_staff_over(%s, ARRAY['Records steward'])", [uuid.uuid4()])
        assert cursor.fetchone() == (False,)


def test_every_function_here_fixes_where_it_looks_names_up() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT proname, prosecdef, proconfig FROM pg_proc
            WHERE proname IN ('app_is_staff_over', 'app_refuse_column_change', 'beneficiaries_guard_account_link')
            ORDER BY proname
            """
        )
        path = ["search_path=pg_catalog, public"]
        assert cursor.fetchall() == [
            ("app_is_staff_over", True, ["search_path=pg_catalog, public, pg_temp"]),
            ("app_refuse_column_change", False, path),
            ("beneficiaries_guard_account_link", False, path),
        ]


@pytest.mark.security_authz
def test_reading_a_survey_or_transcript_does_not_let_someone_remark_on_it() -> None:
    school = new_school()
    rows = fill(new_beneficiary(school))
    survey = cast(SurveySubmission, rows[SurveySubmission])
    transcript = cast(TranscriptSubmission, rows[TranscriptSubmission])
    steward, reviewer = staff(Role.RECORDS_STEWARD, school), staff(Role.SCHOLARSHIP_REVIEWER, school)
    refused(lambda: SurveyStaffNote.objects.create(survey=survey, body="Mine", author=steward), steward)
    refused(lambda: TranscriptStaffNote.objects.create(transcript=transcript, body="Mine", author=reviewer), reviewer)
    coordinator = staff(Role.SCHOLARSHIP_COORDINATOR, school)
    with as_probe(context_of(coordinator)):
        assert SurveyStaffNote.objects.create(survey=survey, body="Mine", author=coordinator).pk
        assert TranscriptStaffNote.objects.create(transcript=transcript, body="Mine", author=coordinator).pk


@pytest.mark.security_authz
def test_only_the_author_or_a_steward_changes_a_note() -> None:
    school = new_school()
    rows = fill(new_beneficiary(school))
    coordinator = staff(Role.SCHOLARSHIP_COORDINATOR, school)
    for model in (FamilyNote, BeneficiaryObservation):
        found = model._default_manager.filter(pk=rows[model].pk)
        with as_probe(context_of(coordinator)):
            assert found.exists()
            assert found.update(version=2) == 0
        with rls_transaction(SYSTEM_CONTEXT):
            own = model._default_manager.get(pk=rows[model].pk)
            own.pk, own.author = uuid.uuid4(), coordinator
            own.save(force_insert=True)
        with as_probe(context_of(coordinator)):
            assert model._default_manager.filter(pk=own.pk).update(version=2) == 1


@pytest.mark.security_authz
def test_a_graduate_cannot_write_outside_their_own_portal() -> None:
    school = new_school()
    user, own = new_graduate(school)
    other = new_beneficiary(school)
    rows, theirs = fill(own), fill(other)
    day = timezone.localdate()
    survey, own_thread, thread = rows[SurveySubmission], rows[MessageThread], theirs[MessageThread]
    assert isinstance(survey, SurveySubmission)
    assert isinstance(own_thread, MessageThread)
    assert isinstance(thread, MessageThread)
    refused(lambda: SurveyStaffNote.objects.create(survey=survey, body="Mine", author=user), user)
    message = {"author": user, "body": "Hi", "sealed_for": uuid.uuid4()}
    refused(lambda: ThreadMessage.objects.create(thread=thread, from_staff=False, **message), user)
    refused(lambda: ThreadMessage.objects.create(thread=own_thread, from_staff=True, **message), user)
    refused(lambda: ThreadInboxState.objects.create(thread=thread, user=user), user)
    refused(
        lambda: FamilyMember.objects.create(
            beneficiary=own, full_name="Zawadi Example", relationship="Aunt", created_by=user
        ),
        user,
    )
    refused(
        lambda: AcademicRecord.objects.create(
            beneficiary=own, academic_year="2025", term="Term 3", level="Form 2", recorded_on=day, recorded_by=user
        ),
        user,
    )
    with as_probe(context_of(user)):
        assert Beneficiary.objects.filter(pk=own.pk).update(county="Kisumu") == 0
        assert TranscriptSubmission.objects.update(status="verified", reviewed_by=user) == 0


@pytest.mark.security_authz
def test_staff_cannot_write_into_another_school_or_under_another_name() -> None:
    mine, other = new_school(), new_school()
    steward = staff(Role.RECORDS_STEWARD, mine)
    row, hidden = new_beneficiary(mine), new_beneficiary(other)
    day = timezone.localdate()

    def note(target: Beneficiary, author: AppUser) -> FamilyNote:
        return FamilyNote.objects.create(
            beneficiary=target, body="Note", audience="all_staff", noted_on=day, author=author
        )

    refused(lambda: note(hidden, steward), steward)
    refused(lambda: note(row, new_account()), steward)
    refused(lambda: Beneficiary.objects.filter(pk=row.pk).update(school=other), steward)
    refused(lambda: Beneficiary.objects.filter(pk=row.pk).update(user=steward), steward)
    with as_probe(context_of(steward)):
        assert Beneficiary.objects.filter(pk=hidden.pk).update(county="Kisumu") == 0
        assert School.objects.filter(pk=other.pk).update(county="Kisumu") == 0
        assert note(row, steward).pk


@pytest.mark.security_authz
def test_changing_a_note_cannot_widen_who_reads_it_or_who_wrote_it() -> None:
    school = new_school()
    rows, other = fill(new_beneficiary(school)), new_beneficiary(school)
    steward, liaison = staff(Role.RECORDS_STEWARD, school), staff(Role.SCHOOL_LIAISON, school)
    for model in (FamilyNote, BeneficiaryObservation):
        found = model._default_manager.filter(pk=rows[model].pk)
        for change in (
            {"audience": "private" if model is FamilyNote else "teachers"},
            {"author": steward},
            {"beneficiary": other},
        ):
            refused(partial(found.update, **change), steward)
        with as_probe(context_of(steward)):
            assert found.update(version=2) == 1
    with as_probe(context_of(liaison)):
        # Without a condition the database asks only the rule for updates, not the one for reads.
        assert BeneficiaryObservation.objects.update(version=9) == 0


@pytest.mark.security_authz
def test_deciding_a_merge_takes_the_right_role_and_keeps_who_asked() -> None:
    school = new_school()
    item = fill(new_beneficiary(school))[BeneficiaryMergeRequest]
    found = BeneficiaryMergeRequest.objects.filter(pk=item.pk)

    def approve(user: AppUser) -> int:
        return found.update(status="approved", approved_by=user, decided_at=timezone.now())

    coordinator, steward = staff(Role.SCHOLARSHIP_COORDINATOR), staff(Role.RECORDS_STEWARD)
    refused(lambda: approve(coordinator), coordinator)
    refused(lambda: found.update(requested_by=coordinator), steward)
    with as_probe(context_of(steward)):
        assert approve(steward) == 1
        assert found.update(status="lapsed", approved_by=None) == 0, "a decision is final"


@pytest.mark.security_authz
def test_only_those_who_link_accounts_change_the_linked_account() -> None:
    school = new_school()
    row, account = new_beneficiary(school), new_account()
    coordinator, steward = staff(Role.SCHOLARSHIP_COORDINATOR), staff(Role.RECORDS_STEWARD)
    found = Beneficiary.objects.filter(pk=row.pk)
    refused(lambda: found.update(user=account), coordinator)
    with as_probe(context_of(steward)):
        assert found.update(user=account) == 1


@pytest.mark.security_authz
def test_a_merged_duplicate_and_what_a_graduate_was_sent_stay_as_they_were() -> None:
    school = new_school()
    user, own = new_graduate(school)
    rows, admin = fill(own), staff(Role.SYSTEM_ADMIN)
    duplicate = new_beneficiary(school)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=duplicate.pk).update(
            merged_into=own, archived_at=timezone.now(), archive_reason="Merged as a duplicate."
        )
    with as_probe(context_of(admin)):
        assert Beneficiary.objects.filter(pk=duplicate.pk).update(county="Kisumu") == 0
    refused(lambda: Beneficiary.objects.filter(pk=own.pk).update(merged_into=duplicate), admin)
    survey, thread = rows[SurveySubmission], rows[MessageThread]
    sent = {"status": "submitted", "submitted_at": timezone.now()}
    refused(
        lambda: SurveySubmission.objects.filter(pk=survey.pk).update(due_on=None, instrument_version=1, **sent), user
    )
    refused(lambda: MessageThread.objects.filter(pk=thread.pk).update(subject="Other"), user)
    with as_probe(context_of(user)):
        assert SurveySubmission.objects.filter(pk=survey.pk).update(**sent) == 1


def test_a_merge_leaves_nothing_behind_but_append_only_history() -> None:
    school = new_school()
    account = new_account()
    give(account, Role.GRADUATE, school)
    source = new_beneficiary(school, stage=BeneficiaryStage.COLLEGE.value, user=account)
    target = new_beneficiary(school, stage=BeneficiaryStage.COLLEGE.value)
    kept = merges.tables_about_a_beneficiary()
    office = new_office()
    case = applications.create_application(
        office.coordinator,
        as_graduate=False,
        cycle_id=office.cycle.pk,
        graduate_id=source.pk,
        course_label="BSc Law",
        now=timezone.now(),
    )
    paid = new_treasury().paid(a_student(source))
    team = Team()
    coordination.record_contacts(
        team.member,
        team.place.pk,
        [source.pk],
        channel=ContactChannel.CALL,
        contact_on=timezone.localdate(),
        now=timezone.now(),
    )
    with rls_transaction(SYSTEM_CONTEXT):
        contact = BeneficiaryContactLoad.objects.get()
    ended = ended_sponsorship(source)
    asked = World(school, staff(Role.LEADERSHIP_COORDINATOR), timezone.now(), [(account, source)])
    campaign = asked.opened()
    asked.send(campaign, {"studying": "no"})
    with rls_transaction(SYSTEM_CONTEXT):
        assignment = SurveyAssignment.objects.get(campaign=campaign)
        answers = CampaignSubmission.objects.get(campaign=campaign)
    rows: dict[type[Model], Model] = {
        **fill(source),
        type(case): case,
        type(paid): paid,
        type(contact): contact,
        SurveyAssignment: assignment,
        type(answers): answers,
        BeneficiaryFactAttestation: attest(office.coordinator, source.pk),
        **ended,
    }
    assert kept <= set(rows), "give the new table a row in fill() and a merge step"
    with rls_transaction(SYSTEM_CONTEXT):
        BeneficiaryMergeRequest.objects.all().delete()
    item = merges.request_merge(
        staff(Role.RECORDS_STEWARD), source.pk, target.pk, source_version=1, target_version=1, reason="Same"
    )
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)
    with rls_transaction(SYSTEM_CONTEXT):
        left = {model for model in kept if model._default_manager.filter(beneficiary=source).exists()}
    # A case, a paid allocation, an attested fact, what an adult agreed to and the answers to a survey stay under the
    # record they were made for, whose key seals their text.
    assert left == {
        BeneficiaryStatusHistory,
        AcademicRecord,
        ScholarshipApplication,
        MissionAllocation,
        AdultDataConsentRecord,
        BeneficiarySponsorshipConsent,
        ApprovedSponsorshipCard,
        SurveyAssignment,
        CampaignSubmission,
        BeneficiaryFactAttestation,
    }
    person = FactSubject(target.pk)
    assert resolve_facts([person])[person]["attestation.fee_need_band"].value == "full"


@pytest.mark.parametrize(
    ("migration", "digest"),
    [
        ("apps.schools.migrations.0002_row_access", "f94f94e8eb3a1759"),
        # Databases that ran it with another search path get this one from identity 0016.
        ("apps.beneficiaries.migrations.0003_row_access_and_guards", "27d32d1cda4ec30a"),
        ("apps.education.migrations.0002_row_access_and_guards", "18e712ccec9f4d73"),
        ("apps.messaging.migrations.0002_row_access_and_guards", "d5d6889c600e71ba"),
    ],
)
def test_an_applied_migration_keeps_its_rules(migration: str, digest: str) -> None:
    steps = import_module(migration).STEPS
    found = hashlib.sha256(json.dumps(steps).encode()).hexdigest()[:16]
    assert found == digest, "Databases already ran this migration. Change the rules in a new one instead."


def test_the_code_of_a_beneficiary_never_changes() -> None:
    row = new_beneficiary(new_school())
    with pytest.raises(DatabaseError) as caught, rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        Beneficiary.objects.filter(pk=row.pk).update(kh_code="OTHER-1")
    assert getattr(caught.value.__cause__, "sqlstate", "") == "42501"
    with rls_transaction(SYSTEM_CONTEXT):
        assert Beneficiary.objects.filter(pk=row.pk).update(county="Kisumu") == 1


@pytest.mark.parametrize("table", APPEND_ONLY)
@pytest.mark.parametrize("statement", ["UPDATE {t} SET created_at = now()", "DELETE FROM {t}", "TRUNCATE {t} CASCADE"])
def test_history_refuses_update_delete_and_truncate(table: str, statement: str) -> None:
    fill(new_beneficiary(new_school()))
    with connection.cursor() as cursor:
        # The table cannot be altered while foreign-key checks on the new rows are still waiting.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        # The test setup switches these off so that it can empty tables between tests.
        cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER {table}_no_truncate")
    with pytest.raises(DatabaseError) as caught, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(statement.format(t=table))
    assert getattr(caught.value.__cause__, "sqlstate", "") == "42501"


def test_a_correction_stays_on_the_same_beneficiary_and_term() -> None:
    school = new_school()
    first = fill(new_beneficiary(school))[AcademicRecord]
    assert isinstance(first, AcademicRecord)
    common: dict[str, Any] = {
        "supersedes": first,
        "revision": 2,
        "change_reason": "Typo",
        "level": "Form 2",
        "recorded_on": first.recorded_on,
        "recorded_by_id": first.recorded_by_id,
        "academic_year": first.academic_year,
    }
    for wrong in (
        {"beneficiary": new_beneficiary(school), "term": first.term},
        {"beneficiary_id": first.beneficiary_id, "term": "Term 2"},
    ):
        with pytest.raises(IntegrityError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
            AcademicRecord.objects.create(id=uuid.uuid4(), **common, **wrong)


def test_a_school_page_uses_its_index_with_row_level_security_on() -> None:
    schools = [new_school() for _ in range(5)]
    school = schools[0]
    # The planner needs a filled table with fresh figures: on a nearly empty one every index costs the same.
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.bulk_create(
            Beneficiary(school=place, full_name="Baraka Example", stage="Graduate", kh_code=f"PLAN-{index}-{number}")
            for index, place in enumerate(schools)
            for number in range(100)
        )
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE beneficiaries_beneficiary")
    page = Beneficiary.objects.filter(school=school, status="Active").order_by("-created_at", "-id")[:51]
    with as_probe(context_of(staff(Role.RECORDS_STEWARD, school))), connection.cursor() as cursor:
        # A small table may still be read in full, so ask which index the planner is able to use.
        cursor.execute("SET LOCAL enable_seqscan = off")
        cursor.execute("SET LOCAL enable_bitmapscan = off")
        plan = page.explain()
    assert "beneficiaries_school_status" in plan
    assert "Index Cond" in plan
