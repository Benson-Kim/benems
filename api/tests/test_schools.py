"""Schools: creation with its scope, visibility by scope, versions and archiving."""

from __future__ import annotations

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import RoleGrant, ScopeNode
from apps.identity.services.compartments import bound_compartment
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, PreconditionFailedError
from apps.platform.models import AuditEvent
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import School, SchoolCategory
from apps.schools.services import schools
from tests.conftest import register_scope
from tests.people import new_beneficiary, new_school, send, signed_in, staff

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]


def details(code: str = " kis-01 ", name: str = "Lakeside  School") -> schools.SchoolDetails:
    return schools.SchoolDetails(code=code, name=name, category=SchoolCategory.COUNTY)


def test_creating_a_school_registers_its_scope_under_the_same_id() -> None:
    school = schools.create_school(staff(Role.SYSTEM_ADMIN), details())
    assert (school.code, school.name) == ("KIS-01", "Lakeside School")
    with rls_transaction(SYSTEM_CONTEXT):
        node = ScopeNode.objects.get(pk=school.pk)
        assert (node.kind, node.name) == (ScopeType.SCHOOL.value, "Lakeside School")
        assert AuditEvent.objects.filter(action="school.create", resource_id=str(school.pk)).exists()


def test_a_records_steward_attaches_to_a_registered_scope_but_cannot_register_one() -> None:
    steward = staff(Role.RECORDS_STEWARD)
    with pytest.raises(PermissionDeniedError):
        schools.create_school(steward, details(name="Not Registered School"))
    node = register_scope(ScopeType.SCHOOL, "Registered School")
    assert schools.create_school(steward, details(name="registered school")).pk == node.pk


def test_codes_and_names_are_unique_whatever_their_case() -> None:
    admin = staff(Role.SYSTEM_ADMIN)
    schools.create_school(admin, details())
    with pytest.raises(ConflictError):
        schools.create_school(admin, details(name="Another School"))
    with pytest.raises(ConflictError):
        schools.create_school(admin, details(code="other", name="LAKESIDE SCHOOL"))


def test_a_refused_school_leaves_no_scope_behind_for_a_caller_that_carries_on() -> None:
    admin = staff(Role.SYSTEM_ADMIN)
    schools.create_school(admin, details())
    with bound_compartment(admin), rls_transaction(SYSTEM_CONTEXT):
        with pytest.raises(ConflictError):
            schools.register_school(admin, details(name="Hilltop School"), timezone.now())
        assert not ScopeNode.objects.filter(name_key="hilltop school").exists()


def test_a_school_whose_id_is_not_its_scope_is_refused_by_the_database() -> None:
    node = register_scope(ScopeType.SCHOOL, "Mismatched School")
    with pytest.raises(IntegrityError), rls_transaction(SYSTEM_CONTEXT), transaction.atomic():
        School.objects.create(scope=node, code="MIS", name=node.name, category=SchoolCategory.COUNTY)


def test_a_scoped_person_sees_only_their_school() -> None:
    mine, other = new_school(), new_school()
    liaison = staff(Role.SCHOOL_LIAISON, mine)
    assert [row.pk for row in schools.list_schools(liaison).items] == [mine.pk]
    with pytest.raises(NotFoundError):
        schools.get_school(liaison, other.pk)


def test_managing_one_school_does_not_reach_another() -> None:
    mine, other = new_school(), new_school()
    steward = staff(Role.RECORDS_STEWARD, mine)
    assert schools.update_school(steward, mine.pk, ExpectedVersion(1), {"county": "Kisumu"}).version == 2
    with pytest.raises(NotFoundError):
        schools.update_school(steward, other.pk, ExpectedVersion(1), {"county": "Kisumu"})


def test_renaming_a_school_renames_its_scope_and_keeps_peoples_access() -> None:
    school, other = new_school("Lakside School"), new_school()
    liaison = staff(Role.SCHOOL_LIAISON, school)
    admin = staff(Role.SYSTEM_ADMIN)
    renamed = schools.update_school(admin, school.pk, ExpectedVersion(1), {"name": " Lakeside  School "})
    assert renamed.name == "Lakeside School"
    assert schools.get_school(liaison, school.pk).name == "Lakeside School"
    with rls_transaction(SYSTEM_CONTEXT):
        assert ScopeNode.objects.get(pk=school.pk).name == "Lakeside School"
        assert RoleGrant.objects.get(user=liaison).scope_ref == "Lakeside School"
    with pytest.raises(ConflictError):
        schools.update_school(admin, school.pk, ExpectedVersion(2), {"name": other.name.upper()})
    with pytest.raises(PermissionDeniedError):
        schools.update_school(staff(Role.RECORDS_STEWARD), school.pk, ExpectedVersion(2), {"name": "Another"})


def test_a_school_with_active_beneficiaries_cannot_be_archived() -> None:
    school, admin = new_school(), staff(Role.SYSTEM_ADMIN)
    new_beneficiary(school)
    with pytest.raises(ConflictError):
        schools.archive_school(admin, school.pk, ExpectedVersion(1), "Closed")


def test_a_steward_cannot_archive_a_school_that_only_they_attend() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    new_beneficiary(school, user=steward)
    with pytest.raises(ConflictError):
        schools.archive_school(steward, school.pk, ExpectedVersion(1), "Closed")


def test_archive_and_restore_keep_the_reason_and_check_the_version() -> None:
    school, admin = new_school(), staff(Role.SYSTEM_ADMIN)
    archived = schools.archive_school(admin, school.pk, ExpectedVersion(1), "Closed")
    assert (archived.version, archived.archive_reason) == (2, "Closed")
    assert schools.list_schools(admin).items == []
    with pytest.raises(PreconditionFailedError):
        schools.restore_school(admin, school.pk, ExpectedVersion(1))
    assert schools.restore_school(admin, school.pk, ExpectedVersion(2)).archived_at is None


def test_the_api_creates_reads_and_changes_a_school() -> None:
    client = signed_in(staff(Role.SYSTEM_ADMIN))
    body = {"code": "NAK", "name": "Riverside School", "category": "National"}
    created = send(client, "/api/v1/schools", body)
    assert created.status_code == 201, created.content
    path = f"/api/v1/schools/{created.json()['id']}"
    read = client.get(path)
    assert read["ETag"] == '"1"'
    assert read.json()["version"] == 1
    changed = send(client, path, {"county": "Nakuru"}, version=1, method="patch")
    assert (changed.status_code, changed.json()["county"], changed["ETag"]) == (200, "Nakuru", '"2"')
    assert send(client, path, {"county": "X"}, version=1, method="patch").status_code == 412
    assert send(client, path, {"county": "X"}, method="patch").status_code == 428
    for bad in ({}, {"county": None}, {"code": "NEW"}):
        assert send(client, path, bad, version=2, method="patch").status_code == 400


def test_graduates_cannot_use_the_schools_api() -> None:
    client = signed_in(staff(Role.GRADUATE, new_school()))
    assert client.get("/api/v1/schools").status_code == 403


@pytest.mark.parametrize("search", ["%", "_", "\\"])
def test_search_wildcards_are_ordinary_characters(search: str) -> None:
    new_school("Plain School")
    assert schools.list_schools(staff(Role.SYSTEM_ADMIN), search=search).items == []
