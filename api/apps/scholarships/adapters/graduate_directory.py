"""Finds graduates in the scope registry: a graduate is a registered scope of kind GRADUATE.

The registry opens only to the system, so each lookup runs in its own system block and returns snapshots. The
registry holds no enrollments, so this directory knows none.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping

from apps.identity.domain.roles import ScopeType
from apps.identity.models import ScopeNode
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.domain.ports import EnrollmentSnapshot, GraduateDirectoryPort, GraduateSnapshot


def _snapshot(node: ScopeNode) -> GraduateSnapshot:
    return GraduateSnapshot(graduate_id=node.pk, display_name=node.name)


class ScopeGraduateDirectory:
    def get(self, graduate_id: uuid.UUID) -> GraduateSnapshot | None:
        return self.get_many([graduate_id]).get(graduate_id)

    def get_many(self, graduate_ids: Iterable[uuid.UUID]) -> Mapping[uuid.UUID, GraduateSnapshot]:
        wanted = set(graduate_ids)
        if not wanted:
            return {}
        with rls_transaction(SYSTEM_CONTEXT):
            nodes = ScopeNode.objects.filter(kind=ScopeType.GRADUATE.value, pk__in=wanted)
            return {node.pk: _snapshot(node) for node in nodes}

    def search(self, text: str, limit: int) -> frozenset[uuid.UUID]:
        with rls_transaction(SYSTEM_CONTEXT):
            nodes = ScopeNode.objects.filter(kind=ScopeType.GRADUATE.value, name__icontains=text)
            return frozenset(nodes.order_by("name", "pk").values_list("pk", flat=True)[:limit])

    def get_enrollment(self, enrollment_id: uuid.UUID) -> EnrollmentSnapshot | None:
        return None


_directory: GraduateDirectoryPort | None = None


def register_graduate_directory(directory: GraduateDirectoryPort) -> GraduateDirectoryPort | None:
    """Install ``directory`` and return the one it replaced."""
    global _directory
    previous, _directory = _directory, directory
    return previous


def graduate_directory() -> GraduateDirectoryPort:
    if _directory is None:
        raise RuntimeError("No graduate directory is registered.")
    return _directory
