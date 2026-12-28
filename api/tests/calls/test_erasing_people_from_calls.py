"""What stays of a call when someone in it is erased."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.calls.models import CallParticipant, CallSession
from apps.calls.services import calls
from apps.identity.models import AppUser
from apps.platform.services.personal_data import Subject, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.calls.support import FakeMediaServer, plain_call, protected_call

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("application_role", "one_transaction_for_several"),
]


def test_erasing_someone_clears_where_they_called_from(media: FakeMediaServer) -> None:
    call, one, two = plain_call(media)
    call.connect(one, two)
    with rls_transaction(SYSTEM_CONTEXT):
        registry.erase(Subject("user", two.user.pk))
        hashes = dict(CallParticipant.objects.values_list("user_id", "ip_hash"))
    assert hashes == {one.user.pk: "0" * 64, two.user.pk: ""}


def test_erasing_a_call_takes_its_topic(media: FakeMediaServer) -> None:
    call, one, _ = plain_call(media, topic="Weekly check")
    with rls_transaction(SYSTEM_CONTEXT):
        registry.erase(Subject("call_session", call.id))
        assert CallSession.objects.get().sealed_topic == ""
    assert calls.get_call(one.user, call.id, now=timezone.now()).topic == ""


@pytest.mark.usefixtures("calls_with_minors")
def test_erasing_a_graduate_takes_the_topics_of_calls_about_them(
    media: FakeMediaServer, pair: tuple[AppUser, AppUser]
) -> None:
    held = protected_call(media, pair, topic="How school is going")
    with rls_transaction(SYSTEM_CONTEXT):
        assert CallSession.objects.get(pk=held.call.id).sealed_topic != ""
        registry.erase(Subject("beneficiary", held.row.pk))
        assert CallSession.objects.get(pk=held.call.id).sealed_topic == ""


@pytest.mark.usefixtures("calls_with_minors")
def test_what_names_only_the_call_is_found_with_the_graduate(
    media: FakeMediaServer, pair: tuple[AppUser, AppUser]
) -> None:
    held = protected_call(media, pair)
    subject = registry.load_subject("beneficiary", held.row.pk)
    assert subject is not None
    assert held.call.id in subject.records
