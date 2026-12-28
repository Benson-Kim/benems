from __future__ import annotations

import logging
from functools import partial

import pytest
from django.db import transaction
from django.test import TestCase

from apps.platform.services import live_signals
from apps.platform.services.after_commit import after_commit
from apps.platform.services.live_signals import Signal

pytestmark = pytest.mark.django_db


def _fail(*_: object) -> None:
    raise OSError("The other server is down.")


def test_a_step_that_fails_is_logged_and_the_next_one_runs(caplog: pytest.LogCaptureFixture) -> None:
    done: list[str] = []
    with caplog.at_level(logging.ERROR), TestCase.captureOnCommitCallbacks(execute=True), transaction.atomic():
        after_commit(_fail)
        after_commit(partial(_fail, "a private value"))
        after_commit(done.append, "next")
        assert done == []
    assert done == ["next"]
    assert [record.__dict__["step"] for record in caplog.records] == ["_fail", "partial"]


def test_nothing_runs_for_work_that_was_undone() -> None:
    done: list[str] = []

    def undo() -> None:
        with transaction.atomic():
            after_commit(done.append, "never")
            raise LookupError

    with TestCase.captureOnCommitCallbacks(execute=True), pytest.raises(LookupError):
        undo()
    assert done == []


def test_a_reaction_that_fails_keeps_no_other_from_the_news(monkeypatch: pytest.MonkeyPatch) -> None:
    heard: list[object] = []
    # As an app registers it, with something bound to it already
    reactions = {Signal.ACCESS_CHANGED: [partial(_fail, "bound"), heard.append]}
    monkeypatch.setattr(live_signals, "_reactions", reactions)
    with TestCase.captureOnCommitCallbacks(execute=True), transaction.atomic():
        live_signals.announce(Signal.ACCESS_CHANGED, {"user_id": "one"})
    assert heard == [{"user_id": "one"}]
