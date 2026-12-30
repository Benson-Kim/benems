"""Opening a room, showing it, and deciding who is in it."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.access import find_beneficiary, hold_beneficiaries
from apps.identity.domain.policy import RULES, Action, AuthorizationContext, GrantFacts, ScopeRef, evaluate_policy
from apps.identity.domain.roles import Role, ScopeType, SensitivityTier
from apps.identity.models import AppUser, SafeguardingAppointmentApproval, ScopeNode
from apps.identity.services.authorization import load_whole_actor
from apps.identity.services.custody import refuse_own_appointee
from apps.identity.services.place_rules import access_has_ended
from apps.messaging.domain import chat_rules as rules
from apps.messaging.domain.chat_rules import Capacity, MinorPolicy, RemovalReason, RoomKind
from apps.messaging.domain.errors import InvalidWireError
from apps.messaging.domain.mls_wire import WireError, read_group_info
from apps.messaging.models import (
    ChatDevice,
    ChatRoom,
    ChatRoomDeviceLeaf,
    ChatRoomParticipant,
    PendingMemberRemoval,
)
from apps.messaging.services.chat.access import (
    WATCHED_OVER,
    ChatCaller,
    clears_safeguarding,
    lock_room,
    open_agreements,
    reading,
    writing,
)
from apps.messaging.services.chat.devices import writing_device
from apps.messaging.services.chat.key_log import known_head
from apps.messaging.services.chat.removals import (
    SUPERVISORS_NEEDED,
    beneficiary_accounts,
    end_membership,
    minors_among,
    pause_unless_watched,
    policy_for_minors,
    record_changes,
    settle,
)
from apps.messaging.services.chat.signals import announce_rooms
from apps.platform.domain.errors import (
    AuthRequiredError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.platform.services.personal_data import ERASED_TEXT
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.retention.services.subject_keys import SubjectTextSealer
from apps.schools.services.access import school_scope
from apps.workspaces.models import CrossCommitteeCollaborationLink

ROOM = "chat_room"
_sealer = SubjectTextSealer()


@dataclass(frozen=True, slots=True)
class Invitee:
    user_id: uuid.UUID
    capacity: Capacity = Capacity.MEMBER


@dataclass(frozen=True, slots=True)
class NewRoom:
    kind: RoomKind
    group_id: bytes
    group_info: bytes
    device_id: uuid.UUID
    title: str
    people: tuple[Invitee, ...]
    own_capacity: Capacity = Capacity.MEMBER
    # The donor or partner of a stakeholder room.
    scope_id: uuid.UUID | None = None
    beneficiary_id: uuid.UUID | None = None
    collaboration_link_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class RoomView:
    room: ChatRoom
    title: str
    membership: ChatRoomParticipant
    members: tuple[ChatRoomParticipant, ...]
    names: dict[uuid.UUID, str]
    devices: tuple[ChatDevice, ...] = ()
    leaves: tuple[ChatRoomDeviceLeaf, ...] = ()
    removals: tuple[PendingMemberRemoval, ...] = ()


def _place(caller: ChatCaller, new: NewRoom, beneficiary: Beneficiary | None) -> ScopeRef:
    own = caller.grant.scope
    if beneficiary is not None:
        return ScopeRef(ScopeType.GRADUATE, beneficiary.pk)
    if new.kind == RoomKind.COMMITTEE and own.kind != ScopeType.COMMITTEE:
        raise ValidationError("Choose your access to the committee first.")
    if new.kind != RoomKind.STAKEHOLDER:
        return own
    partner = new.scope_id or own.scope_id
    if partner is None or not ScopeNode.objects.filter(pk=partner, kind=ScopeType.DONOR_PARTNER.value).exists():
        raise ValidationError("Choose which partner the conversation is with.")
    return ScopeRef(ScopeType.DONOR_PARTNER, partner)


def _link(caller: ChatCaller, new: NewRoom, now: datetime) -> CrossCommitteeCollaborationLink | None:
    if new.collaboration_link_id is None:
        return None
    link = CrossCommitteeCollaborationLink.objects.filter(pk=new.collaboration_link_id).first()
    committees = {link.source_committee_id, link.target_committee_id} if link else set()
    if link is None or caller.grant.scope.scope_id not in committees:
        raise NotFoundError("Agreement not found.")
    if not open_agreements(now).filter(pk=link.pk).exists():
        raise ConflictError("The two committees have no agreement to talk that is in force.")
    return link


def _entry(room: ChatRoom, person: AppUser, capacity: Capacity, now: datetime) -> GrantFacts:
    """The access that lets ``person`` into the room, or a refusal."""
    refusal = PermissionDeniedError(
        "This person has no access that opens this conversation.", details={"policy_id": "pol.chat.entry"}
    )
    try:
        actor = load_whole_actor(person)
    except AuthRequiredError:
        raise refusal from None
    live = [
        grant
        for grant in actor.grants
        if grant.is_live(now)
        and not grant.is_resource_pinned
        and grant.role in RULES[Action.CHAT_USE].roles
        and not access_has_ended(grant.role, grant.scope.scope_id)
    ]
    if capacity in WATCHED_OVER:
        found = _watched_over_entry(room, person, capacity, live)
    elif room.beneficiary is not None:
        action = Action.CHAT_USE if room.kind == RoomKind.SAFEGUARDED_BENEFICIARY else Action.BENEFICIARY_CONTACT
        decision = evaluate_policy(
            actor,
            action,
            AuthorizationContext(
                now=now,
                required_scope=school_scope(room.beneficiary.school_id),
                conflicted_member_ids=frozenset(map(str, beneficiary_accounts(room))),
                sensitivity=SensitivityTier(room.sensitivity_tier),
            ),
        )
        found = decision.grant if decision.grant in live else None
    else:
        found = next((grant for grant in live if _opens(room, grant)), None)
    if found is None:
        raise refusal
    return found


def _watched_over_entry(
    room: ChatRoom, person: AppUser, capacity: Capacity, live: Sequence[GrantFacts]
) -> GrantFacts | None:
    if room.beneficiary is None:
        return None
    if capacity == Capacity.BENEFICIARY:
        if person.pk not in beneficiary_accounts(room):
            return None
        return next((grant for grant in live if grant.role == Role.GRADUATE), None)
    place = ScopeRef(ScopeType.GRADUATE, room.beneficiary_id)
    return next((grant for grant in live if grant.role == Role.GUARDIAN_PROXY and grant.scope == place), None)


def _opens(room: ChatRoom, grant: GrantFacts) -> bool:
    if room.sensitivity_tier == SensitivityTier.SAFEGUARDING and not clears_safeguarding(grant):
        return False
    link = room.collaboration_link
    if link is not None and grant.scope.kind == ScopeType.COMMITTEE:
        return grant.scope.scope_id in {link.source_committee_id, link.target_committee_id}
    place = ScopeRef(ScopeType(room.scope_type), room.scope_id)
    if room.kind == RoomKind.STAKEHOLDER:
        return grant.covers(place, ())
    return grant.scope.kind == place.kind and grant.scope.scope_id == place.scope_id


def _check_supervisor(person: AppUser, others: Sequence[AppUser], now: datetime) -> None:
    vetted = SafeguardingAppointmentApproval.objects.filter(
        target_user=person, status=SafeguardingAppointmentApproval.Status.CONSUMED
    )
    if not vetted.exists():
        raise PermissionDeniedError(
            "A supervisor needs a safeguarding appointment two people agreed to.",
            details={"policy_id": "pol.chat.supervisor"},
        )
    for other in others:
        refuse_own_appointee(person, other, Action.CHAT_SAFEGUARD, now=now)


# An unknown age counts as a minor's, so the words must not say that somebody is one
_NOT_YET_ADULT = "Someone who is not confirmed as an adult yet"


def _check_minors(
    room: ChatRoom, people: dict[uuid.UUID, Capacity], now: datetime, *, joining: Capacity | None = None
) -> None:
    """A supervisor may always join: the room stays paused until enough of them can read it."""
    minors = minors_among(people, now)
    if not minors:
        return
    policy = policy_for_minors()
    if policy == MinorPolicy.GUARDIAN_ONLY:
        raise ConflictError(f"{_NOT_YET_ADULT} takes part through their guardian.")
    if policy == MinorPolicy.TWO_ADULT_AUDITED:
        raise ConflictError(f"{_NOT_YET_ADULT} writes in the conversations staff can read, not here.")
    supervisors = sum(capacity == Capacity.SUPERVISOR for capacity in people.values())
    is_watched = supervisors >= SUPERVISORS_NEEDED or joining == Capacity.SUPERVISOR
    are_watched_over = all(people[minor] == Capacity.BENEFICIARY for minor in minors)
    if room.kind != RoomKind.SAFEGUARDED_BENEFICIARY or not is_watched or not are_watched_over:
        raise ConflictError(f"{_NOT_YET_ADULT} writes only where two vetted adults watch over the conversation.")


def _admit(
    room: ChatRoom, person: AppUser, capacity: Capacity, grant: GrantFacts, caller: ChatCaller, *, manages: bool
) -> ChatRoomParticipant:
    return ChatRoomParticipant.objects.create(
        room=room,
        user=person,
        capacity=capacity.value,
        via_scope_type=grant.scope.kind.value,
        via_scope_id=grant.scope.scope_id,
        is_manager=manages,
        added_by=caller.user,
        # The room may have been busy with a concern, which is kept from everybody who was there before it.
        joined_at=max(caller.now, timezone.now()),
        last_read_seq=room.last_room_seq,
    )


def _check_shape(new: NewRoom, actor: AppUser) -> None:
    people = [invitee.user_id for invitee in new.people]
    if actor.pk in people or len(set(people)) != len(people):
        raise ValidationError("Name each other person once.")
    if new.kind == RoomKind.DIRECT and len(people) != 1:
        raise ValidationError("A direct conversation is between two people.")
    if len(people) >= rules.MAX_PARTICIPANTS:
        raise ValidationError(f"A conversation has at most {rules.MAX_PARTICIPANTS} people.")
    if (new.kind in rules.ABOUT_A_BENEFICIARY) != (new.beneficiary_id is not None):
        raise ValidationError("Name the beneficiary for a conversation about one, and only then.")
    if new.collaboration_link_id is not None and new.kind != RoomKind.COMMITTEE:
        raise ValidationError("Only a committee conversation joins two committees.")
    if new.own_capacity in WATCHED_OVER:
        raise ValidationError("Someone who is watched over does not open the conversation.")
    try:
        info = read_group_info(new.group_info)
    except WireError as error:
        raise InvalidWireError(str(error)) from None
    if len(new.group_id) != rules.GROUP_ID or (info.group_id, info.epoch, info.signer) != (new.group_id, 0, 0):
        raise InvalidWireError("The description of the room does not match it.")


def _tier(new: NewRoom, caller: ChatCaller) -> SensitivityTier:
    if new.kind == RoomKind.SAFEGUARDED_BENEFICIARY:
        return SensitivityTier.SAFEGUARDING
    in_cleared_committee = new.kind == RoomKind.COMMITTEE and clears_safeguarding(caller.grant)
    return SensitivityTier.SAFEGUARDING if in_cleared_committee else SensitivityTier.STANDARD


def open_room(actor: AppUser, new: NewRoom, *, now: datetime) -> RoomView:
    """The creator's device is the only one in the encryption at first; it adds the others with its first commit."""
    _check_shape(new, actor)
    with writing(actor, now, people=[invitee.user_id for invitee in new.people]) as caller:
        decision = caller.decision(Action.CHAT_ROOM_OPEN)
        device = writing_device(caller, new.device_id)
        repeated = ChatRoom.objects.filter(mls_group_id=new.group_id, created_by=actor).first()
        if repeated is not None:
            return _view(caller, caller.membership(repeated.pk))
        beneficiary = find_beneficiary(caller.user, new.beneficiary_id, now) if new.beneficiary_id else None
        with caller.elevated():
            if beneficiary is not None:
                (beneficiary,) = hold_beneficiaries(beneficiary.pk)
                if beneficiary.merged_into_id is not None or beneficiary.archived_at is not None:
                    raise ConflictError("This record is closed.")
            place = _place(caller, new, beneficiary)
            room = ChatRoom(
                mls_group_id=new.group_id,
                room_kind=new.kind.value,
                scope_type=place.kind.value,
                scope_id=place.scope_id,
                collaboration_link=_link(caller, new, now),
                sensitivity_tier=_tier(new, caller).value,
                beneficiary=beneficiary,
                group_info=new.group_info,
                group_info_epoch=0,
                created_by=caller.user,
                created_at=now,
                last_activity_at=now,
            )
            room.sealed_title = _seal_title(room, new.title)
            known_head(read_group_info(new.group_info).key_log_head)
            if ChatRoom.objects.filter(mls_group_id=new.group_id).exists():
                raise ConflictError("Start the conversation again.")
            room.save(force_insert=True)
            _fill(caller, room, new)
            ChatRoomDeviceLeaf.objects.create(room=room, user=caller.user, device=device, leaf_index=0, added_epoch=0)
            pause_unless_watched(room, now)
        view = _view(caller, caller.membership(room.pk))
        caller.record(
            "chat_room.open",
            ROOM,
            room.pk,
            decision,
            is_safeguarding=_is_safeguarding(room),
            kind=room.room_kind,
            people=len(new.people) + 1,
        )
        announce_rooms([room.pk])
        return view


def _fill(caller: ChatCaller, room: ChatRoom, new: NewRoom) -> None:
    capacities = {caller.user.pk: new.own_capacity, **{one.user_id: one.capacity for one in new.people}}
    people = {user.pk: user for user in AppUser.objects.filter(pk__in=capacities)}
    if len(people) != len(capacities):
        raise NotFoundError("Person not found.")
    _check_minors(room, capacities, caller.now)
    supervisors: list[AppUser] = []
    for user_id, capacity in capacities.items():
        person = people[user_id]
        grant = _entry(room, person, capacity, caller.now)
        if person.pk == caller.user.pk and grant.scope != caller.grant.scope:
            raise PermissionDeniedError(
                "The access you chose does not open this conversation.", details={"policy_id": "pol.chat.entry"}
            )
        if capacity == Capacity.SUPERVISOR:
            _check_supervisor(person, supervisors, caller.now)
            supervisors.append(person)
        _admit(room, person, capacity, grant, caller, manages=person.pk == caller.user.pk)


def _seal_title(room: ChatRoom, title: str) -> str:
    text = title.strip()
    return _sealer.seal(*room.title_key, text) if text else ""


def _titles(rooms: Sequence[ChatRoom]) -> dict[uuid.UUID, str]:
    shown: dict[uuid.UUID, str] = {}
    for kind in ("beneficiary", ROOM):
        named = [room for room in rooms if room.sealed_title and room.title_key[0] == kind]
        texts = _sealer.unseal_each(kind, [(room.title_key[1], room.sealed_title) for room in named])
        shown |= {room.pk: ERASED_TEXT if text is None else text for room, text in zip(named, texts, strict=True)}
    return shown


def _disclose(caller: ChatCaller, rooms: Sequence[ChatRoom]) -> None:
    ids = [room.pk for room in rooms]
    if ids:
        guard_sensitive_read(actor_id=caller.user.pk, resource_type=ROOM, record_ids=ids, now=caller.now)


def _names(caller: ChatCaller, members: Sequence[ChatRoomParticipant]) -> dict[uuid.UUID, str]:
    """People cannot read each other's accounts, so this reads as the system."""
    with caller.elevated():
        return dict(
            AppUser.objects.filter(pk__in={member.user_id for member in members}).values_list("pk", "display_name")
        )


def _view(caller: ChatCaller, membership: ChatRoomParticipant) -> RoomView:
    room = membership.room
    _disclose(caller, [room])
    with caller.elevated():
        members = tuple(room.participants.filter(left_at__isnull=True).order_by("joined_at", "pk"))
        leaves = tuple(room.leaves.filter(removed_epoch__isnull=True).order_by("leaf_index"))
        # A device that is out of use stays shown while it holds a place, so others can name what they remove.
        in_use = Q(user__in=[member.user_id for member in members], revoked_at__isnull=True)
        devices = tuple(
            ChatDevice.objects.filter(in_use | Q(pk__in=[leaf.device_id for leaf in leaves])).order_by("enrolled_at")
        )
        removals = tuple(room.pending_removals.filter(closed_at__isnull=True).order_by("opened_at"))
    return RoomView(
        room=room,
        title=_titles([room]).get(room.pk, ""),
        membership=membership,
        members=members,
        names=_names(caller, members),
        devices=devices,
        leaves=leaves,
        removals=removals,
    )


def list_rooms(actor: AppUser, *, now: datetime, before: datetime | None = None, limit: int = 50) -> list[RoomView]:
    """The rooms the chosen access opens, the most recently active first."""
    with reading(actor, now) as caller:
        caller.decision()
        rows: QuerySet[ChatRoomParticipant] = caller.memberships().select_related("room")
        if before is not None:
            rows = rows.filter(room__last_activity_at__lt=before)
        own = list(rows.order_by("-room__last_activity_at", "-room_id")[:limit])
        rooms = [membership.room for membership in own]
        _disclose(caller, rooms)
        titles = _titles(rooms)
        with caller.elevated():
            found = ChatRoomParticipant.objects.filter(room__in=rooms, left_at__isnull=True)
            members = list(found.order_by("joined_at", "pk"))
        names = _names(caller, members)
    return [
        RoomView(
            room=membership.room,
            title=titles.get(membership.room_id, ""),
            membership=membership,
            members=tuple(member for member in members if member.room_id == membership.room_id),
            names=names,
        )
        for membership in own
    ]


def get_room(actor: AppUser, room_id: uuid.UUID, *, now: datetime) -> RoomView:
    with reading(actor, now) as caller:
        return _view(caller, caller.membership(room_id))


def _is_safeguarding(room: ChatRoom) -> bool:
    return room.sensitivity_tier == SensitivityTier.SAFEGUARDING


def _require_manager(membership: ChatRoomParticipant) -> None:
    if not membership.is_manager:
        raise PermissionDeniedError(
            "Only someone who manages this conversation can do this.", details={"policy_id": "pol.chat.manage"}
        )


def rename_room(actor: AppUser, room_id: uuid.UUID, title: str, *, now: datetime) -> RoomView:
    with writing(actor, now) as caller:
        decision = caller.decision()
        room, membership = lock_room(caller, room_id)
        _require_manager(membership)
        with caller.elevated():
            room.sealed_title = _seal_title(room, title)
            room.save(update_fields=["sealed_title"])
        view = _view(caller, caller.membership(room_id))
        caller.record("chat_room.rename", ROOM, room.pk, decision, is_safeguarding=_is_safeguarding(room))
        announce_rooms([room.pk])
        return view


def add_participant(actor: AppUser, room_id: uuid.UUID, invitee: Invitee, *, now: datetime) -> RoomView:
    """Lets someone into the room. They can read once a member's device adds theirs to the encryption."""
    with writing(actor, now, people=[invitee.user_id]) as caller:
        decision = caller.decision()
        room, membership = lock_room(caller, room_id)
        _require_manager(membership)
        with caller.elevated():
            found = settle(room, now)
            members = found.members
            person = AppUser.objects.filter(pk=invitee.user_id).first()
            if person is None:
                raise NotFoundError("Person not found.")
            if room.kind == RoomKind.DIRECT:
                raise ConflictError("A direct conversation is between two people.")
            if any(member.user_id == person.pk for member in members):
                raise ConflictError("This person is already in the conversation.")
            if len(members) >= rules.MAX_PARTICIPANTS:
                raise ConflictError(f"A conversation has at most {rules.MAX_PARTICIPANTS} people.")
            grant = _entry(room, person, invitee.capacity, now)
            capacities = {member.user_id: Capacity(member.capacity) for member in members}
            _check_minors(room, {**capacities, person.pk: invitee.capacity}, now, joining=invitee.capacity)
            if invitee.capacity == Capacity.SUPERVISOR:
                watching = [key for key, capacity in capacities.items() if capacity == Capacity.SUPERVISOR]
                _check_supervisor(person, list(AppUser.objects.filter(pk__in=watching)), now)
            _admit(room, person, invitee.capacity, grant, caller, manages=False)
            pause_unless_watched(room, now)
        view = _view(caller, caller.membership(room_id))
        record_changes(room, found)
        caller.record(
            "chat_room.add_person",
            ROOM,
            room.pk,
            decision,
            is_safeguarding=_is_safeguarding(room),
            user_id=str(person.pk),
        )
        announce_rooms([room.pk])
        return view


def remove_participant(actor: AppUser, room_id: uuid.UUID, user_id: uuid.UUID, *, now: datetime) -> None:
    """Anyone may leave; only a manager takes someone else out. Reading stops at once, and writing waits until a
    member's device has taken theirs out of the encryption."""
    with writing(actor, now, people=[user_id]) as caller:
        decision = caller.decision()
        room, membership = lock_room(caller, room_id)
        is_self = user_id == actor.pk
        if not is_self:
            _require_manager(membership)
        with caller.elevated():
            member = room.participants.filter(user=user_id, left_at__isnull=True).first()
            if member is None:
                raise NotFoundError("This person is not in the conversation.")
            end_membership(room, member, RemovalReason.LEFT if is_self else RemovalReason.REMOVED, now)
            found = settle(room, now)
        record_changes(room, found)
        caller.record(
            "chat_room.leave" if is_self else "chat_room.remove_person",
            ROOM,
            room.pk,
            decision,
            is_safeguarding=_is_safeguarding(room),
            user_id=str(user_id),
        )
        announce_rooms([room.pk], also=[user_id])


def mark_read(actor: AppUser, room_id: uuid.UUID, up_to: int, *, now: datetime) -> int:
    with writing(actor, now) as caller:
        membership = caller.membership(room_id)
        with caller.elevated():
            seen = min(up_to, membership.room.last_room_seq)
            ChatRoomParticipant.objects.filter(pk=membership.pk, last_read_seq__lt=seen).update(last_read_seq=seen)
            return ChatRoomParticipant.objects.values_list("last_read_seq", flat=True).get(pk=membership.pk)
