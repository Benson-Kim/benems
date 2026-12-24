"""ECDSA P-256 signatures over audit manifests. The private key never leaves the key service."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from typing import Any, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from apps.detection.domain.audit_batch import Verify
from apps.platform.services.aws import aws_client


class ManifestSigner(Protocol):
    @property
    def key_id(self) -> str: ...

    def sign(self, message: bytes) -> bytes:
        """A DER-encoded ECDSA signature over the SHA-256 digest of ``message``."""
        ...


class KeyServiceSigner:
    def __init__(self, key_id: str, client: Any | None = None) -> None:
        self._key_id = key_id
        self._client = client if client is not None else aws_client("kms")

    @property
    def key_id(self) -> str:
        return self._key_id

    def sign(self, message: bytes) -> bytes:
        response = self._client.sign(
            KeyId=self._key_id,
            Message=hashlib.sha256(message).digest(),
            MessageType="DIGEST",
            SigningAlgorithm="ECDSA_SHA_256",
        )
        signature: bytes = response["Signature"]
        return signature


def verifier(public_key_pems: Iterable[bytes]) -> Verify:
    """Accepts a signature from any of the given keys, so batches signed before a key change still verify."""
    keys: list[ec.EllipticCurvePublicKey] = []
    for pem in public_key_pems:
        key = serialization.load_pem_public_key(pem)
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError("The public key must be an ECDSA P-256 key.")
        keys.append(key)
    if not keys:
        raise ValueError("At least one public key is required.")

    def verify(signature: bytes, message: bytes) -> bool:
        for key in keys:
            try:
                key.verify(signature, message, ec.ECDSA(hashes.SHA256()))
            except InvalidSignature:
                continue
            return True
        return False

    return verify
