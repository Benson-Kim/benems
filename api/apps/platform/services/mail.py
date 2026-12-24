"""Sends mail through the provider's API. The production region has no SMTP service, and with the API the
server's own role is the credential, so there is no mail password to keep."""

from __future__ import annotations

from collections.abc import Sequence
from functools import cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.mail.backends.base import BaseEmailBackend
from django.core.mail.message import sanitize_address

# People wait on some of these sends, so both attempts together stay under 20 seconds. A second attempt can
# deliver a message twice, which does less harm than a sign-in link that never arrives.
_CONFIG = Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2, "mode": "standard"})


class MailNotSentError(RuntimeError):
    """The provider did not accept a message. Holds only its error code: its own text can name the recipient,
    and this error reaches the logs."""


@cache
def mail_client() -> Any:
    # A session of its own, because the library's shared one is not safe to use from several threads.
    return boto3.session.Session().client("sesv2", region_name=settings.AWS_REGION, config=_CONFIG)


def _reason(exc: Exception) -> str:
    if isinstance(exc, ClientError):
        return str(exc.response.get("Error", {}).get("Code", "Unknown"))
    return type(exc).__name__


class ApiEmailBackend(BaseEmailBackend):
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

        # Blind copies are named here only: the message headers leave them out.
        destination = {
            "ToAddresses": addresses(message.to),
            "CcAddresses": addresses(message.cc),
            "BccAddresses": addresses(message.bcc),
        }
        content = message.message().as_bytes(linesep="\r\n")
        try:
            mail_client().send_email(
                FromEmailAddress=sanitize_address(message.from_email, encoding),
                Destination=destination,
                Content={"Raw": {"Data": content}},
            )
        except (BotoCoreError, ClientError) as exc:
            raise MailNotSentError(f"The mail provider did not accept a message: {_reason(exc)}.") from None
