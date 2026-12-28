from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from apps.calls.services.media_server import use_media_server
from apps.identity.models import AppUser
from tests.calls.support import FakeMediaServer
from tests.chat.test_reports import custodian


@pytest.fixture
def media(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMediaServer]:
    monkeypatch.setattr("apps.calls.services.media_server.RETRY_SECONDS", 0.01)
    server = FakeMediaServer()
    use_media_server(server)
    yield server
    use_media_server(None)


@pytest.fixture
def calls_with_minors(settings: Any) -> None:
    settings.ENABLE_CALLS_WITH_MINORS = True


@pytest.fixture
def pair() -> tuple[AppUser, AppUser]:
    return custodian("First custodian"), custodian("Second custodian")
