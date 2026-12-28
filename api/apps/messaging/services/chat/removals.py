"""Who may still read a room, and who must be taken out of its encryption before anyone writes in it again."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from django.db import connection
from django.db.models import F, Q

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.minority import count_as_minors
from apps.beneficiaries.services.records import GRADUATE_ROLES
from apps.identity.domain.policy import GrantFacts
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import AppUser, RoleGrant
from apps.identity.services.authorization import grant_facts
from apps.identity.services.place_rules import access_has_ended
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
from apps.platform.services.after_commit import after_commit
from apps.platform.services.audit import record_audit_event

SUPERVISORS_NEEDED = 2
# Takes the room that a person or one of their devices has just lost.
LeaverWatch = Callable[[uuid.UUID], None]
_watches: list[LeaverWatch] = []


def register_leaver_watch(watch: LeaverWatch) -> None:
    """For an app whose own work in a room ends with someone's place in it."""
    _watches.append(watch)


def _tell_watches(room: ChatRoom) -> None:
    for watch in _watches:
        after_commit(watch, room.pk)


def policy_for_minors() -> MinorPolicy:
    active = SafeguardingChannelPolicy.objects.filter(status=SafeguardingChannelPolicy.Status.ACTIVE).first()
    return MinorPolicy(active.minor_channel_policy) if active else MinorPolicy.GUARDIAN_ONLY


def minors_among(user_ids: Collection[uuid.UUID], now: datetime) -> set[uuid.UUID]:
    """Of these accounts, counted as the database counts them. Someone of age whose move to adulthood is not complete
    still counts, and so does a graduate whose account has no record that says how old they are."""
    ids = list(user_ids)
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM unnest(%s::uuid[]) AS id WHERE messaging_is_minor_account(id)", [ids])
            return {row[0] for row in cursor.fetchall()}
    owners = dict(Beneficiary.objects.filter(user__in=ids).values_list("pk", "user_id"))
    roles = [role.value for role in GRADUATE_ROLES]
    held_or_ran_out = Q(revoked_at__isnull=True) | Q(valid_until__lte=F("revoked_at"))
    graduates = RoleGrant.objects.filter(held_or_ran_out, user__in=ids, role__in=roles)
    unlinked = set(graduates.values_list("user_id", flat=True)) - set(owners.values())
    return unlinked | {owners[pk] for pk in count_as_minors(owners, now)}


def _still_reaches(room: ChatRoom, member: ChatRoomParticipant, grant: GrantFacts, now: datetime) -> bool:
    if grant.scope.kind != member.via_scope_type or grant.scope.scope_id != member.via_scope_id:
        return False
    if access_has_ended(grant.role, grant.scope.scope_id):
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


def beneficiary_accounts(room: ChatRoom) -> set[uuid.UUID]:
    """The account of the person the room is about, which a merge moves to the record that is kept."""
    records = Beneficiary.objects.filter(Q(pk=room.beneficiary_id) | Q(merged_sources=room.beneficiary_id))
    return set(records.filter(user__isnull=False).values_list("user_id", flat=True))


def _minors_in(room: ChatRoom, members: Collection[ChatRoomParticipant], now: datetime) -> set[uuid.UUID]:
    """Whoever takes part as the beneficiary counts by the room's own record as well, since erasing that record takes
    the account off it."""
    minors = minors_among({member.user_id for member in members}, now)
    if room.beneficiary_id is not None and count_as_minors([room.beneficiary_id], now):
        minors |= {member.user_id for member in members if member.capacity == Capacity.BENEFICIARY}
    return minors


@dataclass(frozen=True, slots=True)
class Standing:
    """Of the people in a room: who may use it, and who only waits for their account to be released."""

    entitled: frozenset[uuid.UUID]
    held: frozenset[uuid.UUID]


def _live_grants(people: Collection[uuid.UUID], now: datetime) -> dict[uuid.UUID, list[GrantFacts]]:
    grants: dict[uuid.UUID, list[GrantFacts]] = defaultdict(list)
    for grant in RoleGrant.objects.filter(user__in=people, revoked_at__isnull=True, is_resource_pinned=False):
        facts = grant_facts(grant)
        if facts.is_live(now):
            grants[grant.user_id].append(facts)
    return grants


def standing_of(room: ChatRoom, members: Sequence[ChatRoomParticipant], now: datetime) -> Standing:
    """Call with system rights. An account that is held keeps its owner's place: a restore holds everyone, and nobody
    who left a conversation between two can be let in again."""
    people = [member.user_id for member in members]
    grants = _live_grants(people, now)
    open_accounts = AppUser.objects.filter(pk__in=people, is_active=True, deactivated_at__isnull=True)
    refusals = {user.pk: user.access_refusal() for user in open_accounts}
    barred: set[uuid.UUID] = set()
    if policy_for_minors() != MinorPolicy.TWO_ADULT_FRANKED:
        barred = _minors_in(room, members, now)
    if room.beneficiary_id is not None:
        own = beneficiary_accounts(room)
        barred |= {
            member.user_id
            for member in members
            if member.capacity == Capacity.BENEFICIARY and member.user_id not in own
        }
    staying = {
        member.user_id
        for member in members
        if member.user_id in refusals
        and member.user_id not in barred
        and any(_still_reaches(room, member, grant, now) for grant in grants[member.user_id])
    }
    entitled = frozenset(user_id for user_id in staying if refusals[user_id] is None)
    return Standing(entitled, frozenset(staying) - entitled)


def watching_supervisors(room: ChatRoom, now: datetime) -> int:
    """How many vetted adults can read the room on a device in use. Counted as the database counts them."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT messaging_supervisor_count(%s)", [room.pk])
            return int(cursor.fetchone()[0])
    reading = ChatRoomDeviceLeaf.objects.filter(room=room, removed_epoch__isnull=True, device__revoked_at__isnull=True)
    supervisors = list(
        room.participants.filter(
            left_at__isnull=True, capacity=Capacity.SUPERVISOR.value, user__in=reading.values("user_id")
        ).select_related("user")
    )
    grants = _live_grants([member.user_id for member in supervisors], now)
    return sum(
        member.user.access_refusal() is None
        and any(
            clears_safeguarding(grant)
            and (grant.scope.kind, grant.scope.scope_id) == (member.via_scope_type, member.via_scope_id)
            for grant in grants[member.user_id]
        )
        for member in supervisors
    )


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


@dataclass(frozen=True, slots=True)
class Settled:
    """What settling a room found. ``members`` are those who may use it now."""

    members: tuple[ChatRoomParticipant, ...]
    ended: tuple[uuid.UUID, ...] = ()
    new_manager: uuid.UUID | None = None


def settle(room: ChatRoom, now: datetime) -> Settled:
    """Take out whoever lost access. Call holding the room, with system rights."""
    members = list(room.participants.filter(left_at__isnull=True).order_by("joined_at", "pk"))
    standing = standing_of(room, members, now)
    staying: list[ChatRoomParticipant] = []
    for member in members:
        if member.user_id in standing.entitled:
            staying.append(member)
        elif member.user_id in standing.held:
            staying.append(member)
            open_removal(room, member.user_id, None, RemovalReason.ACCESS_ENDED, now)
        else:
            end_membership(room, member, RemovalReason.ACCESS_ENDED, now)
    entitled = tuple(member for member in staying if member.user_id in standing.entitled)
    heir = None if any(member.is_manager for member in staying) else _next_manager(room, entitled)
    if heir is not None:
        heir.is_manager = True
        heir.save(update_fields=["is_manager"])
    pause_unless_watched(room, now)
    gone = tuple(member.user_id for member in members if member not in staying)
    return Settled(entitled, gone, heir.user_id if heir is not None else None)


def is_settled(room: ChatRoom, now: datetime) -> bool:
    """Whether settling the room would change nothing. Needs no lock, so the regular check can pass most rooms by."""
    members = list(room.participants.filter(left_at__isnull=True))
    standing = standing_of(room, members, now)
    if len(standing.entitled) + len(standing.held) < len(members):
        return False
    waiting = PendingMemberRemoval.objects.filter(room=room, device__isnull=True, closed_at__isnull=True)
    unasked = ChatRoomDeviceLeaf.objects.filter(room=room, user__in=standing.held, removed_epoch__isnull=True)
    if unasked.exclude(user__in=waiting.values("user_id")).exists():
        return False
    return room.is_frozen_pending_supervisor == _must_pause(room, members, now)


def record_changes(room: ChatRoom, settled: Settled) -> None:
    """Call last, since every audited change waits for the one before it."""
    marked = (
        {"sensitivity": SensitivityTier.SAFEGUARDING.value}
        if room.sensitivity_tier == SensitivityTier.SAFEGUARDING
        else {}
    )
    changes = [("chat_room.access_ended", user_id) for user_id in settled.ended]
    if settled.new_manager is not None:
        changes.append(("chat_room.take_over", settled.new_manager))
    for action, user_id in changes:
        record_audit_event(
            action=action,
            resource_type="chat_room",
            resource_id=str(room.pk),
            outcome="success",
            actor_role="system",
            metadata={"user_id": str(user_id), **marked},
        )


def _next_manager(room: ChatRoom, members: Sequence[ChatRoomParticipant]) -> ChatRoomParticipant | None:
    """Someone who watches over the room before anyone else, then its own people before those of another place. Never
    a donor's own people, since staff decide who takes part."""
    donors: set[uuid.UUID] = set()
    if room.is_open_to_donors:
        held = RoleGrant.objects.filter(role=Role.DONOR_PARTNER.value, scope_id=room.scope_id, revoked_at__isnull=True)
        donors = set(held.values_list("user_id", flat=True))
    fit = [member for member in members if member.capacity not in WATCHED_OVER and member.user_id not in donors]
    return min(
        fit,
        key=lambda member: (member.capacity != Capacity.SUPERVISOR, member.via_scope_id != room.scope_id),
        default=None,
    )


def _must_pause(room: ChatRoom, members: Collection[ChatRoomParticipant], now: datetime) -> bool:
    return bool(_minors_in(room, members, now)) and watching_supervisors(room, now) < SUPERVISORS_NEEDED


def pause_unless_watched(room: ChatRoom, now: datetime) -> None:
    """Call again whenever devices joined or left, since only an adult with a device in the room can watch it."""
    paused = _must_pause(room, list(room.participants.filter(left_at__isnull=True)), now)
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
