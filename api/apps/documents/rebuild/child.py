"""Entry point of the rebuild process. It starts with no settings, no secrets and hard limits, reads one
file, writes one file and reports a refusal on standard output."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from apps.documents.domain.kinds import FileKind, FileRefusedError, Refusal
from apps.filestore.limits import apply_limits


def main(kind_name: str, source: str, target: str) -> int:
    apply_limits()
    # Loaded after the limits, so the parsers never run without them.
    from apps.documents.rebuild.images import rebuild_image
    from apps.documents.rebuild.pdfs import rebuild_pdf

    kind = FileKind(kind_name)
    try:
        if kind is FileKind.PDF:
            rebuild_pdf(Path(source), Path(target))
        else:
            rebuild_image(Path(source), Path(target), kind)
    except FileRefusedError as refused:
        sys.stdout.write(json.dumps({"refusal": refused.refusal.value}))
    except MemoryError:
        # The limit is far above what an honest file needs, so trying again would end the same way.
        sys.stdout.write(json.dumps({"refusal": Refusal.TOO_COMPLEX.value}))
    else:
        sys.stdout.write(json.dumps({"refusal": None}))
    return 0
