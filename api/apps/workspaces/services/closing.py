"""What other modules settle before a committee closes, so nothing here has to know about them."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from apps.workspaces.models import CommitteeWorkspace
from apps.workspaces.services.locks import Caller

# Raises when the committee may not close yet. Returns what the trail of the closing should say was settled.
ClosingStep = Callable[[Caller, CommitteeWorkspace], Mapping[str, Any]]

_steps: dict[str, ClosingStep] = {}


def register_closing_step(name: str, step: ClosingStep) -> None:
    """``step`` is called with system rights, holding the committee."""
    _steps[name] = step


def settle_before_closing(caller: Caller, workspace: CommitteeWorkspace) -> dict[str, Any]:
    settled: dict[str, Any] = {}
    with caller.elevated():
        for _, step in sorted(_steps.items()):
            settled |= step(caller, workspace)
    return settled
