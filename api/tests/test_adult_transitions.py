"""Coming of age: who counts as a minor, how an adult takes over their own record, and what guardians lose."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from io import StringIO
from typing import Any

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.beneficiaries.domain.majority import (
    CONSENT_POLICY_VERSION,
    ConsentAction,
    ConsentPurpose,
    GuardianConsentStatus,
    MajorityStatus,
    adult_from,
    is_adult,
)
from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import AdultDataConsentRecord, Beneficiary, MajorityTransitionCase
from apps.beneficiaries.services import majority_transition as transitions
from apps.beneficiaries.services import merges, records
from apps.beneficiaries.services.sealed_text import reveal
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, Invitation, RoleGrant
from apps.identity.services.grants import GrantRequest, grant_role
from apps.identity.services.invitations import (
    InvitationRequest,
    IssuedInvitation,
    accept_invitation,
    create_invitation,
    issue_invitation,
)
from apps.platform.domain.errors import (
    CompartmentRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.models import OutboxMessage, RestoreTombstone
from apps.platform.records import ExpectedVersion
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.services import applications
from apps.scholarships.services.queries import list_portal_applications
from tests.conftest import GOOD_PASSWORD, as_probe, context_of, grant, under
from tests.people import (
    give,
    graduate_account,
    graduate_scope,
    new_account,
    new_beneficiary,
    new_graduate,
    new_school,
    staff,
)
from tests.scholarships.support import open_cycle

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("application_role")]
AGREED = {purpose: ConsentAction.GRANTED for purpose in ConsentPurpose}


def _born(years_ago: int, **shift: int) -> date:
    today = timezone.localdate()
    return today.replace(year=today.year - years_ago, day=min(today.day, 28)) + timedelta(**shift)


def _case_of(row: Beneficiary) -> MajorityTransitionCase:
    transitions.queue_majority_transitions(now=timezone.now())
    with rls_transaction(SYSTEM_CONTEXT):
        return MajorityTransitionCase.objects.get(beneficiary=row)


def _now_stored(row: Beneficiary) -> Beneficiary:
    with rls_transaction(SYSTEM_CONTEXT):
        return Beneficiary.objects.get(pk=row.pk)


def _verify(by: AppUser, case: MajorityTransitionCase, version: int = 1, **details: Any) -> transitions.CaseView:
    evidence = transitions.AgeEvidence("ID file 12", "Seen the original", **(details or {"date_of_birth": _born(20)}))
    return transitions.verify_majority_eligibility(
        by, case.pk, evidence, expected=ExpectedVersion(version), now=timezone.now()
    )


def _guardian_of(row: Beneficiary) -> AppUser:
    guardian = new_account("Guardian")
    scope = graduate_scope(row)
    grant(guardian, Role.GUARDIAN_PROXY, ScopeType.GRADUATE, scope_id=scope.pk, scope_ref=scope.name)
    return guardian


def _asked(name: str = "Baraka Example") -> tuple[AppUser, Beneficiary, MajorityTransitionCase]:
    """An adult with an account, whose age was confirmed and who has not answered yet."""
    user, row = new_graduate(new_school(), name)
    confirmed = _verify(staff(Role.RECORDS_STEWARD), _case_of(row))
    return user, row, _invite(staff(Role.SYSTEM_ADMIN), confirmed, None).case


def _answer(user: AppUser, answers: Any = None, **extra: Any) -> transitions.OwnConsent:
    return transitions.record_adult_student_consent(
        user, answers or AGREED, policy_version=CONSENT_POLICY_VERSION, now=timezone.now(), **extra
    )


@pytest.mark.parametrize(
    ("born", "year", "since"),
    [
        (date(2008, 5, 4), None, date(2026, 5, 4)),
        (date(2008, 2, 29), None, date(2026, 3, 1)),
        (None, 2008, date(2027, 1, 1)),
        (date(2008, 5, 4), 2008, date(2026, 5, 4)),
        (None, None, None),
    ],
)
def test_the_first_day_someone_is_certainly_an_adult(born: date | None, year: int | None, since: date | None) -> None:
    assert adult_from(born, year) == since
    if since is None:
        assert not is_adult(born, year, date(2100, 1, 1))
    else:
        assert is_adult(born, year, since)
        assert not is_adult(born, year, since - timedelta(days=1))


def test_adults_and_people_of_unknown_age_are_queued_once() -> None:
    school = new_school()
    wanted = [
        new_beneficiary(school, "Adult", date_of_birth=_born(18), birth_year=_born(18).year),
        new_beneficiary(school, "Unknown"),
        new_beneficiary(school, "By year", birth_year=timezone.localdate().year - 19),
    ]
    new_beneficiary(school, "Minor", date_of_birth=_born(17), birth_year=_born(17).year)
    new_beneficiary(school, "Perhaps a minor", birth_year=timezone.localdate().year - 18)
    new_beneficiary(school, "Student", stage=BeneficiaryStage.SECONDARY.value)
    out = StringIO()
    call_command("kh_queue_majority_transitions", stdout=out)
    with rls_transaction(SYSTEM_CONTEXT):
        assert set(MajorityTransitionCase.objects.values_list("beneficiary_id", flat=True)) == {
            row.pk for row in wanted
        }
    assert transitions.queue_majority_transitions(now=timezone.now()) == 0


def test_confirming_an_age_records_who_and_on_what() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    view = _verify(steward, _case_of(row))
    assert (view.case.status, view.case.version) == (MajorityStatus.VERIFIED_ELIGIBLE, 2)
    stored = _now_stored(row)
    assert (stored.dob_verified_by_id, stored.date_of_birth, stored.birth_year) == (
        steward.pk,
        _born(20),
        _born(20).year,
    )
    assert stored.attained_majority_at is not None
    assert timezone.localdate(stored.attained_majority_at) == adult_from(_born(20), None)


@pytest.mark.parametrize("details", [{"date_of_birth": _born(17)}, {"birth_year": timezone.localdate().year - 18}])
def test_a_minor_is_not_confirmed_as_an_adult(details: dict[str, Any]) -> None:
    row = new_beneficiary(new_school())
    case = _case_of(row)
    with pytest.raises(ConflictError, match="still a minor"):
        _verify(staff(Role.RECORDS_STEWARD), case, **details)
    assert _now_stored(row).dob_verified_at is None


@pytest.mark.security_authz
def test_a_guardian_another_school_or_a_stale_version_cannot_confirm() -> None:
    school = new_school()
    row = new_beneficiary(school)
    case = _case_of(row)
    guardian = _guardian_of(row)
    steward_grant = grant(guardian, Role.RECORDS_STEWARD)
    with under(steward_grant), pytest.raises(PermissionDeniedError, match="guardian"):
        _verify(guardian, case)
    with pytest.raises(NotFoundError):
        _verify(staff(Role.RECORDS_STEWARD, new_school()), case)
    with pytest.raises(PreconditionFailedError):
        _verify(staff(Role.RECORDS_STEWARD), case, version=3)


def test_changing_the_birth_details_undoes_the_confirmation() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    _verify(steward, _case_of(row))
    stored = _now_stored(row)
    records.update_beneficiary(steward, row.pk, ExpectedVersion(stored.version), {"date_of_birth": _born(25)})
    again = _now_stored(row)
    assert (again.dob_verified_at, again.attained_majority_at) == (None, None)
    with rls_transaction(SYSTEM_CONTEXT):
        assert MajorityTransitionCase.objects.get(beneficiary=row).status == MajorityStatus.PENDING_VERIFICATION


def test_another_steward_corrects_a_birth_date_someone_else_confirmed() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    _verify(staff(Role.SYSTEM_ADMIN), _case_of(row))
    records.update_beneficiary(steward, row.pk, ExpectedVersion(_now_stored(row).version), {"date_of_birth": _born(25)})
    again, case = _now_stored(row), _case_of(row)
    assert (again.date_of_birth, again.dob_verified_by_id) == (_born(25), None)
    assert (case.status, case.verified_by_id) == (MajorityStatus.PENDING_VERIFICATION, None)


def _invite(
    by: AppUser, view: transitions.CaseView, email: str | None = "adult@example.invalid"
) -> transitions.CaseView:
    return transitions.issue_majority_portal_invitation(
        by,
        view.case.pk,
        email=email,
        reason="Came of age",
        expected=ExpectedVersion(view.case.version),
        now=timezone.now(),
    )


@pytest.mark.security_authz
def test_someone_else_invites_the_new_adult() -> None:
    row, admin = new_beneficiary(new_school()), staff(Role.SYSTEM_ADMIN)
    confirmed = _verify(admin, _case_of(row))
    with pytest.raises(PermissionDeniedError):
        _invite(admin, confirmed)
    invited = _invite(staff(Role.SYSTEM_ADMIN), confirmed)
    assert invited.case.status == MajorityStatus.PORTAL_INVITED
    assert invited.case.invitation_id is not None
    with rls_transaction(SYSTEM_CONTEXT):
        sent = Invitation.objects.get(pk=invited.case.invitation_id)
    assert (sent.intended_role, sent.scope_type, sent.scope_id) == (Role.GRADUATE, ScopeType.GRADUATE, row.pk)
    assert sent.scope_ref == row.kh_code
    with pytest.raises(ConflictError):
        _invite(staff(Role.SYSTEM_ADMIN), invited)


def test_consent_opens_the_record_and_ends_every_guardians_access_together() -> None:
    user, row, _case = _asked()
    guardian = _guardian_of(row)
    before = guardian.authorization_revision
    done = _answer(user, {**AGREED, ConsentPurpose.PUBLIC_STORIES: ConsentAction.DECLINED}, note="Call me first")
    assert done.case is not None
    assert (done.case.status, done.case.guardian_grants_sunset) == (MajorityStatus.COMPLETED, 1)
    stored = _now_stored(row)
    assert stored.adult_consent_recorded_at is not None
    assert stored.guardian_consent_status == GuardianConsentStatus.NOT_APPLICABLE
    with rls_transaction(SYSTEM_CONTEXT):
        ended = RoleGrant.objects.get(user=guardian)
        assert ended.revoked_at is not None
        assert RestoreTombstone.objects.filter(target_id=ended.pk).exists()
        assert OutboxMessage.objects.filter(event_type="identity.grant_revoked").count() == 1
        assert AppUser.objects.get(pk=guardian.pk).authorization_revision > before
        kept = {item.purpose_code: item for item in AdultDataConsentRecord.objects.filter(beneficiary=row)}
        assert {code: item.consent_action for code, item in kept.items()} == {
            "programme_records": "granted",
            "programme_contact": "granted",
            "public_stories": "declined",
        }
        sealed = kept["programme_records"].sealed_note
        assert "Call me first" not in sealed
        reveal(kept.values(), "sealed_note")
        assert {item.sealed_note for item in kept.values()} == {"Call me first"}
    with pytest.raises(ConflictError):
        _answer(user)


def test_whoever_can_be_linked_to_a_record_can_answer_for_it() -> None:
    assert RULES[Action.PORTAL_ADULT_CONSENT].roles == records.GRADUATE_ROLES


@pytest.mark.security_authz
def test_a_facilitator_answers_for_their_own_record_and_for_nobody_else() -> None:
    school = new_school()
    people = []
    for name in ("Amani Example", "Baraka Example"):
        user = new_account(name)
        give(user, Role.GRADUATE_FACILITATOR, school, valid_until=timezone.now() + timedelta(days=30))
        people.append((user, new_beneficiary(school, name, user=user)))
    (first, own), (second, other) = people
    _invite(staff(Role.SYSTEM_ADMIN), _verify(staff(Role.RECORDS_STEWARD), _case_of(own)), None)
    assert transitions.own_consent(second, now=timezone.now()).case is None
    with pytest.raises(NotFoundError):
        _answer(second)
    asked = transitions.own_consent(first, now=timezone.now()).case
    assert asked is not None
    assert (asked.beneficiary_id, asked.status) == (own.pk, MajorityStatus.ADULT_CONSENT_PENDING)
    done = _answer(first).case
    assert done is not None
    assert done.status == MajorityStatus.COMPLETED
    assert _now_stored(own).adult_consent_recorded_at is not None
    assert _now_stored(other).adult_consent_recorded_at is None


def test_nothing_changes_when_any_part_of_consent_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    user, row, case = _asked()
    guardian = _guardian_of(row)

    def fail(*_: object) -> None:
        raise ConflictError("Another account is linked to this record.")

    monkeypatch.setattr(transitions, "_open_to_owner", fail)
    with pytest.raises(ConflictError):
        _answer(user)
    with rls_transaction(SYSTEM_CONTEXT):
        assert RoleGrant.objects.get(user=guardian).revoked_at is None
        assert not AdultDataConsentRecord.objects.exists()
        case.refresh_from_db()
    assert case.status == MajorityStatus.ADULT_CONSENT_PENDING


def test_an_answer_is_complete_and_given_to_the_current_wording() -> None:
    user, _row, _case = _asked()
    for answers in (
        {ConsentPurpose.PROGRAMME_RECORDS: ConsentAction.GRANTED},
        {**AGREED, ConsentPurpose.PROGRAMME_RECORDS: ConsentAction.DECLINED},
        {**AGREED, ConsentPurpose.PROGRAMME_CONTACT: ConsentAction.WITHDRAWN},
    ):
        with pytest.raises(ValidationError):
            _answer(user, answers)
    with pytest.raises(ConflictError):
        transitions.record_adult_student_consent(user, AGREED, policy_version="older", now=timezone.now())


@pytest.mark.security_authz
def test_only_the_person_asked_can_answer() -> None:
    _asked()
    stranger, _ = new_graduate(new_school(), "Someone Else")
    with pytest.raises(NotFoundError):
        _answer(stranger)
    with pytest.raises(PermissionDeniedError):
        _answer(staff(Role.RECORDS_STEWARD))


@pytest.mark.security_authz
def test_an_account_linked_by_mistake_cannot_take_the_record_back() -> None:
    wrong, row, case = _asked()
    steward, right = staff(Role.RECORDS_STEWARD), new_account("The right person")
    grant(right, Role.GRADUATE, ScopeType.GRADUATE, scope_id=graduate_scope(row).pk, scope_ref="Their own")
    records.unlink_account(steward, row.pk, ExpectedVersion(_now_stored(row).version))
    with pytest.raises(NotFoundError):
        _answer(wrong)
    assert (_case_of(row).status, _case_of(row).adult_user_id) == (MajorityStatus.VERIFIED_ELIGIBLE, None)
    records.link_account(steward, row.pk, ExpectedVersion(_now_stored(row).version), right.pk)
    _answer(right)
    assert (_now_stored(row).user_id, _case_of(row).pk) == (right.pk, case.pk)


@pytest.mark.production_database
@pytest.mark.security_authz
def test_another_account_does_not_inherit_the_answer_of_the_one_before() -> None:
    wrong, row, _ = _asked()
    _answer(wrong)
    assert not _is_minor(row.pk)
    steward, right = staff(Role.RECORDS_STEWARD), new_account("The right person")
    grant(right, Role.GRADUATE, ScopeType.GRADUATE, scope_id=graduate_scope(row).pk, scope_ref="Their own")
    records.unlink_account(steward, row.pk, ExpectedVersion(_now_stored(row).version))
    assert (_case_of(row).status, _case_of(row).adult_user_id) == (MajorityStatus.VERIFIED_ELIGIBLE, None)
    assert _is_minor(row.pk)
    records.link_account(steward, row.pk, ExpectedVersion(_now_stored(row).version), right.pk)
    case = transitions.own_consent(right, now=timezone.now()).case
    assert case is not None
    assert (case.status, case.completed_at) == (MajorityStatus.ADULT_CONSENT_PENDING, None)
    assert _now_stored(row).adult_consent_recorded_at is None
    assert _is_minor(row.pk)
    assert transitions.own_consent(wrong, now=timezone.now()).case is None
    _answer(right)
    assert not _is_minor(row.pk)
    with rls_transaction(SYSTEM_CONTEXT):
        answers = AdultDataConsentRecord.objects.filter(beneficiary=row)
        assert {answers.filter(user=person).count() for person in (wrong, right)} == {len(ConsentPurpose)}


@pytest.mark.security_authz
def test_whoever_confirmed_the_age_opens_the_portal_in_no_way() -> None:
    school = new_school()
    steward, admin = staff(Role.RECORDS_STEWARD), staff(Role.SYSTEM_ADMIN)
    user, linked = new_graduate(school)
    confirmed = _verify(admin, _case_of(linked))
    assert confirmed.case.status == MajorityStatus.VERIFIED_ELIGIBLE
    with pytest.raises(NotFoundError):
        _answer(user)
    with pytest.raises(PermissionDeniedError):
        _invite(admin, confirmed, None)
    assert _invite(staff(Role.SYSTEM_ADMIN), confirmed, None).case.adult_user_id == user.pk

    other = new_beneficiary(school)
    account = new_account("The new adult")
    grant(account, Role.GRADUATE, ScopeType.GRADUATE, scope_id=graduate_scope(other).pk, scope_ref="Their own")
    _verify(steward, _case_of(other))
    version = ExpectedVersion(_now_stored(other).version)
    with pytest.raises(PermissionDeniedError, match="Someone other"):
        records.link_account(steward, other.pk, version, account.pk)
    assert (_now_stored(other).user_id, _case_of(other).status) == (None, MajorityStatus.VERIFIED_ELIGIBLE)
    records.link_account(staff(Role.RECORDS_STEWARD), other.pk, version, account.pk)
    assert _case_of(other).status == MajorityStatus.ADULT_CONSENT_PENDING


def test_an_invitation_needs_an_address_and_a_linked_account_needs_none() -> None:
    school = new_school()
    steward, admin = staff(Role.RECORDS_STEWARD), staff(Role.SYSTEM_ADMIN)
    _, linked = new_graduate(school)
    with pytest.raises(ValidationError, match="email"):
        _invite(admin, _verify(steward, _case_of(new_beneficiary(school))), None)
    with pytest.raises(ConflictError, match="already linked"):
        _invite(admin, _verify(steward, _case_of(linked)))


def _merge_request(duplicate: Beneficiary, kept: Beneficiary) -> uuid.UUID:
    return merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        duplicate.pk,
        kept.pk,
        source_version=_now_stored(duplicate).version,
        target_version=_now_stored(kept).version,
        reason="Same person",
    ).pk


def test_a_merge_that_brings_an_account_asks_that_person_for_consent() -> None:
    school = new_school()
    user, duplicate = new_graduate(school)
    kept, admin = new_beneficiary(school), staff(Role.SYSTEM_ADMIN)
    _verify(admin, _case_of(kept))
    asked = _merge_request(duplicate, kept)
    with pytest.raises(PermissionDeniedError, match="Someone other"):
        merges.approve_merge(admin, asked)
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), asked)
    case = _case_of(kept)
    assert (case.status, case.adult_user_id) == (MajorityStatus.ADULT_CONSENT_PENDING, user.pk)


@pytest.mark.security_authz
def test_no_guardian_comes_with_a_duplicate_of_someone_who_answered() -> None:
    user, kept, _ = _asked()
    _answer(user)
    duplicate = new_beneficiary(new_school())
    asked = _merge_request(duplicate, kept)
    guardian, admin = _guardian_of(duplicate), staff(Role.SYSTEM_ADMIN)
    with pytest.raises(ConflictError, match="guardian"):
        merges.approve_merge(admin, asked)
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=guardian).update(revoked_at=timezone.now())
    place: dict[str, Any] = {"scope_type": ScopeType.GRADUATE, "scope_id": duplicate.pk}
    parent = InvitationRequest(
        email="parent@example.invalid", intended_role=Role.GUARDIAN_PROXY, reason="Their parent", **place
    )
    issued = issue_invitation(admin, parent)
    with pytest.raises(ConflictError, match="guardian"):
        merges.approve_merge(admin, asked)
    with rls_transaction(SYSTEM_CONTEXT):
        Invitation.objects.filter(pk=issued.invitation.pk).update(revoked_at=timezone.now())
    merges.approve_merge(admin, asked)
    with pytest.raises(ConflictError, match="answers for themselves"):
        issue_invitation(admin, parent)


def test_a_guardian_on_a_duplicate_merged_before_the_answer_loses_access_with_it() -> None:
    user, kept, _ = _asked()
    duplicate = new_beneficiary(new_school())
    guardian = _guardian_of(duplicate)
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), _merge_request(duplicate, kept))
    _answer(user)
    with rls_transaction(SYSTEM_CONTEXT):
        assert RoleGrant.objects.get(user=guardian).revoked_at is not None


def test_an_answer_is_refused_when_a_duplicate_brought_a_guardian_meanwhile(monkeypatch: pytest.MonkeyPatch) -> None:
    user, kept, case = _asked()
    duplicate = new_beneficiary(new_school())
    guardian = _guardian_of(duplicate)
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), _merge_request(duplicate, kept))
    read = transitions._duplicates
    stale: list[list[uuid.UUID]] = [[]]
    monkeypatch.setattr(transitions, "_duplicates", lambda row_id: stale.pop() if stale else read(row_id))
    with pytest.raises(ConflictError, match="Try again"):
        _answer(user)
    with rls_transaction(SYSTEM_CONTEXT):
        assert RoleGrant.objects.get(user=guardian).revoked_at is None
        case.refresh_from_db()
    assert case.status == MajorityStatus.ADULT_CONSENT_PENDING
    _answer(user)
    with rls_transaction(SYSTEM_CONTEXT):
        assert RoleGrant.objects.get(user=guardian).revoked_at is not None


@pytest.mark.security_authz
def test_nobody_becomes_the_guardian_of_someone_who_answered_for_themselves() -> None:
    user, row, _ = _asked()
    admin, scope = staff(Role.SYSTEM_ADMIN), graduate_scope(row)
    place: dict[str, Any] = {"scope_type": ScopeType.GRADUATE, "scope_id": scope.pk, "reason": "Their parent"}
    asked = InvitationRequest(email="parent@example.invalid", intended_role=Role.GUARDIAN_PROXY, **place)
    issued = issue_invitation(admin, asked)
    _answer(user)
    with pytest.raises(ValidationError):
        accept_invitation(issued.token, GOOD_PASSWORD)
    with pytest.raises(ConflictError, match="answers for themselves"):
        issue_invitation(admin, asked)
    with pytest.raises(ConflictError, match="answers for themselves"):
        grant_role(admin, GrantRequest(user_id=new_account().pk, role=Role.GUARDIAN_PROXY, **place))


def test_an_invited_adult_accepts_answers_and_gets_their_record(monkeypatch: pytest.MonkeyPatch) -> None:
    issued: list[IssuedInvitation] = []
    make = create_invitation

    def keep(*args: Any) -> IssuedInvitation:
        issued.append(make(*args))
        return issued[-1]

    monkeypatch.setattr(transitions, "create_invitation", keep)
    row = new_beneficiary(new_school())
    _invite(staff(Role.SYSTEM_ADMIN), _verify(staff(Role.RECORDS_STEWARD), _case_of(row)))
    person = accept_invitation(issued[0].token, GOOD_PASSWORD)
    assert _now_stored(row).user_id is None
    assert transitions.own_consent(person, now=timezone.now()).case is not None
    _answer(person)
    assert _now_stored(row).user_id == person.pk


@pytest.mark.security_authz
def test_guardians_stay_out_while_the_person_is_asked_again() -> None:
    user, row, _ = _asked()
    _answer(user)
    graduate_scope(row)
    admin = staff(Role.SYSTEM_ADMIN)
    place: dict[str, Any] = {"scope_type": ScopeType.GRADUATE, "scope_id": row.pk, "reason": "Their parent"}

    def refuse_a_guardian() -> None:
        with pytest.raises(ConflictError, match="answers for themselves"):
            grant_role(admin, GrantRequest(user_id=new_account().pk, role=Role.GUARDIAN_PROXY, **place))
        with pytest.raises(ConflictError, match="answers for themselves"):
            issue_invitation(
                admin,
                InvitationRequest(email="parent@example.invalid", intended_role=Role.GUARDIAN_PROXY, **place),
            )

    records.unlink_account(staff(Role.RECORDS_STEWARD), row.pk, ExpectedVersion(_now_stored(row).version))
    assert _case_of(row).status == MajorityStatus.VERIFIED_ELIGIBLE
    refuse_a_guardian()
    records.link_account(
        staff(Role.RECORDS_STEWARD), row.pk, ExpectedVersion(_now_stored(row).version), graduate_account().pk
    )
    assert _case_of(row).status == MajorityStatus.ADULT_CONSENT_PENDING
    refuse_a_guardian()


@pytest.mark.security_authz
@pytest.mark.parametrize("answered_is_kept", [True, False])
def test_no_merge_joins_a_guardian_with_someone_who_ever_answered(answered_is_kept: bool) -> None:
    user, answered, _ = _asked()
    _answer(user)
    records.unlink_account(staff(Role.RECORDS_STEWARD), answered.pk, ExpectedVersion(_now_stored(answered).version))
    other = new_beneficiary(new_school())
    _verify(staff(Role.RECORDS_STEWARD), _case_of(other))
    guardian = _guardian_of(other)
    source, target = (other, answered) if answered_is_kept else (answered, other)
    with pytest.raises(ConflictError, match="guardian"):
        _merge_request(source, target)
    with rls_transaction(SYSTEM_CONTEXT):
        RoleGrant.objects.filter(user=guardian).update(revoked_at=timezone.now())
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), _merge_request(source, target))
    with rls_transaction(SYSTEM_CONTEXT):
        assert transitions.why_no_guardian(Role.GUARDIAN_PROXY, source.pk) is not None
        assert transitions.why_no_guardian(Role.GUARDIAN_PROXY, target.pk) is not None


def _again(user: AppUser) -> AppUser:
    """The account as the person's next request reads it."""
    with rls_transaction(SYSTEM_CONTEXT):
        return AppUser.objects.get(pk=user.pk)


def _applications_of(user: AppUser) -> int:
    page = list_portal_applications(user, graduate_id=None, cursor=None, limit=10, now=timezone.now())
    return len(page.items) + len(page.graduates)


@pytest.mark.security_authz
def test_an_invited_adult_opens_their_scholarships_by_answering_and_loses_them_when_unlinked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = new_beneficiary(new_school())
    tokens: list[str] = []
    monkeypatch.setattr(transitions, "announce_invitation", lambda _, issued: tokens.append(issued.token))
    cycle = open_cycle(staff(Role.SCHOLARSHIP_COORDINATOR))
    _invite(staff(Role.SYSTEM_ADMIN), _verify(staff(Role.RECORDS_STEWARD), _case_of(row)))
    adult = accept_invitation(tokens[0], GOOD_PASSWORD)

    def apply() -> None:
        applications.create_application(
            adult,
            as_graduate=True,
            cycle_id=cycle.pk,
            graduate_id=row.pk,
            course_label="Law",
            now=timezone.now(),
        )

    assert _applications_of(adult) == 0
    with pytest.raises(NotFoundError, match="not linked"):
        apply()
    _answer(adult)
    adult = _again(adult)
    apply()
    assert _applications_of(adult) == 2
    records.unlink_account(staff(Role.RECORDS_STEWARD), row.pk, ExpectedVersion(_now_stored(row).version))
    with rls_transaction(SYSTEM_CONTEXT):
        held = RoleGrant.objects.get(user=adult)
        assert OutboxMessage.objects.filter(
            event_type="identity.grant_revoked", payload__grant_id=str(held.pk)
        ).exists()
    assert held.revoked_at is not None
    for signed_in in (adult, _again(adult)):
        with pytest.raises(CompartmentRequiredError):
            _applications_of(signed_in)


@pytest.mark.security_authz
def test_unlinking_ends_only_the_access_to_that_record() -> None:
    user, row, _ = _asked()
    scope, parent = graduate_scope(row), new_account("Their parent")
    other = graduate_scope(new_beneficiary(new_school(), "Someone else"))
    own = grant(user, Role.GRADUATE, ScopeType.GRADUATE, scope_id=other.pk, scope_ref=other.name)
    for person, role in ((user, Role.GRADUATE), (parent, Role.GUARDIAN_PROXY)):
        grant(person, role, ScopeType.GRADUATE, scope_id=scope.pk, scope_ref=scope.name)
    records.unlink_account(staff(Role.RECORDS_STEWARD), row.pk, ExpectedVersion(_now_stored(row).version))
    with rls_transaction(SYSTEM_CONTEXT):
        ended = RoleGrant.objects.filter(revoked_at__isnull=False)
        assert [(item.user_id, item.scope_id) for item in ended] == [(user.pk, scope.pk)]
        own.refresh_from_db()
    assert own.revoked_at is None


@pytest.mark.security_authz
def test_an_answer_is_refused_when_another_account_is_asked_meanwhile(monkeypatch: pytest.MonkeyPatch) -> None:
    user, row, case = _asked()
    other = new_account("Someone else")
    held = transitions._lock_case

    def moved(case_id: uuid.UUID, beneficiary: Beneficiary) -> MajorityTransitionCase:
        MajorityTransitionCase.objects.filter(pk=case_id).update(adult_user=other)
        return held(case_id, beneficiary)

    monkeypatch.setattr(transitions, "_lock_case", moved)
    with pytest.raises(NotFoundError, match="asked"):
        _answer(user)
    with rls_transaction(SYSTEM_CONTEXT):
        assert not AdultDataConsentRecord.objects.filter(beneficiary=row).exists()
        assert MajorityTransitionCase.objects.get(pk=case.pk).status == MajorityStatus.ADULT_CONSENT_PENDING


def _is_minor(row_id: uuid.UUID) -> bool:
    with rls_transaction(SYSTEM_CONTEXT), connection.cursor() as cursor:
        cursor.execute("SELECT app_beneficiary_is_minor(%s)", [row_id])
        (answer,) = cursor.fetchone()
        return bool(answer)


def _settle(row: Beneficiary, status: MajorityStatus = MajorityStatus.COMPLETED, **fields: Any) -> None:
    now = timezone.now()
    case: dict[str, Any] = {"status": status.value}
    if status is not MajorityStatus.PENDING_VERIFICATION:
        case |= {"verified_at": now, "verified_by": new_account()}
    if status is MajorityStatus.COMPLETED:
        case |= {"completed_at": now, "adult_user": new_account()}
    verified = {"dob_verified_at": now, "dob_verified_by": new_account(), "attained_majority_at": now, **fields}
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=row.pk).update(**verified)
        MajorityTransitionCase.objects.update_or_create(beneficiary=row, defaults=case)


@pytest.mark.production_database
def test_someone_counts_as_a_minor_until_everything_is_certain() -> None:
    this_year = timezone.localdate().year
    school = new_school()

    def person(status: MajorityStatus = MajorityStatus.COMPLETED, **fields: Any) -> uuid.UUID:
        row = new_beneficiary(school)
        _settle(row, status, **fields)
        return row.pk

    assert not _is_minor(person(date_of_birth=_born(20), birth_year=_born(20).year))
    assert not _is_minor(person(birth_year=this_year - 19))
    minors = {
        "unknown": uuid.uuid4(),
        "nothing recorded": new_beneficiary(school).pk,
        "unverified": person(
            birth_year=this_year - 30, dob_verified_at=None, dob_verified_by=None, attained_majority_at=None
        ),
        "turns eighteen this year": person(birth_year=this_year - 18),
        "under age": person(date_of_birth=_born(17), birth_year=_born(17).year),
        "still at school": person(birth_year=this_year - 19, stage=BeneficiaryStage.SECONDARY.value),
        "not finished": person(MajorityStatus.VERIFIED_ELIGIBLE, birth_year=this_year - 19),
    }
    assert {name: _is_minor(row_id) for name, row_id in minors.items()} == dict.fromkeys(minors, True)


@pytest.mark.production_database
def test_a_merged_duplicate_takes_the_answer_of_the_record_kept() -> None:
    school = new_school()
    kept, minor = new_beneficiary(school), new_beneficiary(school)
    _settle(kept, date_of_birth=_born(20), birth_year=_born(20).year)
    merged = {"archived_at": timezone.now(), "archive_reason": "Merged as a duplicate."}
    into_adult, into_minor = new_beneficiary(school), new_beneficiary(school)
    _settle(into_minor, date_of_birth=_born(20), birth_year=_born(20).year)
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=into_adult.pk).update(merged_into=kept, **merged)
        Beneficiary.objects.filter(pk=into_minor.pk).update(merged_into=minor, **merged)
    assert not _is_minor(into_adult.pk)
    assert _is_minor(into_minor.pk)


@pytest.mark.production_database
def test_only_the_server_changes_what_decides_adulthood() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    for change in ({"birth_year": 1990}, {"attained_majority_at": timezone.now()}):
        with pytest.raises(DatabaseError), transaction.atomic(), as_probe(context_of(steward)):
            Beneficiary.objects.filter(pk=row.pk).update(**change)


@pytest.mark.production_database
def test_the_question_leaves_the_caller_as_they_were() -> None:
    row, steward = new_beneficiary(new_school()), staff(Role.RECORDS_STEWARD)
    with as_probe(context_of(steward)), connection.cursor() as cursor:
        cursor.execute("SELECT app_beneficiary_is_minor(%s), app_is_system()", [row.pk])
        assert cursor.fetchone() == (True, False)


def test_the_day_of_birth_is_checked_where_it_is_first_entered() -> None:
    school, steward = new_school(), staff(Role.RECORDS_STEWARD)
    made = records.create_beneficiary(
        steward,
        records.BeneficiaryDetails(
            school_id=school.pk,
            full_name="Neema Example",
            stage=BeneficiaryStage.COLLEGE,
            date_of_birth=date(2004, 3, 2),
        ),
    )
    assert _now_stored(made).birth_year == 2004
    with pytest.raises(ValidationError):
        records.create_beneficiary(
            steward,
            records.BeneficiaryDetails(
                school_id=school.pk,
                full_name="Neema Example",
                stage=BeneficiaryStage.COLLEGE,
                date_of_birth=date(2004, 3, 2),
                birth_year=2003,
            ),
        )
