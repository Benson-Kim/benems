"""Finding a beneficiary the signed-in person may act on.

A record outside a person's schools is reported exactly like one that does not exist. Staff authority never
applies to a person's own beneficiary record: someone who is both staff and a graduate uses the portal for
their own data and cannot read what colleagues wrote about them.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from django.db.models import Q

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.identity.domain.policy import RULES, Action, AuthorizationContext, PolicyDecision
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize, load_actor
from apps.platform.domain.errors import NotFoundError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.erasure import require_not_erased
from apps.schools.services.access import reach_for, school_scope

NOT_FOUND = "Beneficiary not found."
NO_PROFILE = "Your account is not linked to a graduate profile."


def find_beneficiary(user: AppUser, beneficiary_id: uuid.UUID, now: datetime) -> Beneficiary:
    """The record, if ``user`` may see it. Call inside acting_as(user)."""
    reach = reach_for(user, Action.BENEFICIARY_VIEW, now)
    found = (
        Beneficiary.objects.filter(reach.filter("school_id"), pk=beneficiary_id)
        .select_related("school", "merged_into")
        .first()
    )
    if found is None:
        raise NotFoundError(NOT_FOUND)
    return found


def not_about(user: AppUser, beneficiary: str = "") -> Q:
    """Leaves out rows about the user's own record or a duplicate merged into it."""
    prefix = f"{beneficiary}__" if beneficiary else ""
    return ~Q(**{f"{prefix}user": user}) & ~Q(**{f"{prefix}merged_into__user": user})


def authorize_on(user: AppUser, action: Action, beneficiary: Beneficiary, now: datetime) -> PolicyDecision:
    """Require staff authority for ``action`` at the beneficiary's school, and not over oneself."""
    owners = {beneficiary.user_id, beneficiary.merged_into.user_id if beneficiary.merged_into else None}
    own = frozenset(str(owner) for owner in owners if owner is not None)
    return authorize(
        user,
        action,
        AuthorizationContext(now=now, required_scope=school_scope(beneficiary.school_id), conflicted_member_ids=own),
    )


def read_subject(user: AppUser, action: Action, beneficiary_id: uuid.UUID, now: datetime) -> Beneficiary:
    """The record, once ``user`` is shown to have the read ``action`` over what staff keep about it."""
    beneficiary = find_beneficiary(user, beneficiary_id, now)
    authorize_on(user, action, beneficiary, now)
    return beneficiary


def lineage(beneficiary: Beneficiary) -> list[uuid.UUID]:
    """The record and the duplicates merged into it, whose append-only history stays on them."""
    return [beneficiary.pk, *Beneficiary.objects.filter(merged_into=beneficiary).values_list("pk", flat=True)]


def own_record_ids(user_id: uuid.UUID) -> frozenset[uuid.UUID]:
    """The records that are this account's own: the one it is linked to, and the duplicates merged into that one.

    Access given as a graduate names a record and does not make it theirs. Whatever opens a record to the person it
    is about asks this as well; row policies ask ``app_own_beneficiary_ids()``."""
    with rls_transaction(SYSTEM_CONTEXT):
        own = Beneficiary.objects.filter(Q(user=user_id) | Q(merged_into__user=user_id))
        return frozenset(own.values_list("pk", flat=True))


def portal_decision(user: AppUser, action: Action, now: datetime) -> PolicyDecision:
    """Owning a record is not enough: the owner's own access must still be live. Checked before ownership.

    A graduate's grant may name any scope, because what it opens is their own record wherever its school is.
    """
    roles = RULES[action].roles
    live = [grant for grant in load_actor(user).grants if grant.role in roles and grant.is_live(now)]
    if not live:
        return authorize(user, action, AuthorizationContext(now=now))
    return PolicyDecision(allowed=True, policy_id=RULES[action].policy_id, refusal=None, grant=live[0])


def hold_beneficiaries(*beneficiary_ids: uuid.UUID) -> list[Beneficiary]:
    """Hold the rows until the transaction ends, always in key order so two callers cannot deadlock.

    Locking a row needs permission to update it, which someone allowed only to add a child record does not
    have, so the lock is taken as the system. Callers authorize before and after.

    The duplicates merged into each record are held with it. The rows are read again once locked, because a
    locking query that also joins drops a row whose school changed while it waited.
    """
    with rls_transaction(SYSTEM_CONTEXT):
        lineages = Beneficiary.objects.filter(Q(pk__in=beneficiary_ids) | Q(merged_into__in=beneficiary_ids))
        list(lineages.select_for_update(no_key=True).order_by("pk").values_list("pk", flat=True))
        rows = Beneficiary.objects.select_related("school", "merged_into").filter(pk__in=beneficiary_ids)
        return list(rows.order_by("pk"))


def lock_beneficiary(
    user: AppUser, action: Action, beneficiary_id: uuid.UUID, now: datetime
) -> tuple[Beneficiary, PolicyDecision]:
    """The record, locked, once ``user`` is shown to have ``action`` over it. Call inside acting_as(user)."""
    authorize_on(user, action, find_beneficiary(user, beneficiary_id, now), now)
    (locked,) = hold_beneficiaries(beneficiary_id)
    # The school or linked account may have changed while waiting for the lock.
    return locked, authorize_on(user, action, locked, now)


def lock_pair(
    user: AppUser, action: Action, first_id: uuid.UUID, second_id: uuid.UUID, now: datetime, *, to_join: bool = False
) -> tuple[Beneficiary, Beneficiary, PolicyDecision]:
    """Both records, locked. ``to_join`` refuses them once the erasure of either has begun: it would miss what
    moved. That takes locks an erasure takes first, so it comes before locking the records."""
    found = [find_beneficiary(user, beneficiary_id, now) for beneficiary_id in (first_id, second_id)]
    for beneficiary in found:
        authorize_on(user, action, beneficiary, now)
    if to_join:
        with rls_transaction(SYSTEM_CONTEXT):
            everyone = [one for beneficiary in found for one in lineage(beneficiary)]
        require_not_erased(SUBJECT_KIND, everyone)
    locked = {item.pk: item for item in hold_beneficiaries(first_id, second_id)}
    decision = authorize_on(user, action, locked[first_id], now)
    authorize_on(user, action, locked[second_id], now)
    return locked[first_id], locked[second_id], decision


def own_beneficiary(user: AppUser, action: Action, now: datetime) -> Beneficiary:
    """The signed-in graduate's own record. Call inside acting_as(user)."""
    portal_decision(user, action, now)
    found = Beneficiary.objects.filter(user=user, archived_at__isnull=True).select_related("school").first()
    if found is None:
        raise NotFoundError(NO_PROFILE)
    return found


def lock_own_beneficiary(user: AppUser, action: Action, now: datetime) -> tuple[Beneficiary, PolicyDecision]:
    decision = portal_decision(user, action, now)
    (locked,) = hold_beneficiaries(own_beneficiary(user, action, now).pk)
    # The account may have been unlinked, or the record archived, while waiting for the lock.
    if locked.user_id != user.pk or locked.archived_at is not None:
        raise NotFoundError(NO_PROFILE)
    return locked, decision
