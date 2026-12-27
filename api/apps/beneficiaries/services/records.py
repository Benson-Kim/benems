"""Creating, reading and changing beneficiary records."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date, datetime
from typing import TypedDict

from django.db import IntegrityError, connection, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.beneficiaries.domain.values import BeneficiaryStage, BeneficiaryStatus
from apps.beneficiaries.models import Beneficiary, BeneficiaryStatusHistory
from apps.beneficiaries.services.access import (
    lineage,
    lock_beneficiary,
    not_about,
    own_beneficiary,
    read_subject,
)
from apps.beneficiaries.services.birth_details import BIRTH_DETAILS, birth_details, change_birth_details, follow_account
from apps.beneficiaries.services.people import attach_accounts, usable_account
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND, reveal, seal_text
from apps.identity.domain.policy import Action, AuthorizationContext, PolicyDecision
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import acting_role, authorize, load_whole_actor
from apps.identity.services.compartments import in_own_compartment
from apps.identity.services.grants import announce_ended, end_grant
from apps.identity.services.locking import lock_accounts
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.records import VersionGuard, breaks
from apps.platform.services.audit import record_audit_event
from apps.platform.services.live_signals import Signal, announce
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.retention.services.subject_keys import refuse_if_erased
from apps.schools.domain.codes import clean_name, normalize_code
from apps.schools.services.access import acting_as, reach_for, school_scope
from apps.schools.services.schools import hold_active_school

MAX_SEARCH = 100
GRADUATE_ROLES = frozenset({Role.GRADUATE, Role.GRADUATE_FACILITATOR})
_CODE_ATTEMPTS = 5
_NOT_LINKABLE = (
    "Choose an active graduate account that is not linked to a record yet. An account that also holds a staff "
    "role needs organization-wide authority to link."
)
_LIST_ORDER = Keyset("beneficiaries", ("-created_at", "-id"))
_HISTORY_ORDER = Keyset("beneficiary-status-history", ("-created_at", "-id"))


@dataclass(frozen=True, slots=True)
class BeneficiaryDetails:
    school_id: uuid.UUID
    full_name: str
    stage: BeneficiaryStage
    status: BeneficiaryStatus = BeneficiaryStatus.ACTIVE
    # Left empty for a new enrolment, which gets the next code; an imported record keeps its own.
    kh_code: str = ""
    level: str = ""
    county: str = ""
    case_owner: str = ""
    last_contact_on: date | None = None
    date_of_birth: date | None = None
    birth_year: int | None = None


@dataclass(frozen=True, slots=True)
class BeneficiaryFilters:
    search: str = ""
    school_id: uuid.UUID | None = None
    status: BeneficiaryStatus | None = None
    stage: BeneficiaryStage | None = None
    archived: bool = False

    def apply(self, rows: QuerySet[Beneficiary]) -> QuerySet[Beneficiary]:
        rows = rows.filter(archived_at__isnull=not self.archived)
        if self.school_id is not None:
            rows = rows.filter(school_id=self.school_id)
        if self.status is not None:
            rows = rows.filter(status=self.status.value)
        if self.stage is not None:
            rows = rows.filter(stage=self.stage.value)
        return rows.filter(_matching(self.search))


class BeneficiaryChanges(TypedDict, total=False):
    """Only the fields present change. The code never changes, and the status has its own operation."""

    school_id: uuid.UUID
    full_name: str
    stage: str
    level: str
    county: str
    case_owner: str
    last_contact_on: date | None
    date_of_birth: date | None
    birth_year: int | None


def _matching(search: str) -> Q:
    term = search.strip()
    if len(term) > MAX_SEARCH:
        raise ValidationError(f"Search for {MAX_SEARCH} characters or fewer.")
    return Q(full_name__icontains=term) | Q(kh_code__icontains=term) if term else Q()


def record_change(
    action: str, beneficiary: Beneficiary, actor: AppUser, decision: PolicyDecision, **metadata: object
) -> None:
    """Audit a change. Its response returns the record, so the sensitive-read guard is asked first."""
    guard_sensitive_read(actor_id=actor.pk, resource_type="beneficiary", record_ids=[beneficiary.pk])
    record_audit_event(
        action=action,
        resource_type="beneficiary",
        resource_id=str(beneficiary.pk),
        outcome="success",
        actor_id=actor.pk,
        actor_role=acting_role(decision),
        policy_id=decision.policy_id,
        metadata={"version": beneficiary.version, **metadata},
    )


def _next_number() -> int:
    if connection.vendor != "postgresql":
        return Beneficiary.objects.count() + 1
    with connection.cursor() as cursor:
        cursor.execute("SELECT nextval('beneficiaries_kh_code_seq')")
        return int(cursor.fetchone()[0])


def _number_after_imports(prefix: str) -> int:
    """One past the highest number in use, which imported codes can put ahead of the sequence."""
    with rls_transaction(SYSTEM_CONTEXT):
        codes = Beneficiary.objects.filter(kh_code__regex=rf"^{prefix}[0-9]{{6}}$")
        highest = codes.order_by("-kh_code").values_list("kh_code", flat=True).first()
    return int(highest.removeprefix(prefix)) + 1 if highest else 1


def _insert(details: BeneficiaryDetails, code: str, name: str, now: datetime) -> Beneficiary:
    with transaction.atomic():
        return Beneficiary.objects.create(
            kh_code=code,
            school_id=details.school_id,
            full_name=name,
            stage=details.stage.value,
            status=details.status.value,
            level=details.level.strip(),
            county=details.county.strip(),
            case_owner=details.case_owner.strip(),
            last_contact_on=details.last_contact_on,
            **birth_details(details.date_of_birth, details.birth_year, now),
            created_at=now,
            updated_at=now,
        )


def _insert_with_code(details: BeneficiaryDetails, name: str, now: datetime) -> Beneficiary:
    if details.kh_code:
        try:
            return _insert(details, normalize_code(details.kh_code), name, now)
        except IntegrityError as error:
            if not breaks(error, "beneficiaries_unique_kh_code"):
                raise
            raise ConflictError("This beneficiary code is already in use.") from None
    prefix = f"BEN-{timezone.localtime(now).year}-"
    number = _next_number()
    for _ in range(_CODE_ATTEMPTS):
        try:
            return _insert(details, f"{prefix}{number:06d}", name, now)
        except IntegrityError as error:
            if not breaks(error, "beneficiaries_unique_kh_code"):
                raise
            number = _number_after_imports(prefix)
    raise ConflictError("A beneficiary code could not be assigned. Try again.")


def enrol(actor: AppUser, details: BeneficiaryDetails, now: datetime) -> Beneficiary:
    """Add the record and its first status. The caller authorizes and audits, so an import can record one event
    for many rows."""
    school = hold_active_school(details.school_id)
    beneficiary = _insert_with_code(details, clean_name(details.full_name), now)
    beneficiary.school = school
    beneficiary.record_status("", actor=actor, effective_on=timezone.localdate(now), note="", now=now)
    return beneficiary


@in_own_compartment
def create_beneficiary(actor: AppUser, details: BeneficiaryDetails, *, now: datetime | None = None) -> Beneficiary:
    now = now or timezone.now()
    decision = authorize(
        actor,
        Action.BENEFICIARY_EDIT,
        AuthorizationContext(now=now, required_scope=school_scope(details.school_id)),
    )
    with acting_as(actor):
        beneficiary = enrol(actor, details, now)
        record_change("beneficiary.create", beneficiary, actor, decision, school_id=str(beneficiary.school_id))
    return beneficiary


def get_beneficiary(actor: AppUser, beneficiary_id: uuid.UUID, *, now: datetime | None = None) -> Beneficiary:
    with acting_as(actor):
        return read_subject(actor, Action.BENEFICIARY_VIEW, beneficiary_id, now or timezone.now())


def get_own_beneficiary(actor: AppUser, *, now: datetime | None = None) -> Beneficiary:
    """The graduate's own record, for the portal."""
    with acting_as(actor):
        return own_beneficiary(actor, Action.PORTAL_MESSAGE_MANAGE, now or timezone.now())


def _transfer(actor: AppUser, beneficiary: Beneficiary, school_id: uuid.UUID, now: datetime) -> None:
    """Move to another school, which changes who can see the record, so authority over both is required."""
    authorize(
        actor,
        Action.BENEFICIARY_EDIT,
        AuthorizationContext(now=now, required_scope=school_scope(school_id)),
    )
    beneficiary.school = hold_active_school(school_id)
    # Merged duplicates hold part of this record's history, so they stay visible to the same people. Nobody
    # may change them directly, so they follow the record as the system.
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(merged_into=beneficiary).update(school_id=school_id)


def revise(actor: AppUser, beneficiary: Beneficiary, changes: BeneficiaryChanges, now: datetime) -> tuple[str, ...]:
    """Apply the changes to a record the caller has locked, and name the fields that changed. The caller
    authorizes and audits, so an import can record one event for many rows."""
    values: dict[str, object] = {key: _cleaned(key, value) for key, value in _items(changes)}
    beneficiary.require_active()
    previous_school = beneficiary.school_id
    school_id = changes.get("school_id", previous_school)
    values.pop("school_id", None)
    born = {name: values.pop(name) for name in BIRTH_DETAILS if name in values}
    changed = beneficiary.apply(values)
    if born:
        changed = (*changed, *change_birth_details(beneficiary, born, now))
    if school_id != previous_school:
        _transfer(actor, beneficiary, school_id, now)
        changed = (*changed, "school")
        enqueue_outbox_event(
            "beneficiary.transferred", {"beneficiary_id": str(beneficiary.pk), **_moved(previous_school, school_id)}
        )
    if changed:
        with rls_transaction(SYSTEM_CONTEXT) if set(changed) & set(BIRTH_DETAILS) else nullcontext():
            beneficiary.save_revision(changed, now)
    return changed


def _moved(previous_school: uuid.UUID, school_id: uuid.UUID) -> dict[str, str]:
    return {"from_school_id": str(previous_school), "to_school_id": str(school_id)}


def update_beneficiary(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    expected: VersionGuard,
    changes: BeneficiaryChanges,
    *,
    now: datetime | None = None,
) -> Beneficiary:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
        expected.check(beneficiary.version)
        previous_school = beneficiary.school_id
        changed = revise(actor, beneficiary, changes, now)
        if not changed:
            guard_sensitive_read(actor_id=actor.pk, resource_type="beneficiary", record_ids=[beneficiary.pk])
        elif "school" in changed:
            moved = _moved(previous_school, beneficiary.school_id)
            record_change("beneficiary.transfer", beneficiary, actor, decision, fields=list(changed), **moved)
        else:
            record_change("beneficiary.update", beneficiary, actor, decision, fields=list(changed))
    return beneficiary


def _items(changes: Mapping[str, object]) -> list[tuple[str, object]]:
    unknown = set(changes) - set(BeneficiaryChanges.__annotations__)
    if unknown:
        raise ValidationError("These fields cannot be changed here.", details={"fields": sorted(unknown)})
    return list(changes.items())


def _cleaned(field: str, value: object) -> object:
    if field == "full_name":
        return clean_name(str(value))
    return value.strip() if isinstance(value, str) else value


def archive_beneficiary(
    actor: AppUser, beneficiary_id: uuid.UUID, expected: VersionGuard, reason: str, *, now: datetime | None = None
) -> Beneficiary:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
        expected.check(beneficiary.version)
        beneficiary.archive(actor, reason, now)
        record_change("beneficiary.archive", beneficiary, actor, decision)
    return beneficiary


def restore_beneficiary(
    actor: AppUser, beneficiary_id: uuid.UUID, expected: VersionGuard, *, now: datetime | None = None
) -> Beneficiary:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
        expected.check(beneficiary.version)
        refuse_if_erased(SUBJECT_KIND, beneficiary.pk)
        hold_active_school(beneficiary.school_id)
        beneficiary.restore(now)
        record_change("beneficiary.restore", beneficiary, actor, decision)
    return beneficiary


def change_status(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    expected: VersionGuard,
    status: BeneficiaryStatus,
    *,
    effective_on: date | None = None,
    note: str = "",
    now: datetime | None = None,
) -> Beneficiary:
    now = now or timezone.now()
    today = timezone.localdate(now)
    if effective_on is not None and effective_on > today:
        raise ValidationError("A status change cannot take effect in the future.")
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_EDIT, beneficiary_id, now)
        expected.check(beneficiary.version)
        entry = beneficiary.change_status(
            status, actor=actor, effective_on=effective_on or today, note=seal_text(beneficiary.pk, note), now=now
        )
        record_change("beneficiary.status", beneficiary, actor, decision, history_id=str(entry.pk))
    return beneficiary


def require_linkable(actor: AppUser, account: AppUser | None, now: datetime) -> AppUser:
    """Only a graduate's account, so that linking cannot hand a graduate's portal to someone else on staff.

    One who also works here loses staff authority over the record, so linking them needs wider authority.
    """
    live = {grant.role for grant in load_whole_actor(account).grants if grant.is_live(now)} if account else set()
    if account is None or not live & GRADUATE_ROLES:
        raise ValidationError(_NOT_LINKABLE)
    if live - GRADUATE_ROLES and not reach_for(actor, Action.BENEFICIARY_LINK_ACCOUNT, now).everywhere:
        raise ValidationError(_NOT_LINKABLE)
    return account


def link_account(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    expected: VersionGuard,
    user_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> Beneficiary:
    """Let an account act as this beneficiary in the graduate portal. Nobody links their own account."""
    now = now or timezone.now()
    if user_id == actor.pk:
        raise ValidationError("Someone else must link your own account to a beneficiary.")
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_LINK_ACCOUNT, beneficiary_id, now)
        expected.check(beneficiary.version)
        user = require_linkable(actor, usable_account(user_id), now)
        try:
            with transaction.atomic():
                beneficiary.link_account(user, now)
        except IntegrityError:
            # Another record holds this account. The other refusals say the same, so none of them reveals it.
            raise ValidationError(_NOT_LINKABLE) from None
        follow_account(beneficiary, actor, now)
        enqueue_outbox_event("beneficiary.account_linked", _account_event(beneficiary, user.pk))
        record_change("beneficiary.link_account", beneficiary, actor, decision, user_id=str(user.pk))
    return beneficiary


def unlink_account(
    actor: AppUser, beneficiary_id: uuid.UUID, expected: VersionGuard, *, now: datetime | None = None
) -> Beneficiary:
    """Take the record away from the account, together with the access that was given for it."""
    now = now or timezone.now()
    with acting_as(actor):
        found = read_subject(actor, Action.BENEFICIARY_LINK_ACCOUNT, beneficiary_id, now)
        # Accounts and access are locked before records.
        ended = _end_own_access(found, actor, now)
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_LINK_ACCOUNT, beneficiary_id, now)
        expected.check(beneficiary.version)
        previous = beneficiary.user_id
        if previous != found.user_id:
            raise ConflictError("Another account was linked just now. Load the record again.")
        beneficiary.unlink_account(now)
        follow_account(beneficiary, actor, now)
        for grant in ended:
            announce_ended(grant)
        # What they may use can rest on the record itself, also where none of their access ended.
        announce(Signal.ACCESS_CHANGED, {"user_id": str(previous)})
        enqueue_outbox_event("beneficiary.account_unlinked", _account_event(beneficiary, previous))
        record_change(
            "beneficiary.unlink_account",
            beneficiary,
            actor,
            decision,
            user_id=str(previous),
            access_ended=len(ended),
        )
    return beneficiary


def _end_own_access(beneficiary: Beneficiary, actor: AppUser, now: datetime) -> list[RoleGrant]:
    """End what the linked account was given as this graduate. Its access to anything else stays."""
    if beneficiary.user_id is None:
        return []
    with rls_transaction(SYSTEM_CONTEXT):
        holder = lock_accounts(beneficiary.user_id)[beneficiary.user_id]
        assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "graduate access")
        grants = RoleGrant.objects.select_for_update(of=("self",)).filter(
            user=holder,
            role__in=[role.value for role in GRADUATE_ROLES],
            scope_type=ScopeType.GRADUATE.value,
            scope_id__in=lineage(beneficiary),
            revoked_at__isnull=True,
        )
        ended = list(grants.order_by("pk"))
        for grant in ended:
            end_grant(grant, "Their account was unlinked from the record.", holder=holder, by=actor, now=now)
    return ended


def _account_event(beneficiary: Beneficiary, user_id: uuid.UUID | None) -> dict[str, str]:
    return {"beneficiary_id": str(beneficiary.pk), "user_id": str(user_id)}


def list_status_history(
    actor: AppUser,
    beneficiary_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[BeneficiaryStatusHistory]:
    """Newest first, including the history of records merged into this one."""
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary = read_subject(actor, Action.BENEFICIARY_VIEW, beneficiary_id, now)
        rows = BeneficiaryStatusHistory.objects.filter(beneficiary_id__in=lineage(beneficiary))
        page = cursor_page(rows, _HISTORY_ORDER, cursor=cursor, limit=limit)
        attach_accounts(page.items, "changed_by")
        reveal(page.items, "note")
        return page


def list_beneficiaries(
    actor: AppUser,
    filters: BeneficiaryFilters,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[Beneficiary]:
    """The records in the actor's schools, newest first, without the actor's own."""
    with acting_as(actor):
        reach = reach_for(actor, Action.BENEFICIARY_VIEW, now or timezone.now())
        rows = Beneficiary.objects.filter(reach.filter("school_id"), not_about(actor)).select_related("school")
        return cursor_page(filters.apply(rows), _LIST_ORDER, cursor=cursor, limit=limit)
