"""Malware scanning. No verdict means no publication: a scanner that is missing, slow or confused is an error."""

from __future__ import annotations

import re
import socket
import struct
from dataclasses import dataclass
from typing import BinaryIO, Protocol

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.filestore.storage import read_chunks

_TIMEOUT_SECONDS = 60
_MAX_REPLY_BYTES = 4096
_REPLY = re.compile(r"stream: (?:(?P<clean>OK)|(?P<signature>.+) FOUND)")
# Any file holding this text counts as infected for the development scanner.
MARKER = b"BENEMS-SAMPLE-THREAT"


class ScannerUnavailableError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ScanVerdict:
    signature: str = ""

    @property
    def is_clean(self) -> bool:
        return not self.signature


class MalwareScanner(Protocol):
    def scan(self, stream: BinaryIO) -> ScanVerdict: ...


class NetworkScanner:
    """Sends the file to a scanning daemon over its INSTREAM protocol: length-prefixed chunks, then a zero."""

    def __init__(self, host: str, port: int, timeout: float = _TIMEOUT_SECONDS) -> None:
        self._address = (host, port)
        self._timeout = timeout

    def scan(self, stream: BinaryIO) -> ScanVerdict:
        if not self._address[0]:
            raise ScannerUnavailableError("No scanner is configured.")
        try:
            with socket.create_connection(self._address, timeout=self._timeout) as connection:
                connection.sendall(b"zINSTREAM\0")
                for chunk in read_chunks(stream):
                    connection.sendall(struct.pack("!L", len(chunk)) + chunk)
                connection.sendall(struct.pack("!L", 0))
                reply = self._read_reply(connection)
        except OSError as exc:
            raise ScannerUnavailableError("The scanner did not answer.") from exc
        verdict = _REPLY.fullmatch(reply)
        if verdict is None:
            raise ScannerUnavailableError("The scanner gave no clear verdict.")
        return ScanVerdict(verdict["signature"] or "")

    @staticmethod
    def _read_reply(connection: socket.socket) -> str:
        reply = b""
        while b"\0" not in reply and len(reply) < _MAX_REPLY_BYTES:
            data = connection.recv(_MAX_REPLY_BYTES)
            if not data:
                break
            reply += data
        return reply.partition(b"\0")[0].decode("utf-8", "replace").strip()


class MarkerScanner:
    """Predictable verdicts for development and tests; refuses to work anywhere else."""

    def scan(self, stream: BinaryIO) -> ScanVerdict:
        if settings.ENVIRONMENT_NAME not in ("local", "test"):
            raise ScannerUnavailableError("The development scanner cannot be used here.")
        return ScanVerdict("Sample.Threat" if MARKER in stream.read() else "")


def malware_scanner() -> MalwareScanner:
    if settings.MALWARE_SCANNER == "network":
        return NetworkScanner(settings.MALWARE_SCANNER_HOST, settings.MALWARE_SCANNER_PORT)
    if settings.MALWARE_SCANNER == "marker":
        return MarkerScanner()
    raise ImproperlyConfigured("MALWARE_SCANNER must be 'network' or 'marker'.")
