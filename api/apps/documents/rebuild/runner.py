"""Runs the rebuild in a separate process, because the parsers that open hostile files may have flaws."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from apps.documents.domain.kinds import FileKind, FileRefusedError, Refusal

TIMEOUT_SECONDS = 60
_API_ROOT = Path(__file__).resolve().parents[3]
_START = (
    "import sys; sys.path.insert(0, sys.argv[1]);"
    "from apps.documents.rebuild.child import main; sys.exit(main(*sys.argv[2:]))"
)
# Windows cannot start a process without these; nothing else, and no secret, is passed on.
_SYSTEM_VARIABLES = ("SYSTEMROOT", "WINDIR")


class RebuildFailedError(Exception):
    """The process crashed, ran out of time or broke a limit; the file itself may still be sound."""


def rebuild(source: Path, target: Path, kind: FileKind, *, timeout: float = TIMEOUT_SECONDS) -> None:
    """Write a safe copy of ``source`` to ``target``, or raise FileRefusedError."""
    environment = {name: os.environ[name] for name in _SYSTEM_VARIABLES if name in os.environ}
    command = [sys.executable, "-I", "-c", _START, str(_API_ROOT), kind.value, str(source), str(target)]
    try:
        done = subprocess.run(  # noqa: S603 (fixed command; the paths are the worker's own temporary files)
            command, env=environment, cwd=target.parent, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        raise RebuildFailedError("The rebuild ran out of time.") from None
    if done.returncode != 0:
        raise RebuildFailedError(f"The rebuild stopped with code {done.returncode}.")
    try:
        refusal = json.loads(done.stdout)["refusal"]
    except (ValueError, KeyError, TypeError):
        raise RebuildFailedError("The rebuild gave no answer.") from None
    if refusal is not None:
        raise FileRefusedError(Refusal(refusal))
