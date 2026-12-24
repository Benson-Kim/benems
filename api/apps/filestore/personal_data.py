from __future__ import annotations

from apps.platform.services.personal_data import PersonalData, registry

registry.declare(PersonalData("filestore.DiscardedObject", keep={"key": "A random storage key"}))
