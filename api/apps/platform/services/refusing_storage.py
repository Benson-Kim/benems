"""The default file storage where files have no default place."""

from __future__ import annotations

from typing import Any, NoReturn

from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import Storage


class RefusingStorage(Storage):
    """Fails at the first use, instead of losing a file that was written to a disk nobody keeps."""

    def _refuse(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise ImproperlyConfigured("There is no default file storage. Name the store this file belongs in.")

    _open = _save = delete = exists = listdir = path = size = url = _refuse
