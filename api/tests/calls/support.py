"""A media server that remembers what it was told, and calls held in rooms made for chat. Every name is invented."""

from __future__ import annotations

import base64
import hashlib
import itertools
import json
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from django.test import TestCase
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.calls.models import CallParticipant, CallSession
from apps.calls.services import calls, joining
from apps.calls.services.joining import Caller, JoinToken
from apps.calls.services.media_server import MediaServerError, NotThereError, Permission, Present, Track, sign
from apps.calls.services.webhooks import receive
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser, RoleGrant, UserSession
from apps.messaging.domain.chat_rules import Capacity, RoomKind
from apps.messaging.services.chat.rooms import Invitee
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.chat.support import Device, Talk, cleared, colleagues, device_of, supervisor, talk
from tests.chat.test_watched_over_rooms import allow_minors, young_graduate
from tests.people import give, new_beneficiary, new_school
from tests.workspaces.support import Team

_ids = itertools.count(1)


@dataclass
class FakeMediaServer:
    """``broken`` names what it refuses to do; ``slow`` how long each request takes."""

    rooms: dict[str, dict[str, Present]] = field(default_factory=dict)
    metadata: dict[str, str] = field(default_factory=dict)
    asked: list[tuple[str, ...]] = field(default_factory=list)
    broken: set[str] = field(default_factory=set)
    slow: dict[str, float] = field(default_factory=dict)
    said_at: dict[str, float] = field(default_factory=dict)
    # What happens elsewhere while a request is on its way. Each runs once.
    meanwhile: dict[str, Callable[[], object]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _hear(self, what: str, *details: str) -> None:
        if what in self.slow:
            time.sleep(self.slow[what])
        with self._lock:
            self.asked.append((what, *details))
            self.said_at.setdefault(what, time.monotonic())
            happens = self.meanwhile.pop(what, None)
        if happens is not None:
            happens()
        if what in self.broken or "everything" in self.broken:
            raise MediaServerError(what)

    def times(self, what: str) -> int:
        return sum(entry[0] == what for entry in self.asked)

    def said(self, room: str) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.metadata[room])
        return found

    def connect(self, room: str, identity: str, *, muted: bool = False) -> Present:
        """Someone holding a token connects, sending sound and pictures."""
        tracks = tuple(Track(f"TR_{next(_ids)}", muted) for _ in range(2))
        one = Present(identity, f"PA_{next(_ids)}", tracks, None)
        self.rooms.setdefault(room, {})[identity] = one
        return one

    def create_room(self, room: str, metadata: str, max_people: int) -> None:
        self._hear("create_room", room)
        self.rooms.setdefault(room, {})
        self.metadata.setdefault(room, metadata)

    def delete_room(self, room: str) -> None:
        self._hear("delete_room", room)
        self.rooms.pop(room, None)

    def remove(self, room: str, identity: str) -> None:
        self._hear("remove", room, identity)
        self.rooms.get(room, {}).pop(identity, None)

    def _refuse_absent(self, room: str, identity: str) -> None:
        """Changing someone who has just gone fails like any other trouble, not as "not found"."""
        if identity not in self.rooms.get(room, {}):
            raise MediaServerError(identity)

    def mute(self, room: str, identity: str, track: str) -> None:
        self._hear("mute", room, identity, track)
        with self._lock:
            self._refuse_absent(room, identity)
            one = self.rooms[room][identity]
            muted = tuple(replace(item, muted=item.muted or item.sid == track) for item in one.tracks)
            self.rooms[room][identity] = replace(one, tracks=muted)

    def permit(self, room: str, identity: str, permission: Permission) -> None:
        self._hear("permit", room, identity)
        with self._lock:
            self._refuse_absent(room, identity)
            self.rooms[room][identity] = replace(self.rooms[room][identity], permission=permission)

    def set_metadata(self, room: str, metadata: str) -> None:
        self._hear("set_metadata", room)
        if room not in self.rooms:
            raise NotThereError(room)
        self.metadata[room] = metadata

    def present(self, room: str) -> list[Present]:
        self._hear("present", room)
        return list(self.rooms.get(room, {}).values())

    def start_recording(self, room: str, key: str) -> str:
        self._hear("start_recording", room, key)
        return f"EG_{next(_ids)}"

    def stop_recording(self, job: str) -> None:
        self._hear("stop_recording", job)


def session_of(user: AppUser) -> UserSession:
    now = timezone.now()
    with rls_transaction(SYSTEM_CONTEXT):
        return UserSession.open_for(
            user,
            session_key_hash=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
            privileged=False,
            started_at=now,
            now=now,
        )


def origin(device: Device, session: UserSession | None = None) -> Caller:
    return Caller(device.id, (session or session_of(device.user)).pk, "0" * 64)


def message(event: str, room: str, person: Present | None = None) -> dict[str, Any]:
    said: dict[str, Any] = {
        "id": f"EV_{uuid.uuid4().hex}",
        "event": event,
        "createdAt": str(int(timezone.now().timestamp())),
        "room": {"sid": "RM_test", "name": room},
    }
    if person is not None:
        said["participant"] = {"sid": person.sid, "identity": person.identity}
    return said


def signed(body: bytes, now: datetime | None = None, **claims: Any) -> str:
    """The way the media server signs: for five minutes, over the digest of the body."""
    at = int((now or timezone.now()).timestamp())
    digest = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")
    return sign({"iat": at, "nbf": at, "exp": at + 300, "sha256": digest, **claims})


def tell(event: str, room: str, person: Present | None = None) -> None:
    body = json.dumps(message(event, room, person)).encode("utf-8")
    with committed():
        receive(signed(body), body, now=timezone.now())


def committed() -> AbstractContextManager[object]:
    """What waits for the end of a transaction runs when the block ends, because a test's own never commits."""
    return TestCase.captureOnCommitCallbacks(execute=True)


@dataclass
class Held:
    """A call as the test sees it, with the media server that carries it."""

    id: uuid.UUID
    talk: Talk
    media: FakeMediaServer
    origins: dict[uuid.UUID, Caller] = field(default_factory=dict)

    def row(self) -> CallSession:
        with rls_transaction(SYSTEM_CONTEXT):
            return CallSession.objects.select_related("chat_room").get(pk=self.id)

    def person(self, device: Device) -> CallParticipant:
        with rls_transaction(SYSTEM_CONTEXT):
            return CallParticipant.objects.get(call=self.id, user=device.user)

    @property
    def room(self) -> str:
        return self.row().media_room_name

    def origin(self, device: Device) -> Caller:
        return self.origins.setdefault(device.id, origin(device))

    def join(self, device: Device) -> calls.CallView:
        with committed():
            return joining.join_call(device.user, self.id, self.origin(device), now=timezone.now())

    def token(self, device: Device) -> JoinToken:
        with committed():
            return joining.issue_token(device.user, self.id, self.origin(device), now=timezone.now())

    def connect(self, *devices: Device) -> list[Present]:
        """Joins, takes a token and connects, one device after the other."""
        found = []
        for device in devices:
            self.join(device)
            self.token(device)
            found.append(self.arrive(device))
        return found

    def arrive(self, device: Device) -> Present:
        present = self.media.connect(self.room, f"{device.user.pk}:{device.id}")
        tell("participant_joined", self.room, present)
        return present

    def drop(self, device: Device) -> None:
        identity = f"{device.user.pk}:{device.id}"
        present = self.media.rooms[self.room].pop(identity)
        tell("participant_left", self.room, present)


def held(room: Talk, media: FakeMediaServer, host: Device | None = None, **extra: Any) -> Held:
    starter = host or room.opener
    new = calls.NewCall(uuid.uuid4(), room.room_id, starter.id, **extra)
    calls.open_call(starter.user, new, now=timezone.now())
    return Held(new.call_id, room, media)


def plain_call(media: FakeMediaServer, **extra: Any) -> tuple[Held, Device, Device]:
    one, two = colleagues()
    return held(talk(one, two), media, **extra), one, two


@dataclass
class Protected:
    call: Held
    adults: Sequence[Device]
    young: Device
    row: Beneficiary


def protected_call(media: FakeMediaServer, pair: tuple[AppUser, AppUser], adults: int = 2, **extra: Any) -> Protected:
    """A call with someone under eighteen, in a room that ``adults`` watch over."""
    allow_minors(pair)
    young, row = young_graduate()
    cleared_people = [device_of(cleared(pair)) for _ in range(adults)]
    first, *rest = cleared_people
    room = talk(
        first,
        *(supervisor(one.user) for one in rest),
        Invitee(young.user.pk, Capacity.BENEFICIARY),
        kind=RoomKind.SAFEGUARDED_BENEFICIARY,
        own_capacity=Capacity.SUPERVISOR,
        beneficiary_id=row.pk,
    )
    room.commit(first, adds=[*rest, young])
    return Protected(held(room, media, **extra), cleared_people, young, row)


def call_with_someone_under_age(media: FakeMediaServer, *, role: Role | None = None) -> tuple[Held, Device, RoleGrant]:
    """An ordinary call. One of the two came to count as a minor after their conversation began:
    by their record, or by ``role`` without a record.
    The grant is the one they take part under."""
    school = new_school()
    one, two = colleagues(school)
    call = held(talk(one, two), media)
    with rls_transaction(SYSTEM_CONTEXT):
        taking_part = RoleGrant.objects.get(user=two.user)
    if role is None:
        born = date(timezone.localdate().year - 16, 1, 1)
        new_beneficiary(school, user=two.user, date_of_birth=born, birth_year=born.year)
    else:
        give(two.user, role, school)
    return call, two, taking_part


def committee_call(media: FakeMediaServer, team: Team | None = None, **extra: Any) -> tuple[Held, list[Device]]:
    """The chair's, the secretary's and the member's devices. The chair starts it."""
    team = team or Team()
    devices = [device_of(person) for person in (team.chair, team.secretary, team.member)]
    return held(talk(*devices, kind=RoomKind.COMMITTEE, title="Committee"), media, **extra), devices
