"""Runs one function in a process of its own, for work that a hostile or huge input could make crash or grow.

The process gets no settings and no secrets, and is expected to call apply_limits() before anything else.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
_START = (
    "import sys; from importlib import import_module; sys.path.insert(0, sys.argv[1]);"
    "sys.exit(import_module(sys.argv[2]).main(*sys.argv[3:]))"
)
# Windows cannot start a process without these; nothing else, and no secret, is passed on.
_SYSTEM_VARIABLES = ("SYSTEMROOT", "WINDIR")


class ProcessFailedError(Exception):
    """The process crashed, ran out of time or broke a limit."""


def run_limited(module: str, *arguments: str, timeout: float, data: bytes = b"", folder: Path | None = None) -> bytes:
    """What ``module.main(*arguments)`` wrote to standard output, with ``data`` as its standard input."""
    environment = {name: os.environ[name] for name in _SYSTEM_VARIABLES if name in os.environ}
    command = [sys.executable, "-I", "-c", _START, str(_API_ROOT), module, *arguments]
    try:
        done = subprocess.run(  # noqa: S603 (fixed command; the arguments are the worker's own temporary files)
            command, env=environment, cwd=folder, input=data, capture_output=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        raise ProcessFailedError("ran out of time") from None
    if done.returncode != 0:
        raise ProcessFailedError(f"stopped with code {done.returncode}")
    return done.stdout
