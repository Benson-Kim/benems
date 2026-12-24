"""File names are shown to people and sent in headers, so they are cleaned once, when a document is registered."""

from __future__ import annotations

import re
import unicodedata

from apps.documents.domain.kinds import KIND_RULES, FileKind

MAX_NAME_LENGTH = 120
_UNSAFE = re.compile(r'[<>:"/\\|?*%;]+')
# Windows reserves these names whatever follows the first dot.
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", re.IGNORECASE)


def clean_stem(name: str, fallback: str = "document") -> str:
    """The name without folders, extension, hidden characters or characters that are special to file systems."""
    base = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    visible = "".join(" " if c.isspace() else c for c in base if c.isspace() or unicodedata.category(c)[0] != "C")
    stem = _UNSAFE.sub("-", visible.rsplit(".", 1)[0] if "." in visible.strip(". ") else visible)
    stem = " ".join(stem.split()).strip(". -")[:MAX_NAME_LENGTH].strip(". -")
    return fallback if not stem or _RESERVED.match(stem) else stem


def download_name(stem: str, kind: FileKind) -> str:
    """The extension always comes from the checked content, never from the uploaded name."""
    return f"{stem}{KIND_RULES[kind].extension}"
