"""Merging duplicates: who may, when it is refused, what moves and what stays."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.beneficiaries.domain.values import BeneficiaryStatus, NoteAudience
from apps.beneficiaries.models import Beneficiary, BeneficiaryMergeRequest, FamilyMember, FamilyNote
from apps.beneficiaries.services import household, merges, records
from apps.education.models import AcademicRecord, TranscriptSubmission
from apps.education.services import academic, submissions
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.messaging.services import threads
from apps.platform.domain.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.models import AuditEvent, OutboxMessage
from apps.platform.records import ExpectedVersion
from apps.platform.services.audit import _AUDIT_CHAIN_LOCK
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import School
from tests.concurrency import blocked, together
from tests.conftest import under
from tests.people import (
    give,
    graduate_account,
    new_beneficiary,
    new_graduate,
    new_school,
    on_server_database,
    send,
    signed_in,
    staff,
)

application_role = pytest.mark.usefixtures("application_role")
V1 = ExpectedVersion(1)


def ask(actor: AppUser, source: Beneficiary, target: Beneficiary) -> BeneficiaryMergeRequest:
    source, target = current(source), current(target)
    return merges.request_merge(
        actor,
        source.pk,
        target.pk,
        source_version=source.version,
        target_version=target.version,
        reason="Same person",
    )


def current(row: Beneficiary) -> Beneficiary:
    with rls_transaction(SYSTEM_CONTEXT):
        return Beneficiary.objects.get(pk=row.pk)


def merge(source: Beneficiary, target: Beneficiary) -> BeneficiaryMergeRequest:
    item = ask(staff(Role.RECORDS_STEWARD), source, target)
    return merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)


@pytest.mark.django_db
@application_role
class TestMerging:
    def test_rows_that_may_change_move_and_history_stays_readable(self) -> None:
        old, new = new_school(), new_school()
        source, target = new_beneficiary(old, "Baraka Duplicate"), new_beneficiary(new)
        admin = staff(Role.SYSTEM_ADMIN)
        kept = household.add_family_member(admin, target.pk, {"full_name": "Zawadi Example", "relationship": "Aunt"})
        moved = household.add_family_member(admin, source.pk, {"full_name": "Juma Example", "relationship": "Uncle"})
        household.make_primary_contact(admin, target.pk, kept.pk, V1)
        household.make_primary_contact(admin, source.pk, moved.pk, V1)
        household.add_family_note(admin, source.pk, household.NoteDetails("Lives nearby", NoteAudience.ALL_STAFF))
        term = academic.add_academic_record(admin, source.pk, "2025", "Term 1", academic.TermResults("Form 2"))
        thread = threads.open_thread(admin, source.pk, "Welcome", "Hello")
        records.change_status(admin, source.pk, V1, BeneficiaryStatus.ON_HOLD)

        done = merge(source, target)

        gone = current(source)
        assert (gone.merged_into_id, gone.school_id) == (target.pk, new.pk)
        assert gone.archived_at is not None
        assert gone.archived_by_id is not None
        with rls_transaction(SYSTEM_CONTEXT):
            primary = FamilyMember.objects.filter(beneficiary=target, is_primary_contact=True)
            assert [member.pk for member in primary] == [kept.pk]
            assert AcademicRecord.objects.get(pk=term.pk).beneficiary_id == source.pk
            event = AuditEvent.objects.get(action="beneficiary.merge")
            assert OutboxMessage.objects.filter(event_type="beneficiary.merged").count() == 1
            yielded = FamilyMember.objects.get(pk=moved.pk)
        assert yielded.version == 3
        assert done.moved["yielded_primary_contact"] == [str(moved.pk)]
        assert event.metadata["moved"]["family_members"] == 1
        assert event.metadata["left_behind"] == {"beneficiarystatushistory": 1, "academicrecord": 1}
        assert "Juma" not in str(event.metadata)
        assert done.moved["message_threads"] == [str(thread.pk)]
        # Someone who covers only the target's school reads all of it through the target.
        reader = staff(Role.RECORDS_STEWARD, new)
        assert len(household.list_family_members(reader, target.pk).items) == 2
        assert [row.body for row in household.list_family_notes(reader, target.pk).items] == ["Lives nearby"]
        assert [row.to_status for row in records.list_status_history(reader, target.pk).items] == ["On Hold"]
        assert [row.pk for row in academic.list_academic_records(reader, target.pk).items] == [term.pk]
        assert threads.read_thread(reader, thread.pk)[1].items[0].body == "Hello"

    def test_inherited_history_follows_a_later_transfer(self) -> None:
        first, second = new_school(), new_school()
        source, target = new_beneficiary(first), new_beneficiary(first)
        admin = staff(Role.SYSTEM_ADMIN)
        records.change_status(admin, source.pk, V1, BeneficiaryStatus.ON_HOLD)
        merge(source, target)
        version = ExpectedVersion(current(target).version)
        records.update_beneficiary(admin, target.pk, version, {"school_id": second.pk})
        assert len(records.list_status_history(staff(Role.RECORDS_STEWARD, second), target.pk).items) == 1

    def test_a_linked_account_moves_to_the_record_that_is_kept(self) -> None:
        school = new_school()
        user, source = new_graduate(school)
        target = new_beneficiary(school)
        client = signed_in(staff(Role.SYSTEM_ADMIN))
        ask(staff(Role.RECORDS_STEWARD), source, target)
        (waiting,) = client.get("/api/v1/beneficiary-merge-requests").json()["items"]
        assert (waiting["source"]["has_account"], waiting["target"]["has_account"]) == (True, False)
        approved = send(client, f"/api/v1/beneficiary-merge-requests/{waiting['id']}/approve")
        assert approved.status_code == 200, approved.content
        with rls_transaction(SYSTEM_CONTEXT):
            event = AuditEvent.objects.get(action="beneficiary.merge")
        assert event.metadata["account_id"] == str(user.pk)
        assert (current(source).user_id, current(target).user_id) == (None, user.pk)
        assert records.get_own_beneficiary(user).pk == target.pk

    @pytest.mark.security_authz
    def test_moving_a_linked_account_takes_the_authority_to_link_it(self) -> None:
        school = new_school()
        user, source = new_graduate(school)
        target = new_beneficiary(school)
        item = ask(staff(Role.RECORDS_STEWARD), source, target)
        with pytest.raises(PermissionDeniedError):
            merges.approve_merge(staff(Role.LEADERSHIP_COORDINATOR), item.pk)
        # The account also works here, so linking it takes organization-wide authority.
        give(user, Role.SCHOOL_LIAISON, school)
        with pytest.raises(ConflictError, match="Unlink it"):
            merges.approve_merge(staff(Role.RECORDS_STEWARD, school), item.pk)
        assert current(source).user_id == user.pk
        with rls_transaction(SYSTEM_CONTEXT):
            AppUser.objects.filter(pk=user.pk).update(is_active=False)
        with pytest.raises(ConflictError, match="Unlink it"):
            merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)
        with rls_transaction(SYSTEM_CONTEXT):
            AppUser.objects.filter(pk=user.pk).update(is_active=True)
        merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)
        assert current(target).user_id == user.pk

    def test_two_transcripts_for_one_period_are_settled_before_a_merge(self) -> None:
        school = new_school()
        source, target = new_beneficiary(school), new_beneficiary(school)
        common: dict[str, Any] = {
            "institution": "Example College",
            "file_name": "t.pdf",
            "file_size": 1,
            "file_type": "application/pdf",
            "uploaded_on": "2026-01-01",
        }
        with rls_transaction(SYSTEM_CONTEXT):
            TranscriptSubmission.objects.create(beneficiary=target, year=2025, period="Semester 1", **common)
        steward = staff(Role.RECORDS_STEWARD)
        item = ask(steward, source, target)
        with rls_transaction(SYSTEM_CONTEXT):
            same = TranscriptSubmission.objects.create(beneficiary=source, year=2025, period="Semester 1", **common)
            free = TranscriptSubmission.objects.create(beneficiary=source, year=2025, period="Semester 2", **common)
        with pytest.raises(ConflictError, match="Semester 1 2025"):
            merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)
        with pytest.raises(ConflictError, match="Semester 1 2025"):
            ask(steward, source, target)
        submissions.review_transcript(steward, same.pk, V1)
        submissions.review_transcript(steward, same.pk, ExpectedVersion(2), return_reason="A duplicate")
        done = merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)
        assert set(done.moved["transcripts"]) == {str(same.pk), str(free.pk)}
        assert len(submissions.list_transcripts(steward, beneficiary_id=target.pk).items) == 3

    def test_two_results_for_one_term_are_settled_before_a_merge(self) -> None:
        school, steward = new_school(), staff(Role.RECORDS_STEWARD)
        earlier, target, source = (new_beneficiary(school) for _ in range(3))

        def results(row: Beneficiary, term: str) -> AcademicRecord:
            return academic.add_academic_record(steward, row.pk, "2025", term, academic.TermResults("Form 2"))

        # The kept record answers for the terms it took over as well.
        kept = results(earlier, "Term 1")
        merge(earlier, target)
        same, free = results(source, "Term 1"), results(source, "Term 2")
        with pytest.raises(ConflictError, match="Term 1 2025"):
            ask(steward, source, target)
        academic.withdraw_academic_record(steward, source.pk, same.pk, V1, "Entered on the duplicate too")
        item = ask(steward, source, target)
        late = results(target, "Term 2")
        with pytest.raises(ConflictError, match="Term 2 2025"):
            merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)
        academic.withdraw_academic_record(steward, target.pk, late.pk, V1, "Entered twice")
        merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)
        current_results = academic.list_academic_records(steward, target.pk).items
        assert {row.pk for row in current_results} == {kept.pk, free.pk}

    def test_two_filled_graduate_profiles_are_settled_before_a_merge(self) -> None:
        school, steward = new_school(), staff(Role.RECORDS_STEWARD)
        source, target = new_beneficiary(school), new_beneficiary(school)
        for row in (source, target):
            academic.save_graduate_profile(steward, row.pk, None, {"kcse_year": 2020})
        with pytest.raises(ConflictError, match="graduate profile"):
            ask(steward, source, target)
        # Clearing either one settles it, and the filled one is what the kept record ends up with.
        academic.save_graduate_profile(steward, target.pk, V1, {"kcse_year": None})
        merge(source, target)
        assert academic.get_graduate_profile(steward, target.pk).kcse_year == 2020

    @pytest.mark.security_authz
    def test_the_requester_cannot_decide_even_as_an_administrator(self) -> None:
        school = new_school()
        source, target = new_beneficiary(school), new_beneficiary(school)
        admin = staff(Role.SYSTEM_ADMIN)
        item = ask(admin, source, target)
        with pytest.raises(PermissionDeniedError):
            merges.approve_merge(admin, item.pk)
        with pytest.raises(PermissionDeniedError):
            merges.reject_merge(admin, item.pk, "No")

    @pytest.mark.security_authz
    def test_the_database_refuses_an_approval_by_the_requester(self) -> None:
        school, admin = new_school(), staff(Role.SYSTEM_ADMIN)
        item = ask(admin, new_beneficiary(school), new_beneficiary(school))
        with pytest.raises(IntegrityError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
            BeneficiaryMergeRequest.objects.filter(pk=item.pk).update(
                status="approved", approved_by=admin, decided_at=item.created_at
            )

    @pytest.mark.security_authz
    def test_an_approver_must_cover_both_schools(self) -> None:
        first, second = new_school(), new_school()
        item = ask(staff(Role.RECORDS_STEWARD), new_beneficiary(first), new_beneficiary(second))
        half = staff(Role.RECORDS_STEWARD, first)
        with pytest.raises(NotFoundError):
            merges.approve_merge(half, item.pk)
        assert merges.list_merge_requests(half).items == []
        # A grant for each school is not one grant for both: only one of them counts at a time.
        other_half = give(half, Role.RECORDS_STEWARD, second)
        with under(other_half), pytest.raises(NotFoundError):
            merges.approve_merge(half, item.pk)

    @pytest.mark.security_authz
    def test_nobody_decides_a_merge_of_their_own_record(self) -> None:
        school = new_school()
        user, own = new_graduate(school)
        admin = give(user, Role.SYSTEM_ADMIN)
        item = ask(staff(Role.RECORDS_STEWARD), new_beneficiary(school), own)
        with under(admin), pytest.raises(NotFoundError):
            merges.approve_merge(user, item.pk)

    def test_unsafe_merges_are_refused_when_asked_for(self) -> None:
        school, steward = new_school(), staff(Role.RECORDS_STEWARD)
        rows = [new_beneficiary(school) for _ in range(4)]
        with pytest.raises(ValidationError):
            ask(steward, rows[0], rows[0])
        merge(rows[0], rows[1])
        with pytest.raises(ConflictError):
            ask(steward, rows[0], rows[2])
        with pytest.raises(ConflictError):
            ask(steward, rows[2], rows[0])
        with pytest.raises(ConflictError, match="must be the record you keep"):
            ask(steward, rows[1], rows[2])
        records.archive_beneficiary(steward, rows[3].pk, V1, "Left")
        with pytest.raises(ConflictError):
            ask(steward, rows[2], rows[3])
        with pytest.raises(ConflictError, match="linked to an account"):
            ask(steward, new_graduate(school)[1], new_graduate(school)[1])

    @pytest.mark.usefixtures("production_database")
    def test_a_change_after_the_request_blocks_approval_until_asked_again(self) -> None:
        school, steward = new_school(), staff(Role.RECORDS_STEWARD)
        source, target = new_beneficiary(school), new_beneficiary(school)
        item = ask(steward, source, target)
        with pytest.raises(ConflictError):
            ask(steward, source, target)
        records.update_beneficiary(steward, target.pk, V1, {"county": "Kisumu"})
        with pytest.raises(ConflictError, match="changed after"):
            merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)
        with pytest.raises(PreconditionFailedError):
            merges.request_merge(steward, source.pk, target.pk, source_version=1, target_version=1, reason="Same")
        again = ask(steward, source, target)
        assert merges.approve_merge(staff(Role.SYSTEM_ADMIN), again.pk).status == "approved"

    def test_a_stale_request_naming_a_record_out_of_reach_does_not_block_a_new_one(self) -> None:
        mine, elsewhere = new_school(), new_school()
        source, moved_away, target = (new_beneficiary(mine) for _ in range(3))
        ask(staff(Role.RECORDS_STEWARD), source, moved_away)
        records.update_beneficiary(staff(Role.SYSTEM_ADMIN), moved_away.pk, V1, {"school_id": elsewhere.pk})
        assert ask(staff(Role.RECORDS_STEWARD, mine), source, target).status == "pending"

    def test_a_merged_record_cannot_be_restored_or_merged_again(self) -> None:
        school = new_school()
        source, target = new_beneficiary(school), new_beneficiary(school)
        item = merge(source, target)
        with pytest.raises(ConflictError, match="merged into another"):
            records.restore_beneficiary(staff(Role.SYSTEM_ADMIN), source.pk, ExpectedVersion(current(source).version))
        with pytest.raises(ConflictError):
            merges.approve_merge(staff(Role.SYSTEM_ADMIN), item.pk)

    def test_the_api_needs_step_up_and_replays_an_approval(self) -> None:
        school = new_school()
        source, target = new_beneficiary(school), new_beneficiary(school)
        asked = send(
            signed_in(staff(Role.RECORDS_STEWARD)),
            f"/api/v1/beneficiaries/{source.pk}/merge-requests",
            {"target_id": str(target.pk), "source_version": 1, "target_version": 1, "reason": "Same person"},
        )
        assert asked.status_code == 201, asked.content
        path = f"/api/v1/beneficiary-merge-requests/{asked.json()['id']}/approve"
        assert send(signed_in(staff(Role.SYSTEM_ADMIN), step_up=False), path).status_code == 403
        client = signed_in(staff(Role.SYSTEM_ADMIN))
        first, again = send(client, path, key="once"), send(client, path, key="once")
        assert first.status_code == 200
        assert first.json()["status"] == "approved"
        assert again.json() == first.json()
        assert len(client.get("/api/v1/beneficiary-merge-requests?status=approved").json()["items"]) == 1

    def test_whoever_decides_reads_who_asked(self) -> None:
        school = new_school()
        source, target = new_beneficiary(school), new_beneficiary(school)
        asked = send(
            signed_in(staff(Role.SCHOLARSHIP_COORDINATOR)),
            f"/api/v1/beneficiaries/{source.pk}/merge-requests",
            {"target_id": str(target.pk), "source_version": 1, "target_version": 1, "reason": "Same person"},
        ).json()
        steward = signed_in(staff(Role.RECORDS_STEWARD))
        listed = steward.get("/api/v1/beneficiary-merge-requests?status=pending").json()["items"]
        refused = send(steward, f"/api/v1/beneficiary-merge-requests/{asked['id']}/reject", {"note": "Two sisters"})
        assert refused.status_code == 200, refused.content
        names = [answer["requested_by_name"] for answer in (asked, *listed, refused.json())]
        assert names == ["Scholarship coordinator person"] * 3

    @pytest.mark.parametrize(
        "role", sorted(RULES[Action.BENEFICIARY_VIEW].roles - RULES[Action.BENEFICIARY_EDIT].roles)
    )
    def test_whoever_only_reads_students_is_not_told_who_asked(self, role: Role) -> None:
        school = new_school()
        source, target = new_beneficiary(school), new_beneficiary(school)
        merges.request_merge(
            staff(Role.RECORDS_STEWARD), source.pk, target.pk, source_version=1, target_version=1, reason="Same person"
        )
        reader = signed_in(staff(role, school))
        (row,) = reader.get(f"/api/v1/beneficiaries/{source.pk}/merge-requests").json()["items"]
        assert (row["reason"], row["requested_by_name"]) == ("Same person", "")


# Concurrency: real connections, committed data.


@pytest.mark.django_db(transaction=True)
@pytest.mark.security_race
@pytest.mark.production_database
class TestAtTheSameTime:
    @pytest.fixture(autouse=True)
    def _real_connections(self) -> None:
        if not on_server_database():
            pytest.skip("Needs the production database engine")

    @pytest.fixture
    def pair(self) -> tuple[School, Beneficiary, Beneficiary]:
        school = new_school(f"Busy School {uuid.uuid4().hex[:6]}")
        return school, new_beneficiary(school), new_beneficiary(school)

    def test_two_opposite_merges_finish_without_deadlock_and_only_one_wins(
        self, pair: tuple[School, Beneficiary, Beneficiary]
    ) -> None:
        _, first, second = pair
        steward = staff(Role.RECORDS_STEWARD)
        one, other = ask(steward, first, second), ask(steward, second, first)
        admins = staff(Role.SYSTEM_ADMIN), staff(Role.SYSTEM_ADMIN)
        results = together(
            lambda: merges.approve_merge(admins[0], one.pk), lambda: merges.approve_merge(admins[1], other.pk)
        )
        assert sum(isinstance(result, BeneficiaryMergeRequest) for result in results) == 1, results
        assert sum(isinstance(result, ConflictError) for result in results) == 1, results
        merged = [row for row in (current(first), current(second)) if row.merged_into_id]
        assert len(merged) == 1

    def test_two_approvals_of_one_request_merge_once(self, pair: tuple[School, Beneficiary, Beneficiary]) -> None:
        _, source, target = pair
        item = ask(staff(Role.RECORDS_STEWARD), source, target)
        admins = staff(Role.SYSTEM_ADMIN), staff(Role.SYSTEM_ADMIN)
        results = together(*(lambda admin=admin: merges.approve_merge(admin, item.pk) for admin in admins))
        assert sum(isinstance(result, ConflictError) for result in results) == 1, results
        with rls_transaction(SYSTEM_CONTEXT):
            assert AuditEvent.objects.filter(action="beneficiary.merge").count() == 1

    def test_a_family_member_added_during_a_merge_is_never_stranded(
        self, pair: tuple[School, Beneficiary, Beneficiary]
    ) -> None:
        _, source, target = pair
        steward, admin = staff(Role.RECORDS_STEWARD), staff(Role.SYSTEM_ADMIN)
        item = ask(steward, source, target)
        together(
            lambda: merges.approve_merge(admin, item.pk),
            lambda: household.add_family_member(
                steward, source.pk, {"full_name": "Zawadi Example", "relationship": "Aunt"}
            ),
        )
        assert current(source).merged_into_id == target.pk
        with rls_transaction(SYSTEM_CONTEXT):
            assert not FamilyMember.objects.filter(beneficiary=source).exists()

    def test_two_edits_of_the_same_version_keep_one(self, pair: tuple[School, Beneficiary, Beneficiary]) -> None:
        _, row, _ = pair
        steward = staff(Role.RECORDS_STEWARD)
        results = together(
            *(
                lambda county=county: records.update_beneficiary(steward, row.pk, V1, {"county": county})
                for county in ("Kisumu", "Nakuru")
            )
        )
        assert sum(isinstance(result, PreconditionFailedError) for result in results) == 1, results
        assert current(row).version == 2

    def test_an_account_links_once_when_two_people_link_it(self, pair: tuple[School, Beneficiary, Beneficiary]) -> None:
        _, first, second = pair
        account, steward = graduate_account(), staff(Role.RECORDS_STEWARD)
        results = together(
            lambda: records.link_account(steward, first.pk, V1, account.pk),
            lambda: records.link_account(steward, second.pk, V1, account.pk),
        )
        assert sum(isinstance(result, ValidationError) for result in results) == 1, results

    @pytest.mark.parametrize("still_allowed", [True, False])
    def test_a_write_that_waited_for_a_transfer_is_checked_against_the_new_school(
        self, pair: tuple[School, Beneficiary, Beneficiary], still_allowed: bool
    ) -> None:
        old, row, _ = pair
        new = new_school(f"Next School {uuid.uuid4().hex[:6]}")
        steward = staff(Role.RECORDS_STEWARD, None if still_allowed else old)
        details = household.NoteDetails("Lives nearby", NoteAudience.ALL_STAFF)
        with rls_transaction(SYSTEM_CONTEXT):
            Beneficiary.objects.filter(pk=row.pk).update(school=new)
            waiting = blocked(lambda: household.add_family_note(steward, row.pk, details))
        result = waiting()
        if still_allowed:
            assert isinstance(result, FamilyNote)
        else:
            assert isinstance(result, PermissionDeniedError)

    def test_waiting_for_an_account_does_not_hold_up_the_audit_chain(
        self, pair: tuple[School, Beneficiary, Beneficiary]
    ) -> None:
        _, row, _ = pair
        account, steward = graduate_account(), staff(Role.RECORDS_STEWARD)
        with rls_transaction(SYSTEM_CONTEXT):
            AppUser.objects.select_for_update().get(pk=account.pk)
            waiting = blocked(lambda: records.link_account(steward, row.pk, V1, account.pk))
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [_AUDIT_CHAIN_LOCK])
                assert cursor.fetchone() == (True,)
        assert isinstance(waiting(), Beneficiary)
