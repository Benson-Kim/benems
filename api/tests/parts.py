"""Which test files one machine runs when the server tests are shared out over several."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

# It takes as long as many other files together, so the first part holds nothing else.
ALONE = "tests/test_scope_migrations.py"


@dataclass(frozen=True)
class Part:
    number: int
    of: int

    @classmethod
    def read(cls, text: str) -> Part:
        number, slash, of = text.partition("/")
        if not (slash and number.isdecimal() and of.isdecimal() and 1 <= int(number) <= int(of)):
            raise ValueError(f"A part is written as 2/5, not as {text!r}.")
        return cls(int(number), int(of))

    def files(self, every: Collection[str]) -> set[str]:
        """Needs the files of a whole run: each part works out its own share from the same list."""
        if self.of == 1:
            return set(every)
        if self.number == 1:
            return {ALONE} & set(every)
        return set(sorted(set(every) - {ALONE})[self.number - 2 :: self.of - 1])
