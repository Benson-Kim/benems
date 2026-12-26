"""How someone under eighteen may take part in chat. Two settled custodians decide it together."""

from __future__ import annotations

import uuid
from datetime import datetime

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.identity.services.custody import require_independent, require_still_trusted
from apps.messaging.domain.chat_rules import MinorPolicy
from apps.messaging.models import SafeguardingChannelPolicy
from apps.messaging.services.chat.access import reading, writing
from apps.platform.domain.errors import ConflictError, NotFoundError
from apps.platform.services.lock_order import LockRank, assert_lock_rank

Status = SafeguardingChannelPolicy.Status
RESOURCE = "chat_channel_policy"


def list_policies(actor: AppUser, *, now: datetime) -> list[SafeguardingChannelPolicy]:
    with reading(actor, now) as caller:
        caller.safeguard()
        return list(SafeguardingChannelPolicy.objects.order_by("-created_at")[:50])


def propose_policy(actor: AppUser, choice: MinorPolicy, assessment: str, *, now: datetime) -> SafeguardingChannelPolicy:
    with writing(actor, now) as caller:
        decision = caller.safeguard()
        with caller.elevated():
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "chat policy")
            standing = list(
                SafeguardingChannelPolicy.objects.select_for_update().filter(
                    status__in=[Status.PROPOSED, Status.ACTIVE]
                )
            )
            if any(item.status == Status.PROPOSED for item in standing):
                raise ConflictError("Another change is waiting for a decision.")
            if any(item.minor_channel_policy == choice for item in standing):
                raise ConflictError("This is how it works already.")
            policy = SafeguardingChannelPolicy.objects.create(
                minor_channel_policy=choice.value,
                dpia_reference=assessment,
                proposed_by=caller.user,
                created_at=now,
            )
        caller.record("chat_policy.propose", RESOURCE, policy.pk, decision, is_safeguarding=True, choice=choice.value)
    return policy


def decide_policy(actor: AppUser, policy_id: uuid.UUID, *, approve: bool, now: datetime) -> SafeguardingChannelPolicy:
    with writing(actor, now) as caller:
        decision = caller.safeguard()
        with caller.elevated():
            assert_lock_rank(LockRank.GRANTS_DEVICES_RULES, "chat policy")
            standing = {
                item.pk: item
                for item in SafeguardingChannelPolicy.objects.select_for_update()
                .filter(status__in=[Status.PROPOSED, Status.ACTIVE])
                .select_related("proposed_by")
                .order_by("pk")
            }
            policy = standing.pop(policy_id, None)
            if policy is None or policy.status != Status.PROPOSED:
                raise NotFoundError("No such change is waiting for a decision.")
            if approve:
                require_still_trusted(policy.proposed_by)
                require_independent(
                    caller.user, Action.CHAT_SAFEGUARD, policy.proposed_by, Action.CHAT_SAFEGUARD, now=now
                )
                for item in standing.values():
                    item.status = Status.REPLACED
                    item.save(update_fields=["status"])
            policy.status = Status.ACTIVE if approve else Status.REJECTED
            policy.decided_by = caller.user
            policy.decided_at = now
            policy.save(update_fields=["status", "decided_by", "decided_at"])
        caller.record(
            "chat_policy.approve" if approve else "chat_policy.reject",
            RESOURCE,
            policy.pk,
            decision,
            is_safeguarding=True,
        )
    return policy
