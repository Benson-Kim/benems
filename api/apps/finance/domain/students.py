"""Who may be named as the recipient of an allocation.

Student records live in another app. It installs the directory it backs with ``set_student_directory``; until
then no student can be named, so an allocation never points at a person nobody has checked.
"""

from __future__ import annotations

import uuid
from typing import Protocol


class StudentDirectory(Protocol):
    def can_receive_support(self, student_id: uuid.UUID) -> bool:
        """True for a student the programme supports by name. School children are supported through their
        school, so the directory answers False for them."""


class _NoStudents:
    def can_receive_support(self, student_id: uuid.UUID) -> bool:
        return False


_directory: StudentDirectory = _NoStudents()


def set_student_directory(directory: StudentDirectory | None) -> StudentDirectory:
    """Install ``directory`` (None restores the default) and return the one it replaced."""
    global _directory
    previous = _directory
    _directory = directory or _NoStudents()
    return previous


def student_directory() -> StudentDirectory:
    return _directory
