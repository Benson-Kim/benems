"""When a vote decides a motion."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class MotionCategory(StrEnum):
    GENERAL = "general"
    FINANCE = "finance"


class MotionStatus(StrEnum):
    OPEN = "open"
    ADOPTED = "adopted"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class Threshold(StrEnum):
    SIMPLE = "simple"
    TWO_THIRDS = "two_thirds"


class VoteChoice(StrEnum):
    FOR = "for"
    AGAINST = "against"
    ABSTAIN = "abstain"


@dataclass(frozen=True, slots=True)
class Tally:
    in_favour: int = 0
    against: int = 0
    abstained: int = 0

    @property
    def cast(self) -> int:
        return self.in_favour + self.against + self.abstained

    def has_quorum(self, quorum: int) -> bool:
        """Someone who abstains was present, so they count towards the quorum and not towards the majority."""
        return self.cast >= quorum

    def carries(self, threshold: Threshold) -> bool:
        if threshold is Threshold.TWO_THIRDS:
            return self.in_favour > 0 and self.in_favour >= 2 * self.against
        return self.in_favour > self.against
