from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable

from apps.messaging.models import ChatRoomParticipant
from apps.platform.services.live_signals import Signal, announce, is_live
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction


def announce_rooms(room_ids: Iterable[uuid.UUID], *, also: Iterable[uuid.UUID] = ()) -> None:
    """To everyone in the rooms, and to those named who just left them."""
    left = [str(user_id) for user_id in also]
    if not is_live():
        return
    people: dict[uuid.UUID, list[str]] = defaultdict(list)
    with rls_transaction(SYSTEM_CONTEXT):
        members = ChatRoomParticipant.objects.filter(room__in=list(room_ids), left_at__isnull=True)
        for room_id, user_id in members.order_by("room_id", "user_id").values_list("room_id", "user_id"):
            people[room_id].append(str(user_id))
    for room_id, user_ids in people.items():
        announce(Signal.ROOM_CHANGED, {"room_id": str(room_id), "user_ids": [*user_ids, *left]})
