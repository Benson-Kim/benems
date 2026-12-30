"""Days in the words people read."""

from __future__ import annotations

from datetime import date

# Named here because a server set to another language would name them otherwise, and the pages write "Sept"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sept", "Oct", "Nov", "Dec")


def day_text(day: date) -> str:
    """The way the pages write a day, so a refusal and the form it is about name the same day alike."""
    return f"{day:%d} {MONTHS[day.month - 1]} {day.year}"
