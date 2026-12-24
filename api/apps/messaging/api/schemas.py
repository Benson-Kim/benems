from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field

from apps.identity.api.endpoints import Changes, CursorResponse, optional, text
from apps.identity.api.schemas import CursorQuery, Strict
from apps.messaging.models import MAX_MESSAGE

Subject = Annotated[str, text(150, required=True)]
Body = Annotated[str, text(MAX_MESSAGE, required=True)]


class ThreadQuery(CursorQuery):
    beneficiary_id: uuid.UUID | None = None


class OwnThreadQuery(CursorQuery):
    archived: bool = False


class ThreadCreate(Strict):
    beneficiary_id: uuid.UUID
    subject: Subject
    body: Body


class OwnThreadCreate(Strict):
    subject: Subject
    body: Body


class MessageCreate(Strict):
    body: Body


class InboxChange(Changes):
    last_read_message_id: uuid.UUID | None = Field(
        default=None, description="The newest message shown. Null marks the conversation unread."
    )
    archived: bool = optional()


class ThreadResponse(Strict):
    id: uuid.UUID
    beneficiary_id: uuid.UUID
    beneficiary_name: str
    subject: str
    created_at: datetime
    last_message_at: datetime


class ThreadPage(CursorResponse):
    items: list[ThreadResponse]


class InboxState(Strict):
    read_at: datetime | None
    archived_at: datetime | None


class OwnThreadResponse(ThreadResponse):
    is_unread: bool
    archived_at: datetime | None


class OwnThreadPage(CursorResponse):
    items: list[OwnThreadResponse]


class MessageResponse(Strict):
    id: uuid.UUID
    from_staff: bool
    author_name: str
    is_mine: bool
    body: str
    created_at: datetime


class ConversationResponse(CursorResponse):
    """One page of a conversation, newest message first."""

    thread: ThreadResponse
    items: list[MessageResponse]
