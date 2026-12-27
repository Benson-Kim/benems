"""Who may still read a room, and who must be taken out of its encryption before anyone writes in it again."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from datetime import datetime
from functools import partial

from django.db import transaction
from django.db.models import Q

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.minority import count_as_minors
from apps.identity.domain.policy import GrantFacts
from apps.identity.domain.roles import ScopeType, SensitivityTier
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import grant_facts
from apps.messaging.domain.chat_rules import Capacity, MinorPolicy, RemovalReason
from apps.messaging.models import (
    ChatDevice,
    ChatRoom,
    ChatRoomDeviceLeaf,
    ChatRoomParticipant,
    PendingMemberRemoval,
    SafeguardingChannelPolicy,
)
from apps.messaging.services.chat.access import WATCHED_OVER, clears_safeguarding, open_agreements

SUPERVISORS_NEEDED = 2
# Takes the room that a person or one of their devices has just lost.
LeaverWatch = Callable[[uuid.UUID], None]
_watches: list[LeaverWatch] = []


def register_leaver_watch(watch: LeaverWatch) -> None:
    """For an app whose own work in a room ends with someone's place in it."""
    _watches.append(watch)


def _tell_watches(room: ChatRoom) -> None:
    for watch in _watches:
        transaction.on_commit(partial(watch, room.pk), robust=True)


def policy_for_minors() -> MinorPolicy:
    active = SafeguardingChannelPolicy.objects.filter(status=SafeguardingChannelPolicy.Status.ACTIVE).first()
    return MinorPolicy(active.minor_channel_policy) if active else MinorPolicy.GUARDIAN_ONLY


def minors_among(user_ids: Collection[uuid.UUID], now: datetime) -> set[uuid.UUID]:
    """Of these accounts. Someone of age whose move to adulthood is not complete still counts."""
    owners = dict(Beneficiary.objects.filter(user__in=user_ids).values_list("pk", "user_id"))
    return {owners[pk] for pk in count_as_minors(owners, now)}


def _still_reaches(room: ChatRoom, member: ChatRoomParticipant, grant: GrantFacts, now: datetime) -> bool:
    if grant.scope.kind != member.via_scope_type or grant.scope.scope_id != member.via_scope_id:
        return False
    watched = member.capacity in WATCHED_OVER
    if room.sensitivity_tier == SensitivityTier.SAFEGUARDING and not watched and not clears_safeguarding(grant):
        return False
    if room.beneficiary is not None and not watched:
        everywhere = grant.scope.kind == ScopeType.ORGANIZATION
        return everywhere or grant.scope.scope_id in {room.beneficiary.school_id, room.beneficiary_id}
    if room.collaboration_link_id is not None and member.via_scope_id != room.scope_id:
        return open_agreements(now).filter(pk=room.collaboration_link_id).exists()
    return True


def entitled_people(room: ChatRoom, members: Sequence[ChatRoomParticipant], now: datetime) -> set[uuid.UUID]:
    """Of ``members``, those whose own access still opens the room. Call with system rights."""
    people = [member.user_id for member in members]
    grants: dict[uuid.UUID, list[GrantFacts]] = defaultdict(list)
    for grant in RoleGrant.objects.filter(user__in=people, revoked_at__isnull=True, is_resource_pinned=False):
        facts = grant_facts(grant)
        if facts.is_live(now):
            grants[grant.user_id].append(facts)
    usable = {user.pk for user in AppUser.objects.filter(pk__in=people) if user.access_refusal() is None}
    minors = minors_among(people, now)
    if minors and policy_for_minors() != MinorPolicy.TWO_ADULT_FRANKED:
        usable -= minors
    return {
        member.user_id
        for member in members
        if member.user_id in usable
        and any(_still_reaches(room, member, grant, now) for grant in grants[member.user_id])
    }


def open_removal(
    room: ChatRoom, user_id: uuid.UUID, device: ChatDevice | None, reason: RemovalReason, now: datetime
) -> None:
    """Call holding the room. Someone without a place in the encryption needs no removal."""
    _tell_watches(room)
    leaves = ChatRoomDeviceLeaf.objects.filter(room=room, user=user_id, removed_epoch__isnull=True)
    if device is not None:
        leaves = leaves.filter(device=device)
    waiting = PendingMemberRemoval.objects.filter(room=room, user=user_id, closed_at__isnull=True)
    if not leaves.exists() or waiting.filter(Q(device__isnull=True) | Q(device=device)).exists():
        return
    PendingMemberRemoval.objects.create(room=room, user_id=user_id, device=device, reason=reason.value, opened_at=now)
    room.heal_required = True
    room.save(update_fields=["heal_required"])


def end_membership(room: ChatRoom, member: ChatRoomParticipant, reason: RemovalReason, now: datetime) -> None:
    member.left_at = now
    member.save(update_fields=["left_at"])
    open_removal(room, member.user_id, None, reason, now)


def settle(room: ChatRoom, now: datetime) -> list[ChatRoomParticipant]:
    """Take out whoever lost access, and return who is left. Call holding the room, with system rights."""
    members = list(room.participants.filter(left_at__isnull=True).order_by("joined_at", "pk"))
    entitled = entitled_people(room, members, now)
    for member in members:
        if member.user_id not in entitled:
            end_membership(room, member, RemovalReason.ACCESS_ENDED, now)
    left = [member for member in members if member.user_id in entitled]
    _keep_a_manager(left)
    _pause_without_supervisors(room, left, now)
    return left


def _keep_a_manager(members: Sequence[ChatRoomParticipant]) -> None:
    if any(member.is_manager for member in members):
        return
    heir = next((member for member in members if member.capacity not in WATCHED_OVER), None)
    if heir is not None:
        heir.is_manager = True
        heir.save(update_fields=["is_manager"])


def _pause_without_supervisors(room: ChatRoom, members: Sequence[ChatRoomParticipant], now: datetime) -> None:
    supervisors = sum(member.capacity == Capacity.SUPERVISOR for member in members)
    paused = supervisors < SUPERVISORS_NEEDED and bool(minors_among([member.user_id for member in members], now))
    if room.is_frozen_pending_supervisor != paused:
        room.is_frozen_pending_supervisor = paused
        room.save(update_fields=["is_frozen_pending_supervisor"])


def leaves_to_remove(room: ChatRoom) -> list[ChatRoomDeviceLeaf]:
    waiting = PendingMemberRemoval.objects.filter(room=room, closed_at__isnull=True)
    people = {item.user_id for item in waiting if item.device_id is None}
    devices = {item.device_id for item in waiting if item.device_id is not None}
    leaves = ChatRoomDeviceLeaf.objects.filter(room=room, removed_epoch__isnull=True)
    return list(leaves.filter(Q(user__in=people) | Q(device__in=devices)).order_by("leaf_index"))


def close_removals(room: ChatRoom, epoch: int, now: datetime) -> None:
    """Those a commit carried out. Call once the leaves it removed are marked."""
    for item in PendingMemberRemoval.objects.filter(room=room, closed_at__isnull=True):
        inside = ChatRoomDeviceLeaf.objects.filter(room=room, user=item.user_id, removed_epoch__isnull=True)
        if item.device_id is not None:
            inside = inside.filter(device=item.device_id)
        if not inside.exists():
            item.closed_at = now
            item.closed_epoch = epoch
            item.save(update_fields=["closed_at", "closed_epoch"])
