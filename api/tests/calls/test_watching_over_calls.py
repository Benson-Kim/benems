"""The watch itself: ending pauses in time never waits for the media server, and silence tells that it hangs."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime

import pytest

from apps.calls.services import media_server, watching


@pytest.fixture
def passes(monkeypatch: pytest.MonkeyPatch) -> dict[str, Callable[[], object]]:
    """What each part of the watch does, in place of asking the database and the media server."""
    does: dict[str, Callable[[], object]] = dict.fromkeys(("pauses", "checks"), lambda: None)
    monkeypatch.setattr(watching, "end_overdue_pauses", lambda now: does["pauses"]())
    monkeypatch.setattr(watching, "check_calls", lambda now: does["checks"]())
    monkeypatch.setattr(watching, "settle_expired_access", lambda since, now: 0)
    monkeypatch.setattr(watching, "close_left_rooms", lambda: 0)
    monkeypatch.setattr(watching, "close_old_connections", lambda: None)
    monkeypatch.setattr(media_server, "is_set_up", lambda: True)
    monkeypatch.setattr(watching, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(watching, "ROUND_SECONDS", 0.05)
    return does


def _watch_for(seconds: float) -> None:
    stop = threading.Event()
    threading.Timer(seconds, stop.set).start()
    watching.watch_until(stop)


def test_pauses_end_in_time_while_the_media_server_keeps_a_check_waiting(
    passes: dict[str, Callable[[], object]],
) -> None:
    ended: list[float] = []
    passes["pauses"] = lambda: ended.append(time.monotonic())
    passes["checks"] = lambda: time.sleep(0.4)
    _watch_for(0.3)
    assert len(ended) > 5


def test_a_pass_that_fails_is_reported_and_the_next_one_comes(
    passes: dict[str, Callable[[], object]], caplog: pytest.LogCaptureFixture
) -> None:
    tries: list[datetime] = []

    def fail() -> None:
        tries.append(datetime.now().astimezone())
        raise RuntimeError("no database")

    passes["pauses"] = fail
    _watch_for(0.2)
    assert len(tries) > 2
    assert "call_watch_failed" in {getattr(record, "event", "") for record in caplog.records}


@pytest.mark.parametrize(("hangs", "is_well"), [(False, True), (True, False)])
def test_it_says_that_it_is_well_only_while_pauses_are_ended(
    hangs: bool,
    is_well: bool,
    passes: dict[str, Callable[[], object]],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(watching, "_STUCK_SECONDS", 0.1)
    monkeypatch.setattr(watching, "REPORT_SECONDS", 0.05)
    if hangs:
        passes["pauses"] = lambda: time.sleep(0.6)
    _watch_for(0.5)
    late = [record for record in caplog.records if getattr(record, "event", "") == "call_watch_alive"]
    # The first pass counts as in time until it has taken too long
    assert (len(late) > 3) is is_well
