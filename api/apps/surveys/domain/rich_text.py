"""Formatted text as a small document: paragraphs, headings and lists, each made of runs of words.

It holds no markup, so there is nothing to clean: whatever is not one of these parts does not load. The browser keeps
the same rules, and ``fixtures/rich_text_vectors.json`` holds both to them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import Literal

from apps.platform.domain.errors import ValidationError
from apps.surveys.domain import limits
from apps.surveys.domain.text import composed

# No sign-in name before the host, which can make one site look like another. No braces, since links take no figures.
# The letters are written out, because ignoring case would also take look-alikes such as U+017F.
_LINK = re.compile(
    r"""[Hh][Tt][Tt][Pp][Ss]?://[^\s/?#@<>"{}\\]+([/?#][^\s<>"{}\\]*)?"""
    r"""|[Mm][Aa][Ii][Ll][Tt][Oo]:[^\s@<>"{}\\]+@[^\s@<>"{}\\]+"""
)


def is_allowed_link(address: str) -> bool:
    return len(address) <= limits.MAX_LINK and _LINK.fullmatch(address) is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class TextRun:
    """Words that look alike. A line feed is a line break."""

    text: str
    bold: bool = False
    italic: bool = False
    # A web or email address, or empty.
    link: str = ""

    def __post_init__(self) -> None:
        if not self.text:
            raise ValidationError("A run of text has at least one character.")
        object.__setattr__(self, "text", composed(self.text))
        object.__setattr__(self, "link", composed(self.link))
        if self.link and not is_allowed_link(self.link):
            raise ValidationError("Link to a web address that starts with https:// or http://, or to an email address.")


type Runs = tuple[TextRun, ...]


def text_of(runs: Runs) -> str:
    return "".join(run.text for run in runs)


@dataclass(frozen=True, slots=True, kw_only=True)
class TextParagraph:
    kind: Literal["paragraph"] = "paragraph"
    runs: Runs = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class TextHeading:
    """Level 1 is left to the page that shows the text."""

    kind: Literal["heading"] = "heading"
    level: Literal[2, 3] = 2
    runs: Runs = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class TextListItem:
    runs: Runs = ()
    lists: tuple[TextList, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class TextList:
    kind: Literal["list"] = "list"
    ordered: bool = False
    # The first number of an ordered list.
    start: int = 1
    items: tuple[TextListItem, ...]

    def __post_init__(self) -> None:
        if not self.items:
            raise ValidationError("A list has at least one item.")
        if not 1 <= self.start <= limits.MAX_LIST_START:
            raise ValidationError(f"A list starts at a number from 1 to {limits.MAX_LIST_START}.")
        if self.depth() > limits.MAX_LIST_DEPTH:
            raise ValidationError(f"Lists go at most {limits.MAX_LIST_DEPTH} levels deep.")

    def depth(self) -> int:
        return 1 + max((inner.depth() for item in self.items for inner in item.lists), default=0)


type TextBlock = TextParagraph | TextHeading | TextList


def _lines(block: TextBlock) -> Iterator[Runs]:
    if not isinstance(block, TextList):
        yield block.runs
        return
    for item in block.items:
        yield item.runs
        for inner in item.lists:
            yield from _lines(inner)


def _rewritten_list(block: TextList, write: Callable[[Runs], Runs]) -> TextList:
    items = tuple(
        TextListItem(runs=write(item.runs), lists=tuple(_rewritten_list(inner, write) for inner in item.lists))
        for item in block.items
    )
    return replace(block, items=items)


def _rewritten(block: TextBlock, write: Callable[[Runs], Runs]) -> TextBlock:
    if isinstance(block, TextList):
        return _rewritten_list(block, write)
    return replace(block, runs=write(block.runs))


@dataclass(frozen=True, slots=True, kw_only=True)
class RichText:
    blocks: tuple[TextBlock, ...] = ()

    def __post_init__(self) -> None:
        lines = [runs for block in self.blocks for runs in _lines(block)]
        if len(lines) > limits.MAX_TEXT_LINES:
            raise ValidationError(f"Formatted text has at most {limits.MAX_TEXT_LINES} paragraphs and list items.")
        if sum(1 for runs in lines for run in runs if run.link) > limits.MAX_LINKED_RUNS:
            raise ValidationError(f"Formatted text has at most {limits.MAX_LINKED_RUNS} links.")

    @property
    def lines(self) -> list[str]:
        """The words of each paragraph, heading and list item, in reading order."""
        return [text_of(runs) for block in self.blocks for runs in _lines(block)]

    def rewritten(self, write: Callable[[Runs], Runs]) -> RichText:
        """The same document with the words of each line passed through ``write``."""
        return replace(self, blocks=tuple(_rewritten(block, write) for block in self.blocks))
