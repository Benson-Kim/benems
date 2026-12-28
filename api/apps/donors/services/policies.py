"""Sponsorship policies: one custodian proposes, another approves, and either can end one at once."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction

from apps.beneficiaries.domain.sponsorship import ShareField
from apps.donors.models import NamedSponsorshipPolicy
from apps.donors.services.access import authorize_staff, record
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services import custody
from apps.identity.services.authorization import require_current
from apps.identity.services.locking import lock_accounts
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.services.lock_order import LockRank, assert_lock_rank
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.services.access import acting_as

POLICY = "sponsorship_policy"
NEWEST_FIRST = Keyset("donors.policies", ("-created_at", "-id"))
NOT_FOUND = "Sponsorship policy not found."


@dataclass(frozen=True, slots=True)
class PolicyDetails:
    code: str
    label: str
    dpia_reference_code: str
    legal_basis_summary: str
    allowed_fields: Collection[ShareField]


def propose_policy(actor: AppUser, details: PolicyDetails, *, now: datetime) -> NamedSponsorshipPolicy:
    if not details.allowed_fields:
        raise ValidationError("Name at least one thing a sponsor may learn.")
    with acting_as(actor):
        with rls_transaction(SYSTEM_CONTEXT):
            custodian = require_current(actor, lock_accounts(actor.pk).get(actor.pk))
            decision = authorize_staff(custodian, Action.SPONSORSHIP_POLICY_PROPOSE, now)
            custody.require_settled(custodian, Action.SPONSORSHIP_POLICY_PROPOSE, now=now)
            try:
                with transaction.atomic():
                    policy = NamedSponsorshipPolicy.objects.create(
                        code=details.code,
                        label=details.label,
                        dpia_reference_code=details.dpia_reference_code,
                        legal_basis_summary=details.legal_basis_summary,
                        allowed_share_fields_json=sorted(field.value for field in set(details.allowed_fields)),
                        proposed_by=custodian,
                        created_at=now,
                    )
            except IntegrityError:
                raise ConflictError("Another sponsorship policy already has this code.") from None
        record("sponsorship_policy.propose", POLICY, policy.pk, actor, decision)
        return policy


def lock_policy(policy_id: uuid.UUID) -> NamedSponsorshipPolicy:
    assert_lock_rank(LockRank.GOVERNANCE_CONTAINER, "sponsorship policies", step=1)
    policy = NamedSponsorshipPolicy.objects.select_for_update().filter(pk=policy_id).first()
    if policy is None:
        raise NotFoundError(NOT_FOUND)
    return policy


def approve_policy(actor: AppUser, policy_id: uuid.UUID, *, now: datetime) -> NamedSponsorshipPolicy:
    with acting_as(actor):
        authorize_staff(actor, Action.SPONSORSHIP_POLICY_APPROVE, now)
        with rls_transaction(SYSTEM_CONTEXT):
            proposer_id = (
                NamedSponsorshipPolicy.objects.filter(pk=policy_id).values_list("proposed_by", flat=True).first()
            )
            if proposer_id is None:
                raise NotFoundError(NOT_FOUND)
            accounts = lock_accounts(actor.pk, proposer_id)
            custodian = require_current(actor, accounts.get(actor.pk))
            decision = authorize_staff(
                custodian, Action.SPONSORSHIP_POLICY_APPROVE, now, not_by=frozenset({str(proposer_id)})
            )
            proposer = accounts[proposer_id]
            custody.require_still_trusted(proposer)
            custody.require_independent(
                custodian,
                Action.SPONSORSHIP_POLICY_APPROVE,
                proposer,
                Action.SPONSORSHIP_POLICY_PROPOSE,
                now=now,
            )
            policy = lock_policy(policy_id)
            policy.approve(custodian, now)
        record("sponsorship_policy.approve", POLICY, policy.pk, actor, decision)
        return policy


def end_policy(actor: AppUser, policy_id: uuid.UUID, *, now: datetime) -> NamedSponsorshipPolicy:
    """Takes one custodian, since it only ever takes access away. Every card under it stops showing."""
    with acting_as(actor):
        decision = authorize_staff(actor, Action.SPONSORSHIP_POLICY_PROPOSE, now)
        with rls_transaction(SYSTEM_CONTEXT):
            policy = lock_policy(policy_id)
            policy.end(actor, now)
        record("sponsorship_policy.end", POLICY, policy.pk, actor, decision)
        return policy


def list_policies(
    actor: AppUser, *, cursor: str | None, limit: int, now: datetime
) -> CursorPage[NamedSponsorshipPolicy]:
    with acting_as(actor):
        authorize_staff(actor, Action.SPONSORSHIP_POLICY_VIEW, now)
        return cursor_page(NamedSponsorshipPolicy.objects.all(), NEWEST_FIRST, cursor=cursor, limit=limit)


def find_policy(actor: AppUser, policy_id: uuid.UUID, *, now: datetime) -> NamedSponsorshipPolicy:
    with acting_as(actor):
        authorize_staff(actor, Action.SPONSORSHIP_POLICY_VIEW, now)
        policy = NamedSponsorshipPolicy.objects.filter(pk=policy_id).first()
        if policy is None:
            raise NotFoundError(NOT_FOUND)
        return policy
