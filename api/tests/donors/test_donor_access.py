"""A donor's own people reach nothing about any person, whatever the server's code asks for."""

from __future__ import annotations

import re
from typing import Any

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.beneficiaries.services.merges import tables_about_a_beneficiary
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.documents.services.access import Place, find_document, list_documents
from apps.documents.services.uploads import register_document
from apps.donors.db import row_access
from apps.donors.domain.values import ProgrammeKind
from apps.donors.models import DonorPartner
from apps.donors.personal_data import DONOR_PARTNER
from apps.donors.services import partners, portal, snapshots, sponsorship
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.grants import GrantRequest, grant_role
from apps.identity.services.invitations import (
    InvitationRequest,
    IssuedInvitation,
    accept_invitation,
    issue_invitation,
    revoke_invitation,
)
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.records import ExpectedVersion
from apps.platform.services.personal_data import ERASED_TEXT, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.conftest import GOOD_PASSWORD, PROBE_ROLE, as_probe, context_of, grant, under
from tests.donors.support import donor_person, funds, new_donor, new_sponsorship, report_for, students, supported
from tests.people import new_account, staff
from tests.workspaces.support import administrator, current

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz, pytest.mark.usefixtures("application_role")]
ABOUT_PEOPLE = ("beneficiaries_", "education_", "scholarships_", "teams_", "surveys_", "schools_", "messaging_")


def _policies(where: str) -> list[tuple[str, str, str]]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tablename, policyname, coalesce(qual, '') || coalesce(with_check, '') FROM pg_policies "  # noqa: S608
            f"WHERE schemaname = 'public' AND {where} ORDER BY 1, 2"
        )
        return [(str(table), str(name), str(rule)) for table, name, rule in cursor.fetchall()]


def test_no_rule_about_people_names_a_donor() -> None:
    rules = _policies("true")
    about_people = [rule for rule in rules if rule[0].startswith(ABOUT_PEOPLE)]
    assert {table.split("_")[0] for table, _, _ in about_people} >= {
        "beneficiaries",
        "education",
        "scholarships",
        "surveys",
    }
    assert not [(table, name) for table, name, rule in about_people if "Donor partner" in rule]
    named = {(table, name) for table, name, rule in rules if "Donor partner" in rule}
    assert {table for table, _ in named if not table.startswith("donors_")} == {"documents_document"}


def test_a_donor_reads_no_row_about_anyone() -> None:
    world = new_sponsorship()
    world.published()
    models = [*tables_about_a_beneficiary(), *apps.get_app_config("beneficiaries").get_models()]
    for label in ("education", "scholarships", "surveys", "teams", "messaging"):
        models += apps.get_app_config(label).get_models()
    checked = {model for model in models if model._meta.db_table != row_access.CARD}
    assert len(checked) > 20
    with rls_transaction(context_of(world.contact)):
        seen = {model._meta.label: model._default_manager.count() for model in checked}
    assert {label: rows for label, rows in seen.items() if rows} == {}


def test_a_donor_opens_only_reports_written_for_them() -> None:
    donor, other = new_donor(), new_donor("Another Example")
    contact, writer = donor_person(donor), staff(Role.LEADERSHIP_COORDINATOR)
    with rls_transaction(SYSTEM_CONTEXT):
        for purpose in Purpose:
            for place in (donor, other):
                Document.objects.create(
                    purpose=purpose.value,
                    scope_type=ScopeType.DONOR_PARTNER.value,
                    scope_id=place.pk,
                    file_name="report",
                    kind="pdf",
                    status=Document.Status.AVAILABLE,
                    output_key=f"clean/{purpose.value}-{place.partner_code}",
                    clean_size=10,
                    available_at=timezone.now(),
                    created_by=writer,
                )
    with rls_transaction(context_of(contact)):
        [seen] = Document.objects.all()
    assert (seen.purpose, seen.scope_id) == (Purpose.DONOR_REPORT, donor.pk)
    assert [row.pk for row in portal.overview(contact, now=timezone.now()).reports] == [seen.pk]


def _offer(donor: DonorPartner, by: AppUser) -> IssuedInvitation:
    return issue_invitation(
        by,
        InvitationRequest(
            email=f"invited-{donor.partner_code}@example.invalid".lower(),
            intended_role=Role.DONOR_PARTNER,
            scope_type=ScopeType.DONOR_PARTNER,
            scope_id=donor.pk,
            reason="Their contact person",
        ),
    )


def _close(donor: DonorPartner) -> DonorPartner:
    return partners.archive_donor(
        staff(Role.LEADERSHIP_COORDINATOR), donor.pk, "Closed", ExpectedVersion(donor.version), now=timezone.now()
    )


def test_a_donor_closes_only_once_nobody_can_still_accept_an_invitation() -> None:
    donor, admin = new_donor(), administrator()
    offer = _offer(donor, admin)
    with pytest.raises(ConflictError, match="invitation"):
        _close(donor)
    revoke_invitation(current(admin), offer.invitation.pk)
    assert _close(donor).archived_at


def test_an_invitation_to_a_closed_donor_is_no_longer_valid() -> None:
    donor = new_donor()
    offer = _offer(donor, administrator())
    with rls_transaction(SYSTEM_CONTEXT):
        DonorPartner.objects.filter(pk=donor.pk).update(archived_at=timezone.now(), archive_reason="Closed")
    with pytest.raises(ValidationError, match="invalid or has expired"):
        accept_invitation(offer.token, GOOD_PASSWORD)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not RoleGrant.objects.filter(scope_id=donor.pk).exists()


def test_reports_of_a_closed_donor_stay_with_staff() -> None:
    donor = new_donor()
    contact, keeper = donor_person(donor), staff(Role.LEADERSHIP_COORDINATOR)
    report, now = report_for(donor), timezone.now()

    def listed(person: AppUser) -> list[Document]:
        place = Place(Purpose.DONOR_REPORT, ScopeType.DONOR_PARTNER, donor.pk)
        return list(list_documents(person, place, now=now, cursor=None, limit=5).items)

    assert listed(contact) == listed(keeper) == [report]
    with rls_transaction(SYSTEM_CONTEXT):
        DonorPartner.objects.filter(pk=donor.pk).update(archived_at=now, archive_reason="Closed")
    with pytest.raises(PermissionDeniedError):
        listed(contact)
    with pytest.raises(NotFoundError):
        find_document(contact, report.pk, now)
    assert listed(keeper) == [report]


def test_nobody_decides_about_the_donor_they_represent() -> None:
    donor = new_donor()
    event, _ = supported(students(6))
    link = funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    both, other = new_account("On both sides"), staff(Role.LEADERSHIP_COORDINATOR)
    as_staff = grant(both, Role.LEADERSHIP_COORDINATOR)
    grant(both, Role.DONOR_PARTNER, ScopeType.DONOR_PARTNER, scope_id=donor.pk, scope_ref=donor.partner_code)
    now = timezone.now()
    for attempt in (
        lambda: snapshots.prepare_snapshot(both, donor.pk, link.pk, now=now),
        lambda: sponsorship.list_consenting(both, donor.pk, now=now),
        lambda: partners.archive_donor(both, donor.pk, "Closed", ExpectedVersion(donor.version), now=now),
    ):
        with under(as_staff), pytest.raises(PermissionDeniedError, match="recused"):
            attempt()
    assert snapshots.prepare_snapshot(other, donor.pk, link.pk, now=now)


def test_nobody_adds_reports_for_the_donor_they_represent() -> None:
    donor, another = new_donor(), new_donor("Another Example")
    both = new_account("On both sides")
    as_staff = grant(both, Role.LEADERSHIP_COORDINATOR)
    grant(both, Role.DONOR_PARTNER, ScopeType.DONOR_PARTNER, scope_id=donor.pk, scope_ref=donor.partner_code)
    now = timezone.now()
    own, others = (Place(Purpose.DONOR_REPORT, ScopeType.DONOR_PARTNER, one.pk) for one in (donor, another))
    with under(as_staff):
        with pytest.raises(PermissionDeniedError, match="recused"):
            register_document(both, own, "Report.pdf", now=now)
        assert register_document(both, others, "Report.pdf", now=now)
        assert list_documents(both, own, now=now, cursor=None, limit=5).items == []


def test_every_table_about_donors_is_closed_unless_a_rule_opens_it() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relkind = 'r' AND "
            "(relname LIKE 'donors\\_%%' OR relname = %s)",
            [row_access.CONSENT],
        )
        found = {name: (enabled, forced) for name, enabled, forced in cursor.fetchall()}
    assert (
        set(found)
        == set(row_access.TABLES)
        == {
            *(model._meta.db_table for model in apps.get_app_config("donors").get_models()),
            row_access.CONSENT,
        }
    )
    assert set(found.values()) == {(True, True)}


def test_the_rules_name_the_same_roles_as_the_policy() -> None:
    def names(action: Action) -> set[str]:
        return {role.value for role in RULES[action].roles}

    assert set(row_access.STAFF) == names(Action.DONOR_VIEW) == names(Action.SPONSORSHIP_CARD_PREPARE)
    assert {*row_access.STAFF, *row_access.CUSTODIANS} == names(Action.SPONSORSHIP_POLICY_VIEW)
    assert set(row_access.DONOR) == names(Action.DONOR_PORTAL_VIEW)
    assert set(row_access.OWNERS) == names(Action.PORTAL_SPONSORSHIP_CONSENT)


def test_the_live_consent_check_is_not_open_to_everyone() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT has_function_privilege('public', %s, 'EXECUTE'), has_function_privilege(%s, %s, 'EXECUTE')",
            [row_access.LIVE_CONSENT_SIGNATURE, PROBE_ROLE, row_access.LIVE_CONSENT_SIGNATURE],
        )
        assert cursor.fetchone() == (False, True)


@pytest.mark.parametrize("scope", [ScopeType.ORGANIZATION, ScopeType.SCHOOL, ScopeType.EVENT])
def test_the_role_is_held_over_one_donor_only(scope: ScopeType) -> None:
    user, donor = new_account(), new_donor()
    with pytest.raises(DatabaseError), transaction.atomic():
        grant(user, Role.DONOR_PARTNER, scope, scope_id=None if scope is ScopeType.ORGANIZATION else donor.pk)
    with pytest.raises(ValidationError):
        grant_role(
            administrator(), GrantRequest(user_id=user.pk, role=Role.DONOR_PARTNER, scope_type=scope, reason="Asked")
        )


def _give(donor: DonorPartner, by: Any) -> Any:
    return grant_role(
        by,
        GrantRequest(
            user_id=new_account().pk,
            role=Role.DONOR_PARTNER,
            scope_type=ScopeType.DONOR_PARTNER,
            scope_id=donor.pk,
            reason="Their contact person",
        ),
    )


def test_a_closed_donor_gets_no_new_people_and_opens_nothing() -> None:
    donor, admin = new_donor(), administrator()
    contact = donor_person(donor)
    _give(donor, admin)
    keeper = staff(Role.LEADERSHIP_COORDINATOR)
    with pytest.raises(ConflictError, match="End the access"):
        partners.archive_donor(keeper, donor.pk, "Closed", ExpectedVersion(donor.version), now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        DonorPartner.objects.filter(pk=donor.pk).update(archived_at=timezone.now(), archive_reason="Closed")
    with pytest.raises(ConflictError, match="closed"):
        _give(donor, current(admin))
    with pytest.raises(NotFoundError, match="closed"):
        portal.overview(contact, now=timezone.now())


def test_a_donor_cannot_read_what_staff_wrote_about_them() -> None:
    contact = donor_person(new_donor())
    with rls_transaction(context_of(contact)):
        assert not DonorPartner.objects.exists()
    with pytest.raises(PermissionDeniedError):
        partners.list_donors(contact, cursor=None, limit=10, now=timezone.now())


def test_erasing_a_donor_keeps_the_code_and_nothing_that_names_them() -> None:
    world = new_sponsorship()
    card = world.published()
    donor = world.donor
    with rls_transaction(SYSTEM_CONTEXT):
        subject = registry.load_subject(DONOR_PARTNER, donor.pk)
        assert subject is not None
        registry.erase(subject)
        row = DonorPartner.objects.values().get(pk=donor.pk)
        card.refresh_from_db()
    assert row["partner_code"] == donor.partner_code
    assert re.fullmatch(r"DNR-[0-9A-Z]{6}", row["partner_code"])
    assert row["display_name"] == ERASED_TEXT
    left = " ".join(str(value) for value in row.values())
    for word in ("Example Foundation", "@example.invalid", "+254", "Example Street", "gala", "US"):
        assert word not in left
    assert not row["allow_named_sponsorship"]
    assert card.revoked_at is not None
    assert registry.own_ids(world.contact.pk)[DONOR_PARTNER] == {donor.pk}


def test_erasing_an_adult_removes_the_words_a_donor_read() -> None:
    world = new_sponsorship()
    card = world.published()
    with rls_transaction(SYSTEM_CONTEXT):
        subject = registry.load_subject("beneficiary", world.person.pk)
        assert subject is not None
        assert card.pk in subject.records
        registry.erase(subject)
        card.refresh_from_db()
    assert {card.display_first_name, card.programme_stage_label, card.approved_narrative} == {ERASED_TEXT}
    assert card.revoked_at is not None


def test_every_stored_field_is_classified() -> None:
    assert registry.unclassified() == []


def test_a_donor_sees_what_they_fund_and_nobody_elses() -> None:
    event, _ = supported(students(1))
    donor, other = new_donor(), new_donor("Another Example")
    link = funds(donor, ProgrammeKind.PROGRAMME_EVENT, event.pk)
    keeper = staff(Role.LEADERSHIP_COORDINATOR)
    milestone = partners.add_milestone(
        keeper,
        donor.pk,
        link.pk,
        title="Fees paid",
        summary="",
        due_on=None,
        reached_on=None,
        now=timezone.now(),
    )
    partners.reach_milestone(keeper, donor.pk, milestone.pk, timezone.localdate(), now=timezone.now())
    [seen] = portal.overview(donor_person(donor), now=timezone.now()).programmes
    assert [item.reached_on for item in seen.milestones.all()] == [timezone.localdate()]
    assert portal.overview(donor_person(other), now=timezone.now()).programmes == []


def test_the_code_of_a_donor_never_changes() -> None:
    donor = new_donor()
    with pytest.raises(DatabaseError), as_probe(SYSTEM_CONTEXT), transaction.atomic():
        DonorPartner.objects.filter(pk=donor.pk).update(partner_code="DNR-222222")
