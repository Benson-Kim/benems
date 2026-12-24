from __future__ import annotations

import uuid
from typing import cast

from django.http import HttpRequest, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import RateLimit, disclose, reads, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.messaging.api import schemas as s
from apps.messaging.models import MessageThread, ThreadInboxState, ThreadMessage
from apps.messaging.services import threads
from apps.platform.services.paging import CursorPage

TAG = "threads"
# One allowance for everything a person writes, in any conversation.
POSTS = RateLimit("thread-post", attempts=30, window_seconds=60)


def _thread(row: MessageThread) -> s.ThreadResponse:
    return s.ThreadResponse(
        id=row.id,
        beneficiary_id=row.beneficiary_id,
        beneficiary_name=row.beneficiary.full_name,
        subject=row.subject,
        created_at=row.created_at,
        last_message_at=row.last_message_at,
    )


def _own_thread(row: MessageThread, state: ThreadInboxState | None) -> s.OwnThreadResponse:
    return s.OwnThreadResponse(
        **_thread(row).model_dump(),
        is_unread=state is None or not state.has_read(row.last_message_at),
        archived_at=state.archived_at if state else None,
    )


def _message(request: HttpRequest, row: ThreadMessage) -> s.MessageResponse:
    return s.MessageResponse(
        id=row.id,
        from_staff=row.from_staff,
        author_name=row.author.display_name,
        is_mine=row.author_id == current_user(request).pk,
        body=row.body,
        created_at=row.created_at,
    )


def _conversation(request: HttpRequest, thread: MessageThread, page: CursorPage[ThreadMessage]) -> JsonResponse:
    disclose(request, "message_thread", [thread.pk])
    items = [_message(request, row) for row in page.items]
    return respond(s.ConversationResponse(thread=_thread(thread), items=items, next_cursor=page.next_cursor))


def _read(request: HttpRequest, thread_id: uuid.UUID, /) -> JsonResponse:
    thread = threads.get_thread(current_user(request), thread_id)
    disclose(request, "message_thread", [thread.pk])
    return respond(_thread(thread))


def _read_message(request: HttpRequest, message_id: uuid.UUID, /, thread_id: uuid.UUID) -> JsonResponse:
    message = threads.get_message(current_user(request), thread_id, message_id)
    disclose(request, "message_thread", [thread_id])
    return respond(_message(request, message))


def _read_own(request: HttpRequest, thread_id: uuid.UUID, /) -> JsonResponse:
    thread, state = threads.get_own_thread(current_user(request), thread_id)
    disclose(request, "message_thread", [thread.pk])
    return respond(_own_thread(thread, state))


def _read_own_message(request: HttpRequest, message_id: uuid.UUID, /, thread_id: uuid.UUID) -> JsonResponse:
    message = threads.get_own_message(current_user(request), thread_id, message_id)
    disclose(request, "message_thread", [thread_id])
    return respond(_message(request, message))


def _read_own_inbox(request: HttpRequest, _: None, /, thread_id: uuid.UUID) -> JsonResponse:
    return _respond_inbox(threads.get_own_thread(current_user(request), thread_id)[1])


def _respond_inbox(state: ThreadInboxState) -> JsonResponse:
    return respond(s.InboxState(read_at=state.read_at, archived_at=state.archived_at))


@reads(
    Action.THREAD_VIEW,
    EndpointSpec(
        "listThreads",
        "Conversations with graduates in your schools, latest activity first.",
        TAG,
        s.ThreadPage,
        query=s.ThreadQuery,
        errors=(404,),
    ),
)
def list_threads(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.ThreadQuery)
    page = threads.list_threads(
        current_user(request), beneficiary_id=query.beneficiary_id, cursor=query.cursor, limit=query.limit
    )
    disclose(request, "message_thread", [row.pk for row in page.items])
    return respond(s.ThreadPage(items=[_thread(row) for row in page.items], next_cursor=page.next_cursor))


@writes(
    Action.BENEFICIARY_CONTACT,
    EndpointSpec(
        "openThread",
        "Start a conversation with a graduate.",
        TAG,
        s.ThreadResponse,
        status=201,
        request=s.ThreadCreate,
        errors=(404, 409),
    ),
    recall=_read,
    limit=POSTS,
)
def open_thread(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.ThreadCreate)
    thread = threads.open_thread(current_user(request), body.beneficiary_id, body.subject, body.body)
    return respond(_thread(thread), 201)


@reads(
    Action.THREAD_VIEW,
    EndpointSpec(
        "readThread",
        "One conversation, newest message first.",
        TAG,
        s.ConversationResponse,
        query=CursorQuery,
        errors=(404,),
    ),
)
def read_thread(request: HttpRequest, thread_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    thread, page = threads.read_thread(current_user(request), thread_id, cursor=query.cursor, limit=query.limit)
    return _conversation(request, thread, page)


@writes(
    Action.BENEFICIARY_CONTACT,
    EndpointSpec(
        "replyInThread",
        "Reply to a graduate under your own name.",
        TAG,
        s.MessageResponse,
        status=201,
        request=s.MessageCreate,
        errors=(404, 409),
    ),
    recall=_read_message,
    limit=POSTS,
)
def reply(request: HttpRequest, thread_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MessageCreate).body
    return respond(_message(request, threads.reply_as_staff(current_user(request), thread_id, body)), 201)


@reads(
    Action.PORTAL_MESSAGE_MANAGE,
    EndpointSpec(
        "listOwnThreads",
        "The signed-in graduate's conversations, latest activity first.",
        TAG,
        s.OwnThreadPage,
        query=s.OwnThreadQuery,
        errors=(404,),
    ),
)
def list_own_threads(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.OwnThreadQuery)
    page, states = threads.list_own_threads(
        current_user(request), archived=query.archived, cursor=query.cursor, limit=query.limit
    )
    disclose(request, "message_thread", [row.pk for row in page.items])
    items = [_own_thread(row, states.get(row.pk)) for row in page.items]
    return respond(s.OwnThreadPage(items=items, next_cursor=page.next_cursor))


@writes(
    Action.PORTAL_MESSAGE_MANAGE,
    EndpointSpec(
        "openOwnThread",
        "Start a conversation with staff.",
        TAG,
        s.OwnThreadResponse,
        status=201,
        request=s.OwnThreadCreate,
        errors=(404,),
    ),
    recall=_read_own,
    limit=POSTS,
)
def open_own_thread(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.OwnThreadCreate)
    thread, state = threads.open_own_thread(current_user(request), body.subject, body.body)
    return respond(_own_thread(thread, state), 201)


@reads(
    Action.PORTAL_MESSAGE_MANAGE,
    EndpointSpec(
        "readOwnThread",
        "One of the signed-in graduate's conversations, newest message first.",
        TAG,
        s.ConversationResponse,
        query=CursorQuery,
        errors=(404,),
    ),
)
def read_own_thread(request: HttpRequest, thread_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    thread, page = threads.read_own_thread(current_user(request), thread_id, cursor=query.cursor, limit=query.limit)
    return _conversation(request, thread, page)


@writes(
    Action.PORTAL_MESSAGE_MANAGE,
    EndpointSpec(
        "postInOwnThread",
        "Write in one of the signed-in graduate's conversations.",
        TAG,
        s.MessageResponse,
        status=201,
        request=s.MessageCreate,
        errors=(404,),
    ),
    recall=_read_own_message,
    limit=POSTS,
)
def post_in_own_thread(request: HttpRequest, thread_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.MessageCreate).body
    return respond(_message(request, threads.post_in_own_thread(current_user(request), thread_id, body)), 201)


@writes(
    Action.PORTAL_MESSAGE_MANAGE,
    EndpointSpec(
        "changeOwnInbox",
        "Record the newest message you have read, mark a conversation unread, or file it away.",
        TAG,
        s.InboxState,
        request=s.InboxChange,
        errors=(404,),
    ),
    recall=_read_own_inbox,
    sensitive=False,
)
def change_own_inbox(request: HttpRequest, thread_id: uuid.UUID) -> JsonResponse:
    changes = cast(threads.InboxChanges, parse_body(request, s.InboxChange).sent())
    return _respond_inbox(threads.set_inbox_state(current_user(request), thread_id, changes))
