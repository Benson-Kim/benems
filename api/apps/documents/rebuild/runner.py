"""Runs the rebuild in a separate process, because the parsers that open hostile files may have flaws."""

from __future__ import annotations

import json
from pathlib import Path

from apps.documents.domain.kinds import FileKind, FileRefusedError, Refusal
from apps.filestore.limited_process import ProcessFailedError, run_limited

TIMEOUT_SECONDS = 60


class RebuildFailedError(Exception):
    """The process crashed, ran out of time or broke a limit; the file itself may still be sound."""


def rebuild(source: Path, target: Path, kind: FileKind, *, timeout: float = TIMEOUT_SECONDS) -> None:
    """Write a safe copy of ``source`` to ``target``, or raise FileRefusedError."""
    try:
        answer = run_limited(
            "apps.documents.rebuild.child",
            kind.value,
            str(source),
            str(target),
            timeout=timeout,
            folder=target.parent,
        )
    except ProcessFailedError as failure:
        raise RebuildFailedError(f"The rebuild {failure}.") from None
    try:
        refusal = json.loads(answer)["refusal"]
    except (ValueError, KeyError, TypeError):
        raise RebuildFailedError("The rebuild gave no answer.") from None
    if refusal is not None:
        raise FileRefusedError(Refusal(refusal))
