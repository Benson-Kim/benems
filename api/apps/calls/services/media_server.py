"""What is asked of the media server, which carries the sound and pictures of a call without being able to open them.

Every request ends in a moment and can be repeated. Call it only after the transaction it follows has committed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Protocol
from urllib.parse import urlsplit

from django.conf import settings

TIMEOUT_SECONDS = 1.5
RETRY_SECONDS = 0.25
TRIES = 3
MAX_REPLY = 4 * 1024 * 1024
_ADMIN_LIFE = timedelta(seconds=30)
# The media server adds this to the moment before which it refuses tokens, which would keep out someone who may return.
_REVOCATION_LEEWAY = 60
_ROOMS = "livekit.RoomService"
_RECORDER = "livekit.Egress"
# A recording that has ended by itself is refused with the second.
_GONE = frozenset({"not_found"})
_OVER = frozenset({"not_found", "failed_precondition"})


class MediaServerError(Exception):
    """The media server did not do what was asked."""


class NotThereError(MediaServerError):
    """The room, person or recording is not on the media server, so there is nothing left to end."""


@dataclass(frozen=True, slots=True)
class Permission:
    can_publish: bool
    can_subscribe: bool
    # When any are named, the media server lets the person send these and nothing else.
    sources: tuple[str, ...] = ()

    def matches(self, other: Permission | None) -> bool:
        if other is None or self.can_subscribe != other.can_subscribe:
            return False
        return self.sources == other.sources and (bool(self.sources) or self.can_publish == other.can_publish)


NOTHING = Permission(can_publish=False, can_subscribe=False)


@dataclass(frozen=True, slots=True)
class Track:
    sid: str
    muted: bool


@dataclass(frozen=True, slots=True)
class Present:
    """A device that is connected to a call right now, as the media server says."""

    identity: str
    sid: str
    tracks: tuple[Track, ...] = ()
    permission: Permission | None = None


class MediaServer(Protocol):
    def create_room(self, room: str, metadata: str, max_people: int) -> None: ...

    def delete_room(self, room: str) -> None: ...

    def remove(self, room: str, identity: str) -> None: ...

    def mute(self, room: str, identity: str, track: str) -> None: ...

    def permit(self, room: str, identity: str, permission: Permission) -> None: ...

    def set_metadata(self, room: str, metadata: str) -> None: ...

    def present(self, room: str) -> list[Present]:
        """Everyone connected; nobody when the media server has no such room."""
        ...

    def start_recording(self, room: str, key: str) -> str:
        """Returns the name under which the recording can be stopped."""
        ...

    def stop_recording(self, job: str) -> None: ...


def _segment(value: Mapping[str, Any]) -> str:
    raw = json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sign(claims: Mapping[str, Any]) -> str:
    """A token that the media server accepts as coming from this server."""
    body = f"{_segment({'alg': 'HS256', 'typ': 'JWT'})}.{_segment({**claims, 'iss': settings.MEDIA_API_KEY})}"
    mark = hmac.new(settings.MEDIA_API_SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{base64.urlsafe_b64encode(mark).rstrip(b'=').decode('ascii')}"


def _first(value: Mapping[str, Any], *names: str) -> Any:
    """The server may spell a field in either of two ways."""
    return next((value[name] for name in names if name in value), None)


def _permission(value: object) -> Permission | None:
    if not isinstance(value, dict):
        return None
    sources = _first(value, "can_publish_sources", "canPublishSources") or ()
    return Permission(
        can_publish=bool(_first(value, "can_publish", "canPublish")),
        can_subscribe=bool(_first(value, "can_subscribe", "canSubscribe")),
        sources=tuple(sorted(str(item).lower() for item in sources)),
    )


class LiveKitServer:
    def __init__(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("The media server's address is not usable.")
        self._parts = parts

    def _connect(self) -> http.client.HTTPConnection:
        host, port = str(self._parts.hostname), self._parts.port
        if self._parts.scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=TIMEOUT_SECONDS)
        return http.client.HTTPConnection(host, port, timeout=TIMEOUT_SECONDS)

    def _ask(
        self,
        service: str,
        method: str,
        body: Mapping[str, Any],
        grant: Mapping[str, Any],
        over: frozenset[str] = _GONE,
    ) -> dict[str, Any]:
        now = int(time.time())
        token = sign(
            {"nbf": now - 5, "exp": now + int(_ADMIN_LIFE.total_seconds()), "jti": uuid.uuid4().hex, "video": grant}
        )
        connection = self._connect()
        try:
            connection.request(
                "POST",
                f"/twirp/{service}/{method}",
                json.dumps(body).encode("utf-8"),
                {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            )
            reply = connection.getresponse()
            content = reply.read(MAX_REPLY)
            said = json.loads(content or b"{}")
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise MediaServerError(f"{method} was not answered.") from error
        finally:
            connection.close()
        if reply.status == http.client.OK and isinstance(said, dict):
            return said
        code = said.get("code") if isinstance(said, dict) else None
        if code in over:
            raise NotThereError(f"{method} found nothing.")
        raise MediaServerError(f"{method} was refused with {reply.status}.")

    def _in_room(self, method: str, room: str, **body: Any) -> dict[str, Any]:
        return self._ask(_ROOMS, method, {"room": room, **body}, {"roomAdmin": True, "room": room})

    def create_room(self, room: str, metadata: str, max_people: int) -> None:
        body = {
            "name": room,
            "metadata": metadata,
            "max_participants": max_people,
            "empty_timeout": 300,
            "departure_timeout": 30,
        }
        self._ask(_ROOMS, "CreateRoom", body, {"roomCreate": True})

    def delete_room(self, room: str) -> None:
        try:
            self._ask(_ROOMS, "DeleteRoom", {"room": room}, {"roomCreate": True})
        except NotThereError:
            return

    def remove(self, room: str, identity: str) -> None:
        try:
            self._in_room(
                "RemoveParticipant", room, identity=identity, revoke_token_ts=int(time.time()) - _REVOCATION_LEEWAY
            )
        except NotThereError:
            return

    def mute(self, room: str, identity: str, track: str) -> None:
        self._in_room("MutePublishedTrack", room, identity=identity, track_sid=track, muted=True)

    def permit(self, room: str, identity: str, permission: Permission) -> None:
        self._in_room(
            "UpdateParticipant",
            room,
            identity=identity,
            permission={
                "can_publish": permission.can_publish,
                "can_subscribe": permission.can_subscribe,
                "can_publish_data": False,
                "can_update_metadata": False,
                "can_publish_sources": [source.upper() for source in permission.sources],
            },
        )

    def set_metadata(self, room: str, metadata: str) -> None:
        self._in_room("UpdateRoomMetadata", room, metadata=metadata)

    def present(self, room: str) -> list[Present]:
        try:
            said = self._in_room("ListParticipants", room)
        except NotThereError:
            return []
        people: Sequence[dict[str, Any]] = said.get("participants") or ()
        return [
            Present(
                identity=str(one.get("identity", "")),
                sid=str(one.get("sid", "")),
                tracks=tuple(
                    Track(str(track.get("sid", "")), bool(track.get("muted"))) for track in one.get("tracks") or ()
                ),
                permission=_permission(one.get("permission")),
            )
            for one in people
        ]

    def start_recording(self, room: str, key: str) -> str:
        said = self._ask(
            _RECORDER,
            "StartRoomCompositeEgress",
            {"room_name": room, "file_outputs": [{"file_type": "MP4", "filepath": key, "disable_manifest": True}]},
            {"roomRecord": True},
        )
        return str(_first(said, "egress_id", "egressId") or "")

    def stop_recording(self, job: str) -> None:
        try:
            self._ask(_RECORDER, "StopEgress", {"egress_id": job}, {"roomRecord": True}, _OVER)
        except NotThereError:
            return


@lru_cache(maxsize=2)
def _server(url: str) -> MediaServer:
    return LiveKitServer(url)


_stand_in: list[MediaServer] = []


def use_media_server(server: MediaServer | None) -> None:
    """Puts another server in place for tests; None takes it away."""
    _stand_in[:] = [server] if server is not None else []


def is_set_up() -> bool:
    return bool(_stand_in or settings.MEDIA_API_URL)


def media_server() -> MediaServer:
    if _stand_in:
        return _stand_in[0]
    if not settings.MEDIA_API_URL:
        raise MediaServerError("No media server is set up.")
    return _server(settings.MEDIA_API_URL)


def seconds(moment: datetime) -> int:
    return int(moment.timestamp())
