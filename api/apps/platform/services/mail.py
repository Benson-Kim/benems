"""Sends mail through the provider's API. The production region has no SMTP service, and with the API the
server's own role is the credential, so there is no mail password to keep."""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum, auto
from functools import cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    CredentialRetrievalError,
    EndpointConnectionError,
    NoCredentialsError,
)
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.message import sanitize_address

# People wait on some of these sends, so both attempts together stay under 20 seconds. A second attempt can
# deliver a message twice, which does less harm than a sign-in link that never arrives.
_ATTEMPTS = 2


class Refusal(Enum):
    FOR_NOW = auto()
    FOR_GOOD = auto()
    # No answer came, so the message may have gone out.
    UNCLEAR = auto()


# About the message itself. Every other refusal is about the account or its pace, and passes.
_REFUSED_FOR_GOOD = frozenset({"MessageRejected", "BadRequestException"})
_NEVER_REACHED = (EndpointConnectionError, ConnectTimeoutError, NoCredentialsError, CredentialRetrievalError)


class MailNotSentError(RuntimeError):
    """The provider did not accept a message. Holds only its error code: its own text can name the recipient,
    and this error reaches the logs."""

    def __init__(self, message: str, refusal: Refusal = Refusal.UNCLEAR) -> None:
        super().__init__(message)
        self.refusal = refusal


def _client(attempts: int) -> Any:
    # A session of its own, because the library's shared one is not safe to use from several threads.
    config = Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": attempts, "mode": "standard"})
    return boto3.session.Session().client("sesv2", region_name=settings.AWS_REGION, config=config)


@cache
def mail_client() -> Any:
    return _client(_ATTEMPTS)


@cache
def single_attempt_client() -> Any:
    return _client(1)


def _reason(exc: Exception) -> str:
    if isinstance(exc, ClientError):
        return str(exc.response.get("Error", {}).get("Code", "Unknown"))
    return type(exc).__name__


def _refusal(exc: Exception) -> Refusal:
    if isinstance(exc, _NEVER_REACHED):
        return Refusal.FOR_NOW
    if not isinstance(exc, ClientError):
        return Refusal.UNCLEAR
    if _reason(exc) in _REFUSED_FOR_GOOD:
        return Refusal.FOR_GOOD
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 500)
    return Refusal.FOR_NOW if status < 500 else Refusal.UNCLEAR


class ApiEmailBackend(BaseEmailBackend):
    """``single_attempt`` is for mail that nobody waits for and that must not arrive twice."""

    def __init__(self, fail_silently: bool = False, *, single_attempt: bool = False, **kwargs: Any) -> None:
        super().__init__(fail_silently=fail_silently, **kwargs)
        self._single_attempt = single_attempt

    def send_messages(self, email_messages: Sequence[EmailMessage]) -> int:
        sent = 0
        for message in email_messages:
            if not message.recipients():
                continue
            try:
                self._send(message)
            except MailNotSentError:
                if not self.fail_silently:
                    raise
            else:
                sent += 1
        return sent

    def _send(self, message: EmailMessage) -> None:
        encoding = message.encoding or settings.DEFAULT_CHARSET

        def addresses(given: Sequence[str]) -> list[str]:
            return [sanitize_address(address, encoding) for address in given if address]

        try:
            sender = sanitize_address(message.from_email, encoding)
            # Blind copies are named here only: the message headers leave them out.
            destination = {
                "ToAddresses": addresses(message.to),
                "CcAddresses": addresses(message.cc),
                "BccAddresses": addresses(message.bcc),
            }
            content = message.message().as_bytes(linesep="\r\n")
        except ValueError:
            raise MailNotSentError("A message could not be written as mail.", Refusal.FOR_GOOD) from None
        try:
            client = single_attempt_client() if self._single_attempt else mail_client()
            client.send_email(
                FromEmailAddress=sender,
                Destination=destination,
                Content={"Raw": {"Data": content}},
            )
        except (BotoCoreError, ClientError) as exc:
            reason = f"The mail provider did not accept a message: {_reason(exc)}."
            raise MailNotSentError(reason, _refusal(exc)) from None
