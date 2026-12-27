"""Moving a beneficiary who came of age from their guardians' consent to their own.

One person confirms the age on evidence. Another opens the portal: they invite the new adult, link their account, or
ask the account that is already linked. The new adult then answers for themselves, which links their account, ends
their guardians' access and closes the case together.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.beneficiaries.domain.majority import (
    AGE_OF_MAJORITY,
    CONSENT_POLICY_VERSION,
    PROGRESS,
    REQUIRED_PURPOSES,
    ConsentAction,
    ConsentPurpose,
    GuardianConsentStatus,
    MajorityStatus,
    adult_from,
    is_adult,
)
from apps.beneficiaries.domain.values import BeneficiaryStage
from apps.beneficiaries.models import AdultDataConsentRecord, Beneficiary, MajorityTransitionCase
from apps.beneficiaries.services.access import (
    authorize_on,
    hold_beneficiaries,
    lineage,
    lock_beneficiary,
    not_about,
    portal_decision,
)
from apps.beneficiaries.services.birth_details import birth_details, refuse_opening_alone
from apps.beneficiaries.services.merge_steps import register_merge_check, register_merge_step
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND, seal_text
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, Invitation, RoleGrant, ScopeNode
from apps.identity.services.authorization import acting_role, require_current
from apps.identity.services.grants import announce_ended, end_grant
from apps.identity.services.invitations import (
    InvitationRequest,
    announce_invitation,
    create_invitation,
    withdraw_invitation,
)
from apps.identity.services.locking import lock_accounts
from apps.identity.services.scopes import hold_scope, register_record_scope
from apps.platform.domain.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from apps.platform.records import VersionGuard
from apps.platform.services.audit import record_audit_event
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.retention.services.subject_keys import refuse_if_erased
from apps.schools.services.access import acting_as, reach_for

CASE_LABEL = "Majority case"
_NOT_ASKED = "Nobody has asked for your consent yet."
QUEUE_BATCH = 500
_NEWEST = Keyset("majority-transitions", ("-created_at", "-id"))
_BY_CONSENT = "The person came of age and gave their own consent."


@dataclass(frozen=True, slots=True)
class CaseView:
    case: MajorityTransitionCase
    beneficiary: Beneficiary
    invitation_expires_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class CasePage:
    items: list[CaseView]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class AgeEvidence:
    document_ref: str
    note: str
    date_of_birth: date | None = None
    birth_year: int | None = None


def _views(cases: Sequence[MajorityTransitionCase]) -> list[CaseView]:
    """Call as the person reading, who was shown the cases. Invitations are read as the system."""
    with rls_transaction(SYSTEM_CONTEXT):
        wanted = [case.invitation_id for case in cases if case.invitation_id is not None]
        ends = dict(Invitation.objects.filter(pk__in=wanted).values_list("pk", "expires_at"))
    return [
        CaseView(case, case.beneficiary, ends.get(case.invitation_id) if case.invitation_id else None) for case in cases
    ]


def _visible_cases(actor: AppUser, now: datetime) -> QuerySet[MajorityTransitionCase]:
    reach = reach_for(actor, Action.MAJORITY_VIEW, now)
    return MajorityTransitionCase.objects.filter(
        reach.filter("beneficiary__school_id"),
        not_about(actor, "beneficiary"),
        beneficiary__merged_into__isnull=True,
    ).select_related("beneficiary__school")


def list_cases(
    actor: AppUser, *, status: MajorityStatus | None, cursor: str | None, limit: int, now: datetime
) -> CasePage:
    with acting_as(actor):
        rows = _visible_cases(actor, now)
        if status is not None:
            rows = rows.filter(status=status.value)
        page = cursor_page(rows, _NEWEST, cursor=cursor, limit=limit)
        return CasePage(_views(page.items), page.next_cursor)


def get_case(actor: AppUser, case_id: uuid.UUID, *, now: datetime) -> CaseView:
    with acting_as(actor):
        return _views([_find_case(actor, case_id, now)])[0]


def _find_case(actor: AppUser, case_id: uuid.UUID, now: datetime) -> MajorityTransitionCase:
    case = _visible_cases(actor, now).filter(pk=case_id).first()
    if case is None:
        raise NotFoundError(f"{CASE_LABEL} not found.")
    return case


def _lock_case(case_id: uuid.UUID, beneficiary: Beneficiary) -> MajorityTransitionCase:
    """Call with system rights, holding the beneficiary."""
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, CASE_LABEL)
    case = MajorityTransitionCase.objects.select_for_update().get(pk=case_id)
    case.beneficiary = beneficiary
    return case


def _require_going_on(beneficiary: Beneficiary) -> None:
    beneficiary.require_not_merged()
    beneficiary.require_active()
    refuse_if_erased(SUBJECT_KIND, beneficiary.pk)
    if beneficiary.stage == BeneficiaryStage.SECONDARY:
        raise ConflictError("This person is still a secondary student. Change their stage first.")


def _count_read(case: MajorityTransitionCase, actor: AppUser) -> None:
    guard_sensitive_read(actor_id=actor.pk, resource_type="beneficiary", record_ids=[case.beneficiary_id])


def _record(
    action: str, case: MajorityTransitionCase, actor: AppUser, decision: PolicyDecision, **metadata: object
) -> None:
    _count_read(case, actor)
    record_audit_event(
        action=action,
        resource_type="majority_case",
        resource_id=str(case.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"beneficiary_id": str(case.beneficiary_id), "status": str(case.status), **metadata},
    )


def _guardians(scope_ids: Sequence[uuid.UUID]) -> QuerySet[RoleGrant]:
    return RoleGrant.objects.filter(
        role=Role.GUARDIAN_PROXY.value,
        scope_type=ScopeType.GRADUATE.value,
        scope_id__in=scope_ids,
        revoked_at__isnull=True,
    )


def _open_guardian_invitations(scope_ids: Sequence[uuid.UUID]) -> QuerySet[Invitation]:
    return Invitation.objects.filter(
        intended_role=Role.GUARDIAN_PROXY.value,
        scope_type=ScopeType.GRADUATE.value,
        scope_id__in=scope_ids,
        consumed_at__isnull=True,
        revoked_at__isnull=True,
    )


def _family(*ids: uuid.UUID) -> list[uuid.UUID]:
    """Every record of the same people: those kept and the duplicates merged into them."""
    kept = {merged or pk for pk, merged in Beneficiary.objects.filter(pk__in=ids).values_list("pk", "merged_into")}
    return list(Beneficiary.objects.filter(Q(pk__in=kept) | Q(merged_into__in=kept)).values_list("pk", flat=True))


def _has_answered(record_ids: Sequence[uuid.UUID]) -> bool:
    """Whether they ever answered for themselves. Their case may be open again because another account is linked,
    and that does not make them a child again."""
    return AdultDataConsentRecord.objects.filter(beneficiary__in=record_ids).exists()


def why_no_guardian(role: Role, scope_id: uuid.UUID) -> str | None:
    """Nobody becomes the guardian of someone who has answered for themselves."""
    if role != Role.GUARDIAN_PROXY:
        return None
    # An answer or a merge that is about to commit holds the record, and must be seen here.
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "beneficiaries")
    hold_beneficiaries(scope_id)
    return "This person is an adult and answers for themselves." if _has_answered(_family(scope_id)) else None


def queue_majority_transitions(*, now: datetime) -> int:
    """Open a case for everyone who has left secondary school and is an adult, or whose age nobody recorded.
    Records someone is working on are left for the next run."""
    today = timezone.localdate(now)
    eighteen_years_ago = _years_before(today, AGE_OF_MAJORITY)
    of_age = Q(date_of_birth__lte=eighteen_years_ago) | Q(
        date_of_birth__isnull=True, birth_year__lt=today.year - AGE_OF_MAJORITY
    )
    unknown = Q(date_of_birth__isnull=True, birth_year__isnull=True)
    waiting = (
        Beneficiary.objects.filter(of_age | unknown, archived_at__isnull=True, merged_into__isnull=True)
        .exclude(stage=BeneficiaryStage.SECONDARY.value)
        .filter(majority_case__isnull=True)
    )
    queued = 0
    while True:
        with rls_transaction(SYSTEM_CONTEXT):
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "beneficiaries")
            ids = list(
                waiting.select_for_update(no_key=True, skip_locked=True, of=("self",))
                .order_by("pk")
                .values_list("pk", flat=True)[:QUEUE_BATCH]
            )
            if not ids:
                return queued
            made = MajorityTransitionCase.objects.bulk_create(
                [MajorityTransitionCase(beneficiary_id=pk, created_at=now, updated_at=now) for pk in ids]
            )
            record_audit_event(
                action="majority_case.queue",
                resource_type="majority_case",
                resource_id="",
                outcome="success",
                actor_role="system",
                metadata={"count": len(made)},
            )
            queued += len(made)


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return date(day.year - years, 2, 28)


def verify_majority_eligibility(
    actor: AppUser, case_id: uuid.UUID, evidence: AgeEvidence, *, expected: VersionGuard, now: datetime
) -> CaseView:
    """Confirm on evidence when the person was born. Nobody confirms it for themselves or for someone they are the
    guardian of."""
    if not evidence.document_ref.strip():
        raise ValidationError("Say which document shows the date of birth.")
    if evidence.date_of_birth is None and evidence.birth_year is None:
        raise ValidationError("Give the date or the year of birth that the document shows.")
    with acting_as(actor):
        found = _find_case(actor, case_id, now)
        beneficiary, decision = lock_beneficiary(actor, Action.MAJORITY_VERIFY, found.beneficiary_id, now)
        with rls_transaction(SYSTEM_CONTEXT):
            case = _lock_case(case_id, beneficiary)
            expected.check(case.version)
            case.require_status(MajorityStatus.PENDING_VERIFICATION)
            _require_going_on(beneficiary)
            if _guardians(lineage(beneficiary)).filter(user=actor).exists():
                raise PermissionDeniedError(
                    "Someone other than their guardian must confirm this.",
                    details={"policy_id": f"{decision.policy_id}:separation-of-duties"},
                )
            born = birth_details(evidence.date_of_birth, evidence.birth_year, now)
            since = adult_from(evidence.date_of_birth, evidence.birth_year)
            if since is None or since > timezone.localdate(now):
                raise ConflictError("By these details the person is still a minor.")
            changed = beneficiary.apply(
                {
                    **born,
                    "dob_verified_at": now,
                    "dob_verified_by": actor,
                    "attained_majority_at": timezone.make_aware(datetime.combine(since, time.min)),
                }
            )
            beneficiary.save_revision(changed, now)
            case.verified_by, case.verified_at = actor, now
            case.verification_note = evidence.note.strip()
            case.evidence_document_ref = evidence.document_ref.strip()
            case.status = MajorityStatus.VERIFIED_ELIGIBLE
            case.save_revision(
                ("verified_by", "verified_at", "verification_note", "evidence_document_ref", "status"), now
            )
        _record("majority_case.verify", case, actor, decision)
        return _views([case])[0]


def _may_invite_again(case: MajorityTransitionCase, now: datetime) -> bool:
    if case.status != MajorityStatus.PORTAL_INVITED or case.invitation_id is None:
        return False
    # One that ran out or was withdrawn can never be redeemed again, so it needs no lock.
    return Invitation.objects.filter(
        Q(revoked_at__isnull=False) | Q(expires_at__lte=now), pk=case.invitation_id, consumed_at__isnull=True
    ).exists()


def issue_majority_portal_invitation(
    actor: AppUser, case_id: uuid.UUID, *, email: str | None, reason: str, expected: VersionGuard, now: datetime
) -> CaseView:
    """Open the portal to the new adult, by someone other than the person who confirmed the age. Without ``email``
    the account already linked to them is asked, which needs no invitation."""
    with acting_as(actor):
        found = _find_case(actor, case_id, now)
        decision = authorize_on(actor, Action.MAJORITY_INVITE, found.beneficiary, now)
        refuse_opening_alone(found, actor, Action.MAJORITY_INVITE)
        expected.check(found.version)
        if email is None:
            return _ask_linked_account(actor, found, decision, reason=reason, expected=expected, now=now)
        with rls_transaction(SYSTEM_CONTEXT):
            scope = ScopeNode.objects.filter(pk=found.beneficiary_id, kind=ScopeType.GRADUATE.value).first()
            if scope is None:
                scope = register_record_scope(
                    ScopeType.GRADUATE, found.beneficiary.kh_code, created_by=actor, actor=actor, now=now
                )
            issued = create_invitation(
                actor,
                InvitationRequest(
                    email=email,
                    intended_role=Role.GRADUATE,
                    scope_type=ScopeType.GRADUATE,
                    scope_id=scope.pk,
                    reason=reason,
                ),
                now,
            )
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "beneficiaries")
            (beneficiary,) = hold_beneficiaries(found.beneficiary_id)
            case = _lock_case(case_id, beneficiary)
            expected.check(case.version)
            if not _may_invite_again(case, now):
                case.require_status(MajorityStatus.VERIFIED_ELIGIBLE)
            refuse_opening_alone(case, actor, Action.MAJORITY_INVITE)
            _require_going_on(beneficiary)
            if beneficiary.user_id is not None:
                raise ConflictError("An account is already linked to this person, so they need no invitation.")
            case.invitation = issued.invitation
            case.decision_note = reason.strip()
            case.status = MajorityStatus.PORTAL_INVITED
            case.save_revision(("invitation", "decision_note", "status"), now)
            _count_read(case, actor)
            announce_invitation(actor, issued)
        _record("majority_case.invite", case, actor, decision, invitation_id=str(issued.invitation.pk))
        return _views([case])[0]


def _ask_linked_account(
    actor: AppUser,
    found: MajorityTransitionCase,
    decision: PolicyDecision,
    *,
    reason: str,
    expected: VersionGuard,
    now: datetime,
) -> CaseView:
    with rls_transaction(SYSTEM_CONTEXT):
        assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "beneficiaries")
        (beneficiary,) = hold_beneficiaries(found.beneficiary_id)
        case = _lock_case(found.pk, beneficiary)
        expected.check(case.version)
        refuse_opening_alone(case, actor, Action.MAJORITY_INVITE)
        case.require_status(MajorityStatus.VERIFIED_ELIGIBLE)
        _require_going_on(beneficiary)
        if beneficiary.user_id is None:
            raise ValidationError("Give the email address of the new adult. No account is linked to them.")
        case.adult_user = beneficiary.user
        case.decision_note = reason.strip()
        case.status = MajorityStatus.ADULT_CONSENT_PENDING
        case.save_revision(("adult_user", "decision_note", "status"), now)
    _record("majority_case.ask", case, actor, decision, user_id=str(beneficiary.user_id))
    return _views([case])[0]


def await_consent_of_invitee(invitation: Invitation, user: AppUser, now: datetime) -> None:
    """The invited adult has an account now. Their record opens to it only once they give consent."""
    beneficiary_id = (
        MajorityTransitionCase.objects.filter(invitation=invitation).values_list("beneficiary_id", flat=True).first()
    )
    if beneficiary_id is None:
        return
    assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "beneficiaries")
    (beneficiary,) = hold_beneficiaries(beneficiary_id)
    case = MajorityTransitionCase.objects.select_for_update().filter(invitation=invitation).first()
    if case is None or case.status != MajorityStatus.PORTAL_INVITED:
        return
    case.beneficiary = beneficiary
    case.adult_user = user
    case.status = MajorityStatus.ADULT_CONSENT_PENDING
    case.save_revision(("adult_user", "status"), now)


@dataclass(frozen=True, slots=True)
class OwnConsent:
    """What the signed-in person still has to answer. ``case`` is None for someone who was never asked."""

    case: MajorityTransitionCase | None
    policy_version: str = CONSENT_POLICY_VERSION


def own_consent(user: AppUser, *, now: datetime) -> OwnConsent:
    with acting_as(user):
        portal_decision(user, Action.PORTAL_ADULT_CONSENT, now)
        return OwnConsent(_own_case(user))


def _own_case(user: AppUser) -> MajorityTransitionCase | None:
    asked = [MajorityStatus.ADULT_CONSENT_PENDING.value, MajorityStatus.COMPLETED.value]
    return MajorityTransitionCase.objects.filter(adult_user=user, status__in=asked).order_by("-created_at").first()


def _check_answers(answers: Mapping[ConsentPurpose, ConsentAction], policy_version: str) -> None:
    if policy_version != CONSENT_POLICY_VERSION:
        raise ConflictError("The wording of this consent changed. Read it again before you answer.")
    if set(answers) != set(ConsentPurpose):
        raise ValidationError("Answer every question.")
    if ConsentAction.WITHDRAWN in answers.values():
        raise ValidationError("Agree or decline each question.")
    if any(answers[purpose] != ConsentAction.GRANTED for purpose in REQUIRED_PURPOSES):
        raise ValidationError(
            "The portal shows your programme record, so it cannot open unless we may keep it. "
            "Contact the organization to have your record erased instead."
        )


def _lock_guardians(user: AppUser, scope_ids: Sequence[uuid.UUID]) -> tuple[AppUser, list[tuple[RoleGrant, AppUser]]]:
    """The person's own account as it stands now, and every guardian's access with its holder, all locked."""
    holders = _guardians(scope_ids).values_list("user_id", flat=True)
    accounts = lock_accounts(user.pk, *holders)
    current = require_current(user, accounts.get(user.pk))
    # Nobody can be made a guardian while the scope is held, so none can slip in after this reads them.
    for scope_id in sorted(scope_ids):
        hold_scope(scope_id)
    assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "guardian access")
    grants = list(_guardians(scope_ids).select_for_update(of=("self",)).order_by("pk"))
    if any(grant.user_id not in accounts for grant in grants):
        raise ConflictError("Someone's access just changed. Try again.")
    return current, [(grant, accounts[grant.user_id]) for grant in grants]


def record_adult_student_consent(
    user: AppUser,
    answers: Mapping[ConsentPurpose, ConsentAction],
    *,
    policy_version: str,
    note: str = "",
    now: datetime,
) -> OwnConsent:
    """Keep the person's answers, open their record to their own account and end their guardians' access."""
    _check_answers(answers, policy_version)
    with acting_as(user):
        decision = portal_decision(user, Action.PORTAL_ADULT_CONSENT, now)
        found = _own_case(user)
        if found is None:
            raise NotFoundError(_NOT_ASKED)
        found.require_status(MajorityStatus.ADULT_CONSENT_PENDING)
        with rls_transaction(SYSTEM_CONTEXT):
            everyone = [found.beneficiary_id, *_duplicates(found.beneficiary_id)]
            current, guardians = _lock_guardians(user, everyone)
            for invitation in _open_guardian_invitations(everyone).select_for_update():
                withdraw_invitation(invitation, now)
            for grant, holder in guardians:
                end_grant(grant, _BY_CONSENT, holder=holder, by=current, now=now)
            assert_lock_rank(LockRank.DOMAIN_AGGREGATE, "beneficiaries")
            (beneficiary,) = hold_beneficiaries(found.beneficiary_id)
            case = _lock_case(found.pk, beneficiary)
            case.require_status(MajorityStatus.ADULT_CONSENT_PENDING)
            if case.adult_user_id != user.pk:
                raise NotFoundError(_NOT_ASKED)
            _require_adult(beneficiary, now)
            # A duplicate merged since the guardians were read may have brought another one.
            if _has_guardian([beneficiary.pk, *_duplicates(beneficiary.pk)], now):
                raise ConflictError("Someone's access just changed. Try again.")
            sealed = seal_text(beneficiary.pk, note)
            for purpose, answer in sorted(answers.items()):
                AdultDataConsentRecord.objects.create(
                    beneficiary=beneficiary,
                    user=current,
                    purpose_code=purpose.value,
                    policy_version_code=policy_version,
                    consent_action=answer.value,
                    sealed_note=sealed,
                    created_at=now,
                )
            newly_linked = beneficiary.user_id is None
            _open_to_owner(beneficiary, current, now)
            case.status = MajorityStatus.COMPLETED
            case.completed_at = now
            case.guardian_grants_sunset = len(guardians)
            case.save_revision(("status", "completed_at", "guardian_grants_sunset"), now)
            for grant, _ in guardians:
                announce_ended(grant)
            if newly_linked:
                enqueue_outbox_event(
                    "beneficiary.account_linked", {"beneficiary_id": str(beneficiary.pk), "user_id": str(current.pk)}
                )
            enqueue_outbox_event("beneficiary.adult_consent_recorded", {"case_id": str(case.pk)})
        _record("majority_case.consent", case, current, decision, guardians_ended=len(guardians))
        return OwnConsent(case)


def _duplicates(beneficiary_id: uuid.UUID) -> list[uuid.UUID]:
    return list(Beneficiary.objects.filter(merged_into=beneficiary_id).values_list("pk", flat=True))


def _require_adult(beneficiary: Beneficiary, now: datetime) -> None:
    _require_going_on(beneficiary)
    if beneficiary.dob_verified_at is None or not is_adult(
        beneficiary.date_of_birth, beneficiary.birth_year, timezone.localdate(now)
    ):
        raise ConflictError("Your age must be confirmed again first. Contact the organization.")


def _open_to_owner(beneficiary: Beneficiary, user: AppUser, now: datetime) -> None:
    if beneficiary.user_id not in (None, user.pk):
        raise ConflictError("Another account is linked to this record. Contact the organization.")
    had_consent = beneficiary.guardian_consent_status == GuardianConsentStatus.VERIFIED
    ended = GuardianConsentStatus.EXPIRED if had_consent else GuardianConsentStatus.NOT_APPLICABLE
    changed = beneficiary.apply(
        {"user": user, "adult_consent_recorded_at": now, "guardian_consent_status": ended.value}
    )
    beneficiary.save_revision(changed, now)


def _has_guardian(scope_ids: Sequence[uuid.UUID], now: datetime) -> bool:
    """Whether someone is their guardian, or can still become one by an invitation."""
    not_over = Q(valid_until__isnull=True) | Q(valid_until__gt=now)
    return (
        _guardians(scope_ids).filter(not_over).exists()
        or _open_guardian_invitations(scope_ids).filter(expires_at__gt=now).exists()
    )


def _status_of(beneficiary: Beneficiary) -> MajorityStatus | None:
    status = MajorityTransitionCase.objects.filter(beneficiary=beneficiary).values_list("status", flat=True).first()
    return MajorityStatus(status) if status else None


def refuse_losing_progress(source: Beneficiary, target: Beneficiary) -> None:
    """A merge keeps the target's case, so the duplicate may not be further along."""
    duplicate, kept = _status_of(source), _status_of(target)
    if duplicate in (MajorityStatus.PORTAL_INVITED, MajorityStatus.ADULT_CONSENT_PENDING):
        raise ConflictError("The person was invited as an adult on the duplicate. Wait until they answer.")
    if duplicate not in (None, MajorityStatus.PENDING_VERIFICATION) and (
        kept is None or PROGRESS[kept] < PROGRESS[duplicate]
    ):
        raise ConflictError("The age was confirmed on the duplicate. Keep that record instead.")


def refuse_bringing_a_guardian(source: Beneficiary, target: Beneficiary) -> None:
    """Someone who answered for themselves ended every guardian's access, whichever of the records is kept."""
    everyone = _family(source.pk, target.pk)
    if _has_answered(everyone) and _has_guardian(everyone, timezone.now()):
        raise ConflictError(
            "This person answers for themselves, but one of the records still has a guardian or an invitation for "
            "one. End that first."
        )


def move_case(source: Beneficiary, target: Beneficiary) -> list[uuid.UUID]:
    """An open case follows to a record without one. Any other stays with the duplicate as its history."""
    if _status_of(target) is not None:
        return []
    cases = MajorityTransitionCase.objects.filter(beneficiary=source, status=MajorityStatus.PENDING_VERIFICATION.value)
    ids = list(cases.values_list("pk", flat=True))
    cases.update(beneficiary=target)
    return ids


register_merge_check("majority_case", refuse_losing_progress)
register_merge_check("guardians", refuse_bringing_a_guardian)
register_merge_step("majority_case", move_case)
