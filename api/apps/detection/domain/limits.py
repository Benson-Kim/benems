"""How many distinct sensitive records one person may read before confirming their identity again."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import timedelta

DEFAULT_ROLE = "default"
WINDOWS: Mapping[str, timedelta] = {"hour": timedelta(hours=1), "day": timedelta(hours=24)}


@dataclass(frozen=True, slots=True)
class ReadLimits:
    hour: int
    day: int

    def for_window(self, window: str) -> int:
        return self.hour if window == "hour" else self.day


def limits_for(roles: Iterable[str], configured: Mapping[str, Mapping[str, int]]) -> ReadLimits:
    """The most generous limit among the person's live roles; roles without an entry use the default."""
    entries = [configured.get(role, configured[DEFAULT_ROLE]) for role in roles] or [configured[DEFAULT_ROLE]]
    return ReadLimits(hour=max(entry["hour"] for entry in entries), day=max(entry["day"] for entry in entries))
