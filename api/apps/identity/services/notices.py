"""The mails about accounts that go out from the queue."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import quote
from uuid import UUID

from allauth.account.forms import default_token_generator
from allauth.account.utils import user_pk_to_url_str
from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string

from apps.identity.models import AppUser, Invitation
from apps.identity.services.invitations import invitation_link
from apps.platform.models import SEALED_OUTBOX_FIELD, OutboxMessage
from apps.platform.services.crypto import KeyRing, unseal
from apps.platform.services.notices import register_notice
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction

INVITATION_ISSUED = "identity.invitation_issued"
PASSWORD_RESET_REQUIRED = "identity.password_reset_required"  # noqa: S105 (event name)
# After this the person has been told another way, or has asked for a link from the sign-in page.
PASSWORD_NOTICE_AGE = timedelta(days=1)


class EmailState(StrEnum):
    WAITING = "waiting"
    SENT = "sent"
    NOT_SENT = "not_sent"
    UNKNOWN = "unknown"


_STATES = {
    OutboxMessage.Status.PENDING: EmailState.WAITING,
    OutboxMessage.Status.SENT: EmailState.SENT,
    OutboxMessage.Status.FAILED: EmailState.NOT_SENT,
    OutboxMessage.Status.CLOSED: EmailState.NOT_SENT,
    OutboxMessage.Status.UNKNOWN: EmailState.UNKNOWN,
}


def _mail(name: str, to: str, context: Mapping[str, Any]) -> EmailMessage:
    subject = render_to_string(f"notices/{name}_subject.txt", dict(context)).strip()
    return EmailMessage(subject=subject, body=render_to_string(f"notices/{name}_message.txt", dict(context)), to=[to])


def _invitation(payload: Mapping[str, Any], now: datetime) -> EmailMessage | None:
    invitation = Invitation.objects.filter(pk=payload["invitation_id"]).first()
    if invitation is None or invitation.consumed_at or invitation.revoked_at or invitation.expires_at <= now:
        return None
    token = unseal(payload[SEALED_OUTBOX_FIELD], KeyRing.OUTBOX)
    context = {"link": invitation_link(settings.PUBLIC_ORIGIN, token), "expires_at": invitation.expires_at}
    return _mail("invitation", invitation.email, context)


def _password_link(user: AppUser) -> str:
    key = f"{user_pk_to_url_str(user)}-{default_token_generator.make_token(user)}"
    path = str(settings.HEADLESS_FRONTEND_URLS["account_reset_password_from_key"])
    return str(settings.PUBLIC_ORIGIN) + path.format(key=quote(key, safe=""))


def _password(payload: Mapping[str, Any], now: datetime) -> EmailMessage | None:
    user = AppUser.objects.filter(pk=payload["user_id"]).first()
    if user is None or user.access_refusal() is not None or user.has_usable_password():
        return None
    context = {"link": _password_link(user), "valid_minutes": settings.PASSWORD_RESET_TIMEOUT // 60}
    return _mail("password_required", user.email, context)


def register() -> None:
    register_notice(INVITATION_ISSUED, _invitation)
    register_notice(PASSWORD_RESET_REQUIRED, _password, lifetime=PASSWORD_NOTICE_AGE)


def invitation_email_states(invitation_ids: Iterable[UUID]) -> dict[UUID, EmailState]:
    """Leaves out an invitation whose notice is no longer kept."""
    wanted = [str(one) for one in invitation_ids]
    with rls_transaction(SYSTEM_CONTEXT):
        rows = OutboxMessage.objects.filter(
            event_type=INVITATION_ISSUED, payload__invitation_id__in=wanted
        ).values_list("payload__invitation_id", "status")
        return {UUID(invitation_id): _STATES[OutboxMessage.Status(status)] for invitation_id, status in rows}
