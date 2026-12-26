"""Files on this machine's disk, for development and tests."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from apps.filestore.storage import MeteredChunks, ObjectMissingError, StorageError, StoredObject, area_of


class LocalObjectStorage:
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def _path(self, key: str) -> Path:
        area_of(key)
        return self._root / key

    def put(self, key: str, chunks: Iterable[bytes], content_type: str) -> StoredObject:
        metered = MeteredChunks(key, chunks, content_type)
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{path.name}.{uuid.uuid4().hex}.part")
        try:
            with partial.open("xb") as target:
                for chunk in metered:
                    target.write(chunk)
            # A reader never sees a half-written object.
            os.replace(partial, path)
        except OSError as exc:
            raise StorageError("The object could not be stored.") from exc
        finally:
            partial.unlink(missing_ok=True)
        return metered.result()

    @contextmanager
    def open(self, key: str) -> Iterator[BinaryIO]:
        try:
            handle = self._path(key).open("rb")
        except FileNotFoundError:
            raise ObjectMissingError("The object does not exist.") from None
        except OSError as exc:
            raise StorageError("The object could not be read.") from exc
        with handle:
            yield handle

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError("The object could not be deleted.") from exc

    def undelete(self, key: str) -> bool:
        """This disk keeps no removed versions, so only a file that was never removed is there."""
        return self._path(key).exists()
