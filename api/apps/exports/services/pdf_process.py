"""Entry point of the process that draws a PDF: the text arrives on standard input, the file leaves on
standard output, and nothing is written to disk."""

from __future__ import annotations

import json
import sys

from apps.filestore.limits import apply_limits

CPU_SECONDS = 90


def main() -> int:
    apply_limits(cpu_seconds=CPU_SECONDS)
    from apps.exports.services.pdf import draw

    sys.stdout.buffer.write(draw(**json.load(sys.stdin.buffer)))
    return 0
