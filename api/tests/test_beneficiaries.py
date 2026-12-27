"""Beneficiary records: scope isolation, versions, the fixed code, status history, transfers and accounts."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage, BeneficiaryStatus, NoteAudience
from apps.beneficiaries.models import Beneficiary, BeneficiaryStatusHistory, FamilyMember
from apps.beneficiaries.services import household, records
from apps.education.services import academic
from apps.identity.domain.roles import Role
from apps.identity.models import RoleGrant
from apps.platform.domain.errors import (
    CompartmentRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.models import AuditEvent, OutboxMessage
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import SensitiveRead, register_sensitive_read_guard
from tests.conftest import under
from tests.people import (
    expired,
    give,
    graduate_account,
    new_account,
    new_beneficiary,
    new_graduate,
    new_school,
    on_server_database,
    send,
    signed_in,
    staff,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
V1 = ExpectedVersion(1)


def audited(action: str) -> list[AuditEvent]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(AuditEvent.objects.filter(action=action))


def history_of(row: Beneficiary) -> list[BeneficiaryStatusHistory]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(BeneficiaryStatusHistory.objects.filter(beneficiary=row).order_by("created_at"))


def test_a_new_beneficiary_gets_the_next_code_and_a_first_status() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    first, second = (
        records.create_beneficiary(
            steward,
            records.BeneficiaryDetails(
                school_id=school.pk, full_name=" Neema  Example ", stage=BeneficiaryStage.COLLEGE
            ),
        )
        for _ in range(2)
    )
    assert first.full_name == "Neema Example"
    assert first.kh_code.startswith(f"BEN-{timezone.localdate().year}-")
    assert first.kh_code != second.kh_code
    assert [(row.from_status, row.to_status) for row in history_of(first)] == [("", "Active")]


@pytest.mark.usefixtures("production_database")
def test_an_imported_code_is_kept_and_cannot_be_used_twice() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    details = records.BeneficiaryDetails(
        school_id=school.pk, full_name="Neema Example", stage=BeneficiaryStage.COLLEGE, kh_code=" kh-77 "
    )
    assert records.create_beneficiary(steward, details).kh_code == "KH-77"
    with pytest.raises(ConflictError):
        records.create_beneficiary(steward, details)


@pytest.mark.security_authz
def test_a_scoped_person_reaches_only_their_own_school() -> None:
    mine, other = new_school(), new_school()
    seen, hidden = new_beneficiary(mine), new_beneficiary(other)
    coordinator = staff(Role.SCHOLARSHIP_COORDINATOR, mine)
    page = records.list_beneficiaries(coordinator, records.BeneficiaryFilters())
    assert [row.pk for row in page.items] == [seen.pk]
    assert records.list_beneficiaries(coordinator, records.BeneficiaryFilters(school_id=other.pk)).items == []
    for call in (
        lambda: records.get_beneficiary(coordinator, hidden.pk),
        lambda: records.update_beneficiary(coordinator, hidden.pk, V1, {"county": "Kisumu"}),
        lambda: records.archive_beneficiary(coordinator, hidden.pk, V1, "Left"),
        lambda: records.change_status(coordinator, hidden.pk, V1, BeneficiaryStatus.ON_HOLD),
        lambda: household.list_family_members(coordinator, hidden.pk),
        lambda: household.add_family_note(
            coordinator, hidden.pk, household.NoteDetails("Hello", NoteAudience.ALL_STAFF)
        ),
    ):
        with pytest.raises(NotFoundError) as refused:
            call()
        with pytest.raises(NotFoundError) as missing:
            records.get_beneficiary(coordinator, uuid.uuid4())
        assert refused.value.message == missing.value.message
    with pytest.raises(PermissionDeniedError):
        records.create_beneficiary(
            coordinator,
            records.BeneficiaryDetails(school_id=other.pk, full_name="Sneak Example", stage=BeneficiaryStage.COLLEGE),
        )


@pytest.mark.security_authz
def test_an_expired_or_missing_grant_opens_nothing() -> None:
    school = new_school()
    row = new_beneficiary(school)
    for user in (staff(Role.RECORDS_STEWARD, **expired()), new_account()):
        with pytest.raises(CompartmentRequiredError):
            records.get_beneficiary(user, row.pk)
    with pytest.raises(PermissionDeniedError):
        records.get_beneficiary(staff(Role.EVENT_COORDINATOR), row.pk)


def test_only_editors_change_a_record() -> None:
    school = new_school()
    row = new_beneficiary(school)
    with pytest.raises(PermissionDeniedError):
        records.update_beneficiary(staff(Role.SCHOOL_LIAISON, school), row.pk, V1, {"county": "Kisumu"})


def test_a_stale_version_is_refused_and_an_unchanged_save_keeps_the_version() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    assert records.update_beneficiary(steward, row.pk, V1, {"county": "Kisumu"}).version == 2
    with pytest.raises(PreconditionFailedError):
        records.update_beneficiary(steward, row.pk, V1, {"county": "Nakuru"})
    assert records.update_beneficiary(steward, row.pk, ExpectedVersion(2), {"county": "Kisumu"}).version == 2


def test_the_code_and_status_cannot_be_changed_as_details() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    for field in ("kh_code", "status", "user_id", "version"):
        with pytest.raises(ValidationError):
            records.update_beneficiary(steward, row.pk, V1, {field: "X"})  # type: ignore[misc]


def test_a_transfer_needs_authority_over_both_schools_and_is_audited() -> None:
    old, new = new_school(), new_school()
    row = new_beneficiary(old)
    with pytest.raises(PermissionDeniedError):
        records.update_beneficiary(staff(Role.RECORDS_STEWARD, old), row.pk, V1, {"school_id": new.pk})
    with pytest.raises(NotFoundError):
        records.update_beneficiary(staff(Role.RECORDS_STEWARD, new), row.pk, V1, {"school_id": new.pk})
    # A grant at each school is not one grant over both: only one of them counts at a time.
    both = new_account()
    at_old, at_new = give(both, Role.RECORDS_STEWARD, old), give(both, Role.RECORDS_STEWARD, new)
    with under(at_old), pytest.raises(PermissionDeniedError):
        records.update_beneficiary(both, row.pk, V1, {"school_id": new.pk})
    with under(at_new), pytest.raises(NotFoundError):
        records.update_beneficiary(both, row.pk, V1, {"school_id": new.pk})
    whole = staff(Role.RECORDS_STEWARD)
    assert records.update_beneficiary(whole, row.pk, V1, {"school_id": new.pk}).school_id == new.pk
    (event,) = audited("beneficiary.transfer")
    assert event.metadata["from_school_id"] == str(old.pk)
    assert event.metadata["to_school_id"] == str(new.pk)


def test_status_changes_are_recorded_and_repeats_refused() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    changed = records.change_status(steward, row.pk, V1, BeneficiaryStatus.ON_HOLD, note="Moved home")
    assert (changed.status, changed.version) == ("On Hold", 2)
    with pytest.raises(ConflictError):
        records.change_status(steward, row.pk, ExpectedVersion(2), BeneficiaryStatus.ON_HOLD)
    with pytest.raises(ValidationError):
        records.change_status(
            steward,
            row.pk,
            ExpectedVersion(2),
            BeneficiaryStatus.ACTIVE,
            effective_on=timezone.localdate() + timedelta(days=1),
        )
    (entry,) = records.list_status_history(steward, row.pk).items
    assert (entry.from_status, entry.to_status, entry.note) == ("Active", "On Hold", "Moved home")
    (event,) = audited("beneficiary.status")
    assert "Moved home" not in str(event.metadata)


def test_an_archived_record_is_read_only_until_restored() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    records.archive_beneficiary(steward, row.pk, V1, "Left the programme")
    with pytest.raises(ConflictError):
        records.update_beneficiary(steward, row.pk, ExpectedVersion(2), {"county": "Kisumu"})
    with pytest.raises(ConflictError):
        household.add_family_member(steward, row.pk, {"full_name": "Zawadi Example", "relationship": "Aunt"})
    assert records.restore_beneficiary(steward, row.pk, ExpectedVersion(2)).archived_at is None


def test_search_finds_part_of_a_name_or_code_and_treats_wildcards_as_text() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    row = new_beneficiary(school, "Faraja Example", kh_code="KH-4410")
    new_beneficiary(school, "Someone Else", kh_code="KH-7702")

    def found(search: str) -> list[uuid.UUID]:
        page = records.list_beneficiaries(steward, records.BeneficiaryFilters(search=search))
        return [item.pk for item in page.items]

    assert found("araj") == found("441") == [row.pk]
    assert found("%") == found("_") == found("\\") == []
    with pytest.raises(ValidationError):
        found("x" * 101)


def test_pages_follow_each_other_without_gaps() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    expected = {new_beneficiary(school).pk for _ in range(5)}
    seen: list[uuid.UUID] = []
    cursor = None
    while True:
        page = records.list_beneficiaries(steward, records.BeneficiaryFilters(), cursor=cursor, limit=2)
        seen += [row.pk for row in page.items]
        if (cursor := page.next_cursor) is None:
            break
    assert len(seen) == 5
    assert set(seen) == expected


# Linked accounts


def test_an_account_links_to_one_beneficiary_and_never_by_its_own_holder() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    first, second, account = new_beneficiary(school), new_beneficiary(school), graduate_account()
    linked = records.link_account(steward, first.pk, V1, account.pk)
    assert linked.user_id == account.pk
    with pytest.raises(ValidationError):
        records.link_account(steward, second.pk, V1, account.pk)
    with pytest.raises(ValidationError):
        records.link_account(steward, second.pk, V1, steward.pk)
    assert records.unlink_account(steward, first.pk, ExpectedVersion(2)).user_id is None
    with rls_transaction(SYSTEM_CONTEXT):
        events = OutboxMessage.objects.filter(event_type__startswith="beneficiary.account_")
        assert {event.event_type for event in events} == {"beneficiary.account_linked", "beneficiary.account_unlinked"}


@pytest.mark.security_authz
def test_only_a_graduates_account_can_be_linked_and_every_refusal_reads_the_same() -> None:
    school = new_school()
    row = new_beneficiary(school)
    steward = staff(Role.RECORDS_STEWARD, school)
    taken, _ = new_graduate(school)
    works_here = graduate_account(school)
    give(works_here, Role.LEADERSHIP_COORDINATOR)
    lapsed = new_account()
    give(lapsed, Role.GRADUATE, school, **expired())
    accounts = [new_account(), staff(Role.SYSTEM_ADMIN), lapsed, taken, works_here]
    refusals = set()
    for user_id in [*(account.pk for account in accounts), uuid.uuid4()]:
        with pytest.raises(ValidationError) as caught:
            records.link_account(steward, row.pk, V1, user_id)
        refusals.add(str(caught.value))
    assert len(refusals) == 1
    assert records.link_account(staff(Role.RECORDS_STEWARD), row.pk, V1, works_here.pk).user_id == works_here.pk


@pytest.mark.security_authz
def test_someone_who_is_staff_and_a_graduate_has_no_staff_authority_over_their_own_record() -> None:
    school = new_school()
    user, own = new_graduate(school)
    with rls_transaction(SYSTEM_CONTEXT):
        portal = RoleGrant.objects.get(user=user)
    admin = give(user, Role.SYSTEM_ADMIN)
    other = new_beneficiary(school)
    with pytest.raises(CompartmentRequiredError):
        records.get_beneficiary(user, other.pk)
    with under(portal):
        assert records.get_own_beneficiary(user).pk == own.pk
        with pytest.raises(PermissionDeniedError):
            records.get_beneficiary(user, other.pk)
    with under(admin):
        assert records.update_beneficiary(user, other.pk, V1, {"county": "Kisumu"}).county == "Kisumu"
        assert [row.pk for row in records.list_beneficiaries(user, records.BeneficiaryFilters()).items] == [other.pk]
        for call in (
            lambda: records.get_beneficiary(user, own.pk),
            lambda: records.update_beneficiary(user, own.pk, V1, {"county": "Kisumu"}),
            lambda: records.change_status(user, own.pk, V1, BeneficiaryStatus.INACTIVE),
            lambda: records.list_status_history(user, own.pk),
            lambda: household.list_family_notes(user, own.pk),
            lambda: records.unlink_account(user, own.pk, V1),
        ):
            with pytest.raises(PermissionDeniedError):
                call()


# Family


def test_one_primary_contact_at_a_time_and_archiving_gives_it_up() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    aunt = household.add_family_member(steward, row.pk, {"full_name": "Zawadi Example", "relationship": "Aunt"})
    uncle = household.add_family_member(steward, row.pk, {"full_name": "Juma Example", "relationship": "Uncle"})
    aunt = household.make_primary_contact(steward, row.pk, aunt.pk, V1)
    household.make_primary_contact(steward, row.pk, uncle.pk, V1)
    with rls_transaction(SYSTEM_CONTEXT):
        assert [m.pk for m in FamilyMember.objects.filter(is_primary_contact=True)] == [uncle.pk]
    archived = household.archive_family_member(steward, row.pk, uncle.pk, ExpectedVersion(2), "Moved away")
    assert not archived.is_primary_contact
    with pytest.raises(PreconditionFailedError):
        household.update_family_member(steward, row.pk, aunt.pk, ExpectedVersion(2), {"phone": "0700"})


@pytest.mark.security_authz
def test_notes_reach_only_their_audience_and_their_author() -> None:
    school = new_school()
    row = new_beneficiary(school)
    author = staff(Role.SAFEGUARDING_FOCAL_POINT, school)
    for audience in NoteAudience:
        household.add_family_note(author, row.pk, household.NoteDetails(audience.value, audience))

    def read(role: Role) -> set[str]:
        return {note.body for note in household.list_family_notes(staff(role, school), row.pk).items}

    assert read(Role.RECORDS_STEWARD) == {"school_staff", "all_staff", "private"}
    assert read(Role.MENTOR_SURVEY_COORDINATOR) == {"school_staff", "all_staff"}
    assert read(Role.SCHOOL_LIAISON) == {"school_staff"}
    assert {note.body for note in household.list_family_notes(author, row.pk).items} == set(NoteAudience)


def test_a_family_member_of_another_beneficiary_is_not_found() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    mine, other = new_beneficiary(school), new_beneficiary(school)
    member = household.add_family_member(steward, other.pk, {"full_name": "Zawadi Example", "relationship": "Aunt"})
    with pytest.raises(NotFoundError):
        household.update_family_member(steward, mine.pk, member.pk, V1, {"phone": "0700"})


@pytest.mark.security_authz
def test_only_its_author_or_a_steward_archives_a_note() -> None:
    school = new_school()
    row, author = new_beneficiary(school), staff(Role.MENTOR_SURVEY_COORDINATOR, school)

    def write() -> uuid.UUID:
        return household.add_family_note(author, row.pk, household.NoteDetails("Moved", NoteAudience.ALL_STAFF)).pk

    note = write()
    with pytest.raises(PermissionDeniedError):
        household.archive_family_note(staff(Role.SCHOLARSHIP_COORDINATOR, school), row.pk, note, V1, "Not mine")
    for person in (author, staff(Role.RECORDS_STEWARD, school)):
        assert household.archive_family_note(person, row.pk, write(), V1, "Mistake").archived_at is not None
    records.archive_beneficiary(staff(Role.SYSTEM_ADMIN), row.pk, V1, "Left")
    with pytest.raises(ConflictError):
        household.archive_family_note(author, row.pk, note, V1, "Late")


def test_a_refused_archive_leaves_the_primary_contact_as_it_was() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    member = household.add_family_member(steward, row.pk, {"full_name": "Zawadi Example", "relationship": "Aunt"})
    member = household.make_primary_contact(steward, row.pk, member.pk, V1)
    with pytest.raises(ValidationError):
        member.archive(steward, "  ", timezone.now())
    assert member.is_primary_contact


# API


def test_the_api_checks_versions_and_replays_a_retry() -> None:
    row, client = new_beneficiary(new_school()), signed_in(staff(Role.RECORDS_STEWARD))
    path = f"/api/v1/beneficiaries/{row.pk}"
    assert client.get(path)["ETag"] == '"1"'
    assert send(client, f"{path}/status", {"status": "On Hold"}).status_code == 428
    assert send(client, f"{path}/status", {"status": "On Hold"}, version=9).status_code == 412
    assert send(client, f"{path}/status", {"status": "On Hold"}, version=1, key=None).status_code == 400
    first = send(client, f"{path}/status", {"status": "On Hold"}, version=1, key="same")
    again = send(client, f"{path}/status", {"status": "On Hold"}, version=1, key="same")
    assert (first.status_code, first.json()["version"]) == (200, 2)
    assert again.json() == first.json()
    assert again["Idempotent-Replayed"] == "true"
    assert len(history_of(row)) == 1
    assert send(client, f"{path}/status", {"status": "Active"}, version=1, key="same").status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"full_name": "Neema Example", "stage": "Graduate", "version": 7},
        {"full_name": "Neema\u0000Example", "stage": "Graduate"},
        {"full_name": "Neema\u202eExample", "stage": "Graduate"},
        {"full_name": " ", "stage": "Graduate"},
        {"full_name": "N" * 151, "stage": "Graduate"},
        {"full_name": "Neema Example", "stage": "Unknown"},
    ],
)
def test_malformed_beneficiaries_are_refused(body: dict[str, object]) -> None:
    school, client = new_school(), signed_in(staff(Role.RECORDS_STEWARD))
    response = send(client, "/api/v1/beneficiaries", {"school_id": str(school.pk), **body})
    assert response.status_code == 400, response.content


@pytest.mark.parametrize(
    "query", ["search=" + "x" * 101, "search=a%00b", "unknown=1", "limit=0", "limit=101", "cursor=x"]
)
def test_malformed_list_queries_are_refused(query: str) -> None:
    client = signed_in(staff(Role.RECORDS_STEWARD))
    assert client.get(f"/api/v1/beneficiaries?{query}").status_code == 400


def test_archive_and_restore_through_the_api() -> None:
    row, client = new_beneficiary(new_school()), signed_in(staff(Role.RECORDS_STEWARD))
    path = f"/api/v1/beneficiaries/{row.pk}"
    archived = send(client, f"{path}/archive", {"reason": "Left the programme"}, version=1)
    assert archived.status_code == 200
    assert archived.json()["archive_reason"] == "Left the programme"
    assert client.get("/api/v1/beneficiaries").json()["items"] == []
    assert len(client.get("/api/v1/beneficiaries?archived=true").json()["items"]) == 1
    assert send(client, f"{path}/restore", {}, version=2).json()["archived_at"] is None


@pytest.mark.security_authz
def test_a_graduate_reads_a_short_view_of_themself_and_no_staff_endpoint() -> None:
    user, own = new_graduate(new_school())
    client = signed_in(user)
    body = client.get("/api/v1/me/beneficiary").json()
    assert body["id"] == str(own.pk)
    assert not {"case_owner", "status", "archive_reason", "user_id"} & set(body)
    for path in ("", f"/{own.pk}", f"/{own.pk}/status", f"/{own.pk}/family", f"/{own.pk}/notes"):
        assert client.get(f"/api/v1/beneficiaries{path}").status_code == 403


@pytest.mark.security_authz
def test_an_expired_graduate_grant_is_refused_even_for_the_owner() -> None:
    user, _ = new_graduate(new_school(), **expired())
    with pytest.raises(CompartmentRequiredError):
        records.get_own_beneficiary(user)


def test_linking_an_account_needs_a_recent_second_factor() -> None:
    row, account = new_beneficiary(new_school()), graduate_account()
    client = signed_in(staff(Role.RECORDS_STEWARD), step_up=False)
    response = send(client, f"/api/v1/beneficiaries/{row.pk}/account", {"user_id": str(account.pk)}, version=1)
    assert response.json()["error"]["code"] == "step_up_required"


def test_every_disclosure_reaches_the_sensitive_read_guard() -> None:
    row, client = new_beneficiary(new_school()), signed_in(staff(Role.RECORDS_STEWARD))
    seen: list[SensitiveRead] = []
    previous = register_sensitive_read_guard(seen.append)
    path = f"/api/v1/beneficiaries/{row.pk}"
    try:
        client.get("/api/v1/beneficiaries")
        client.get(path)
        member = send(client, f"{path}/family", {"full_name": "Zawadi Example", "relationship": "Aunt"}).json()
        client.get(f"{path}/family")
        send(client, path, {"county": "Kisumu"}, version=1, method="patch")
    finally:
        register_sensitive_read_guard(previous)
    assert [(read.resource_type, read.record_ids) for read in seen] == [
        ("beneficiary", (str(row.pk),)),
        ("beneficiary", (str(row.pk),)),
        ("family_member", (member["id"],)),
        ("family_member", (member["id"],)),
        ("beneficiary", (str(row.pk),)),
    ]


def test_a_change_that_changes_nothing_still_asks_the_sensitive_read_guard() -> None:
    row, steward = new_beneficiary(new_school(), county="Kisumu"), staff(Role.RECORDS_STEWARD)
    member = household.add_family_member(steward, row.pk, {"full_name": "Zawadi Example", "relationship": "Aunt"})
    academic.save_graduate_profile(steward, row.pk, None, {"kcse_year": 2020})
    seen: list[SensitiveRead] = []
    previous = register_sensitive_read_guard(seen.append)
    try:
        records.update_beneficiary(steward, row.pk, V1, {"county": "Kisumu"})
        household.update_family_member(steward, row.pk, member.pk, V1, {"relationship": "Aunt"})
        academic.save_graduate_profile(steward, row.pk, V1, {"kcse_year": 2020})
    finally:
        register_sensitive_read_guard(previous)
    assert [read.resource_type for read in seen] == ["beneficiary", "family_member", "graduate_profile"]


@pytest.mark.usefixtures("production_database")
def test_a_new_code_skips_past_imported_ones() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    details = records.BeneficiaryDetails(school_id=school.pk, full_name="Neema Example", stage=BeneficiaryStage.COLLEGE)
    first = records.create_beneficiary(steward, details).kh_code
    prefix, number = first[:-6], int(first[-6:])
    for step in range(1, 9):
        new_beneficiary(school, kh_code=f"{prefix}{number + step:06d}")
    new_beneficiary(school, kh_code=f"{prefix}IMPORTED")
    codes = [records.create_beneficiary(steward, details).kh_code for _ in range(3)]
    assert codes == [f"{prefix}{number + step:06d}" for step in (9, 10, 11)]


def test_these_tests_run_under_row_level_security_on_the_server_database() -> None:
    if not on_server_database():
        pytest.skip("Needs the production database engine")
    new_beneficiary(new_school())
    assert Beneficiary.objects.count() == 0
