"""Where sealed values are stored. Each app that keeps some registers how to re-encrypt them, so retiring an
encryption key cannot leave one behind."""

from __future__ import annotations

from collections.abc import Callable

# Re-encrypts every value of one store under the newest key, in the caller's system transaction, and
# returns how many there were.
Reseal = Callable[[], int]

_stores: dict[str, Reseal] = {}


def register_sealed_store(name: str, reseal: Reseal) -> None:
    _stores[name] = reseal


def reseal_registered_stores() -> int:
    return sum(reseal() for reseal in _stores.values())
