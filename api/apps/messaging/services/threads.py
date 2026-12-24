"""Conversations between a graduate and staff.

A message always carries the account that wrote it. Staff can read a graduate's conversations, but writing
in one needs the authority to contact beneficiaries, and nobody writes as the graduate.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import TypedDict

from django.db.models import QuerySet
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.about import record_child_change
from apps.beneficiaries.services.access import (
    authorize_on,
    lineage,
    lock_beneficiary,
    lock_own_beneficiary,
    not_about,
    own_beneficiary,
    read_subject,
)
from apps.beneficiaries.services.merge_steps import move
from apps.beneficiaries.services.people import attach_accounts
from apps.beneficiaries.services.sealed_text import reveal, seal_text
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.messaging.models import MessageThread, ThreadInboxState, ThreadMessage
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.schools.services.access import acting_as, reach_for

_THREADS = Keyset("threads", ("-last_message_at", "-id"))
_MESSAGES = Keyset("thread-messages", ("-created_at", "-id"))
NOT_FOUND = "Conversation not found."


def _write(
    thread: MessageThread,
    beneficiary: Beneficiary,
    author: AppUser,
    body: str,
    decision: PolicyDecision,
    now: datetime,
    *,
    from_staff: bool,
) -> ThreadMessage:
    """Add the message. The caller holds the beneficiary, so messages in a conversation are written one at a
    time, and each is dated after the one before it even when its request started earlier."""
    previous = thread.last_message_at if thread.messages.exists() else None
    if previous is not None:
        now = max(now, previous + timedelta(microseconds=1))
    message = ThreadMessage.objects.create(
        thread=thread,
        author=author,
        from_staff=from_staff,
        body=seal_text(beneficiary.pk, body),
        sealed_for=beneficiary.pk,
        created_at=now,
    )
    _reveal([message])
    thread.last_message_at = now
    thread.save(update_fields=["last_message_at"])
    if not from_staff:
        _keep_read(thread, author, previous, now)
    enqueue_outbox_event("thread.message_posted", {"thread_id": str(thread.pk), "message_id": str(message.pk)})
    record_child_change(
        "thread.post", "message_thread", thread, beneficiary, author, decision, message_id=str(message.pk)
    )
    return message


def _keep_read(thread: MessageThread, author: AppUser, previous: datetime | None, now: datetime) -> None:
    """A graduate's own message is not news to them, unless they have yet to read an earlier one."""
    state = _inbox_state(thread, author)
    if previous is None or state.has_read(previous):
        state.read_at = now
        state.save()


def _inbox_state(thread: MessageThread, user: AppUser) -> ThreadInboxState:
    state = ThreadInboxState.objects.filter(thread=thread, user=user).first()
    return state or ThreadInboxState(thread=thread, user=user)


def _open(beneficiary: Beneficiary, author: AppUser, subject: str, now: datetime) -> MessageThread:
    return MessageThread.objects.create(
        beneficiary=beneficiary, subject=subject.strip(), created_by=author, created_at=now, last_message_at=now
    )


# Staff


def list_threads(
    actor: AppUser,
    *,
    beneficiary_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> CursorPage[MessageThread]:
    now = now or timezone.now()
    with acting_as(actor):
        rows = _staff_threads(actor, now)
        if beneficiary_id is not None:
            subject = read_subject(actor, Action.THREAD_VIEW, beneficiary_id, now)
            rows = rows.filter(beneficiary_id__in=lineage(subject))
        return cursor_page(rows, _THREADS, cursor=cursor, limit=limit)


def _staff_threads(actor: AppUser, now: datetime) -> QuerySet[MessageThread]:
    reach = reach_for(actor, Action.THREAD_VIEW, now)
    return MessageThread.objects.filter(
        reach.filter("beneficiary__school_id"), not_about(actor, "beneficiary")
    ).select_related("beneficiary", "beneficiary__merged_into")


def _staff_thread(actor: AppUser, thread_id: uuid.UUID, now: datetime) -> MessageThread:
    thread = _staff_threads(actor, now).filter(pk=thread_id).first()
    if thread is None:
        raise NotFoundError(NOT_FOUND)
    authorize_on(actor, Action.THREAD_VIEW, thread.beneficiary, now)
    return thread


def read_thread(
    actor: AppUser,
    thread_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> tuple[MessageThread, CursorPage[ThreadMessage]]:
    with acting_as(actor):
        thread = _staff_thread(actor, thread_id, now or timezone.now())
        return thread, _messages(thread, cursor, limit)


def get_thread(actor: AppUser, thread_id: uuid.UUID, *, now: datetime | None = None) -> MessageThread:
    with acting_as(actor):
        return _staff_thread(actor, thread_id, now or timezone.now())


def get_message(
    actor: AppUser, thread_id: uuid.UUID, message_id: uuid.UUID, *, now: datetime | None = None
) -> ThreadMessage:
    with acting_as(actor):
        return _one_message(_staff_thread(actor, thread_id, now or timezone.now()), message_id)


def _one_message(thread: MessageThread, message_id: uuid.UUID) -> ThreadMessage:
    message = thread.messages.filter(pk=message_id).first()
    if message is None:
        raise NotFoundError("Message not found.")
    attach_accounts([message], "author")
    _reveal([message])
    return message


def _messages(thread: MessageThread, cursor: str | None, limit: int) -> CursorPage[ThreadMessage]:
    page = cursor_page(thread.messages.all(), _MESSAGES, cursor=cursor, limit=limit)
    attach_accounts(page.items, "author")
    _reveal(page.items)
    return page


def _reveal(messages: Iterable[ThreadMessage]) -> None:
    reveal(messages, "body", subject="sealed_for")


def open_thread(
    actor: AppUser, beneficiary_id: uuid.UUID, subject: str, body: str, *, now: datetime | None = None
) -> MessageThread:
    now = now or timezone.now()
    with acting_as(actor):
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_CONTACT, beneficiary_id, now)
        beneficiary.require_active()
        thread = _open(beneficiary, actor, subject, now)
        _write(thread, beneficiary, actor, body, decision, now, from_staff=True)
    return thread


def reply_as_staff(actor: AppUser, thread_id: uuid.UUID, body: str, *, now: datetime | None = None) -> ThreadMessage:
    now = now or timezone.now()
    with acting_as(actor):
        found = _staff_thread(actor, thread_id, now)
        beneficiary, decision = lock_beneficiary(actor, Action.BENEFICIARY_CONTACT, found.beneficiary_id, now)
        beneficiary.require_active()
        thread = beneficiary.message_threads.filter(pk=thread_id).first()
        if thread is None:
            raise ConflictError("This conversation moved to another record. Reload it and try again.")
        return _write(thread, beneficiary, actor, body, decision, now, from_staff=True)


# The graduate


def list_own_threads(
    actor: AppUser, *, archived: bool = False, cursor: str | None = None, limit: int = 50, now: datetime | None = None
) -> tuple[CursorPage[MessageThread], dict[uuid.UUID, ThreadInboxState]]:
    """The graduate's conversations with, for each, what they have read."""
    with acting_as(actor):
        own = own_beneficiary(actor, Action.PORTAL_MESSAGE_MANAGE, now or timezone.now())
        filed = ThreadInboxState.objects.filter(user=actor, archived_at__isnull=False).values("thread_id")
        rows = own.message_threads.all()
        rows = rows.filter(pk__in=filed) if archived else rows.exclude(pk__in=filed)
        page = cursor_page(rows, _THREADS, cursor=cursor, limit=limit)
        states = ThreadInboxState.objects.filter(user=actor, thread__in=page.items)
        return page, {state.thread_id: state for state in states}


def _own_thread(own: Beneficiary, thread_id: uuid.UUID) -> MessageThread:
    thread = own.message_threads.filter(pk=thread_id).first()
    if thread is None:
        raise NotFoundError(NOT_FOUND)
    return thread


def read_own_thread(
    actor: AppUser,
    thread_id: uuid.UUID,
    *,
    cursor: str | None = None,
    limit: int = 50,
    now: datetime | None = None,
) -> tuple[MessageThread, CursorPage[ThreadMessage]]:
    with acting_as(actor):
        thread = _own_thread(own_beneficiary(actor, Action.PORTAL_MESSAGE_MANAGE, now or timezone.now()), thread_id)
        return thread, _messages(thread, cursor, limit)


def get_own_thread(
    actor: AppUser, thread_id: uuid.UUID, *, now: datetime | None = None
) -> tuple[MessageThread, ThreadInboxState]:
    """One of the graduate's conversations and what they have read of it."""
    with acting_as(actor):
        thread = _own_thread(own_beneficiary(actor, Action.PORTAL_MESSAGE_MANAGE, now or timezone.now()), thread_id)
        return thread, _inbox_state(thread, actor)


def get_own_message(
    actor: AppUser, thread_id: uuid.UUID, message_id: uuid.UUID, *, now: datetime | None = None
) -> ThreadMessage:
    with acting_as(actor):
        own = own_beneficiary(actor, Action.PORTAL_MESSAGE_MANAGE, now or timezone.now())
        return _one_message(_own_thread(own, thread_id), message_id)


def open_own_thread(
    actor: AppUser, subject: str, body: str, *, now: datetime | None = None
) -> tuple[MessageThread, ThreadInboxState]:
    now = now or timezone.now()
    with acting_as(actor):
        own, decision = lock_own_beneficiary(actor, Action.PORTAL_MESSAGE_MANAGE, now)
        thread = _open(own, actor, subject, now)
        _write(thread, own, actor, body, decision, now, from_staff=False)
        return thread, _inbox_state(thread, actor)


def post_in_own_thread(
    actor: AppUser, thread_id: uuid.UUID, body: str, *, now: datetime | None = None
) -> ThreadMessage:
    now = now or timezone.now()
    with acting_as(actor):
        own, decision = lock_own_beneficiary(actor, Action.PORTAL_MESSAGE_MANAGE, now)
        return _write(_own_thread(own, thread_id), own, actor, body, decision, now, from_staff=False)


class InboxChanges(TypedDict, total=False):
    """Only the fields present change."""

    # The newest message the graduate has seen, so one that arrives meanwhile stays unread. None: read nothing.
    last_read_message_id: uuid.UUID | None
    archived: bool


def set_inbox_state(
    actor: AppUser, thread_id: uuid.UUID, changes: InboxChanges, *, now: datetime | None = None
) -> ThreadInboxState:
    """Record what the graduate has read of their own conversation, or file it away."""
    now = now or timezone.now()
    with acting_as(actor):
        own, _ = lock_own_beneficiary(actor, Action.PORTAL_MESSAGE_MANAGE, now)
        thread = _own_thread(own, thread_id)
        state = _inbox_state(thread, actor)
        if "last_read_message_id" in changes:
            state.read_at = _date_of(thread, changes["last_read_message_id"])
        if "archived" in changes:
            state.archived_at = now if changes["archived"] else None
        state.save()
    return state


def _date_of(thread: MessageThread, message_id: uuid.UUID | None) -> datetime | None:
    if message_id is None:
        return None
    message = thread.messages.filter(pk=message_id).first()
    if message is None:
        raise ValidationError("That message is not part of this conversation.")
    return message.created_at


def move_threads(source: Beneficiary, target: Beneficiary) -> list[uuid.UUID]:
    return move(MessageThread.objects.filter(beneficiary=source), target)
