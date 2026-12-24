"""Mail leaves through the provider's API, and a refused message never puts an address in the logs."""

from __future__ import annotations

from collections.abc import Iterator
from email import message_from_bytes, policy
from typing import Any

import pytest
from botocore.exceptions import EndpointConnectionError
from botocore.stub import ANY, Stubber
from django.core.mail import EmailMultiAlternatives, get_connection
from django.test import override_settings

from apps.platform.services.mail import MailNotSentError, mail_client

BACKEND = "apps.platform.services.mail.ApiEmailBackend"


@pytest.fixture
def provider() -> Iterator[Stubber]:
    mail_client.cache_clear()
    with override_settings(EMAIL_BACKEND=BACKEND, AWS_REGION="af-south-1"), Stubber(mail_client()) as stub:
        yield stub
        stub.assert_no_pending_responses()
    mail_client.cache_clear()


def _message(**changes: Any) -> EmailMultiAlternatives:
    fields = {"subject": "Réinitialiser", "body": "Open the link.", "from_email": "BeneMS <noreply@app.invalid>"}
    message = EmailMultiAlternatives(**{**fields, "to": ["person@example.invalid"], **changes})
    message.attach_alternative("<p>Open the link.</p>", "text/html")
    return message


@pytest.mark.usefixtures("provider")
def test_the_client_calls_the_configured_region_and_gives_up_in_time() -> None:
    client = mail_client()
    assert client.meta.endpoint_url == "https://email.af-south-1.amazonaws.com"
    config = client.meta.config
    attempts = config.retries["total_max_attempts"]
    assert attempts * (config.connect_timeout + config.read_timeout) < 20


def test_a_message_is_sent_whole_and_hides_blind_copies(provider: Stubber) -> None:
    sent: list[dict[str, Any]] = []
    events = provider.client.meta.events
    events.register("provide-client-params.sesv2.SendEmail", lambda params, **_: sent.append(params))
    destination = {
        "ToAddresses": ["person@example.invalid"],
        "CcAddresses": ["copy@example.invalid"],
        "BccAddresses": ["hidden@example.invalid"],
    }
    expected = {"FromEmailAddress": "BeneMS <noreply@app.invalid>", "Destination": destination, "Content": ANY}
    provider.add_response("send_email", {"MessageId": "1"}, expected)

    assert _message(cc=["copy@example.invalid"], bcc=["hidden@example.invalid"]).send() == 1

    raw = sent[0]["Content"]["Raw"]["Data"]
    parsed = message_from_bytes(raw, policy=policy.default)
    assert (parsed["Subject"], parsed["To"]) == ("Réinitialiser", "person@example.invalid")
    assert [part.get_content_type() for part in parsed.iter_parts()] == ["text/plain", "text/html"]
    assert b"hidden@" not in raw


@pytest.mark.parametrize("code", ["MessageRejected", "TooManyRequestsException", "SendingPausedException"])
def test_a_refusal_is_an_error_without_the_address(provider: Stubber, code: str) -> None:
    provider.add_client_error("send_email", code, "Address is not verified: person@example.invalid")
    with pytest.raises(MailNotSentError, match=code) as caught:
        _message().send()
    assert "person@" not in str(caught.value)
    assert caught.value.__suppress_context__


def test_an_unreachable_provider_is_an_error(provider: Stubber, monkeypatch: pytest.MonkeyPatch) -> None:
    def unreachable(**_: Any) -> None:
        raise EndpointConnectionError(endpoint_url="https://email.af-south-1.amazonaws.com")

    monkeypatch.setattr(provider.client, "send_email", unreachable)
    with pytest.raises(MailNotSentError, match="EndpointConnectionError"):
        _message().send()


def test_one_refused_message_does_not_stop_the_next_when_failing_silently(provider: Stubber) -> None:
    provider.add_client_error("send_email", "MessageRejected")
    provider.add_response("send_email", {"MessageId": "2"})
    assert get_connection(fail_silently=True).send_messages([_message(), _message()]) == 1


@pytest.mark.usefixtures("provider")
def test_a_message_to_nobody_is_not_sent() -> None:
    assert get_connection().send_messages([_message(to=[])]) == 0
