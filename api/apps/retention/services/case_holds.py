"""Keeps the holds of a case from the person the case is about, whatever they are cleared for.

A hold carries no trace of its case that could be read back, so the names it would have are worked out from the cases.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable

from apps.retention.hold_keys import SAFEGUARDING, hold_scope_key

CasesAbout = Callable[[uuid.UUID], Iterable[uuid.UUID]]
_sources: list[CasesAbout] = []


def register_cases(cases_about: CasesAbout) -> None:
    """``cases_about`` gives the cases that name a person as the one at fault. It is called with system rights."""
    _sources.append(cases_about)


def keys_hidden_from(user_id: uuid.UUID) -> set[str]:
    """Call with system rights."""
    return {hold_scope_key(SAFEGUARDING, str(case_id)) for source in _sources for case_id in source(user_id)}
