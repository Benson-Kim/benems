"""Days in the words people read."""

from __future__ import annotations

from datetime import date


def day_text(day: date) -> str:
    """The way the pages write a day, so a refusal and the form it is about name the same day alike."""
    return f"{day:%d %b %Y}"
