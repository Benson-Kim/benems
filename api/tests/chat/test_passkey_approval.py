"""A passkey's approval of a device, checked with real signatures."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from base64 import b64encode
from dataclasses import dataclass, field
from typing import Any

import pytest
from allauth.mfa.models import Authenticator
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2.cose import ES256
from fido2.utils import websafe_encode
from fido2.webauthn import Aaguid, AttestationObject, AttestedCredentialData, AuthenticatorData

from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.messaging.models import ChatDevice
from apps.messaging.services.chat.devices import enrolment_digest
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from tests.chat.support import Device
from tests.people import signed_in, staff

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz]
HOST = "testserver"
FLAG = AuthenticatorData.FLAG
CHECKED = FLAG.UP | FLAG.UV


def said_by_browser(kind: str, challenge: bytes, origin: str = f"https://{HOST}") -> bytes:
    said = {"type": kind, "challenge": websafe_encode(challenge), "origin": origin, "crossOrigin": False}
    return json.dumps(said).encode()


@dataclass
class Passkey:
    owner: AppUser
    credential_id: bytes = field(default_factory=lambda: os.urandom(16))
    key: ec.EllipticCurvePrivateKey = field(default_factory=lambda: ec.generate_private_key(ec.SECP256R1()))

    def register(self) -> None:
        public_key = ES256.from_cryptography_key(self.key.public_key())  # type: ignore[no-untyped-call]
        credential = AttestedCredentialData.create(Aaguid.NONE, self.credential_id, public_key)
        site = hashlib.sha256(HOST.encode()).digest()
        data = AuthenticatorData.create(site, CHECKED | FLAG.AT, 0, credential)
        made = {
            "id": websafe_encode(self.credential_id),
            "rawId": websafe_encode(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": websafe_encode(said_by_browser("webauthn.create", os.urandom(32))),
                "attestationObject": websafe_encode(AttestationObject.create("none", data, {})),
            },
            "clientExtensionResults": {},
        }
        with rls_transaction(SYSTEM_CONTEXT):
            Authenticator.objects.create(
                user=self.owner, type=Authenticator.Type.WEBAUTHN, data={"name": "Key", "credential": made}
            )

    def approve(self, digest: bytes, *, flags: AuthenticatorData.FLAG = CHECKED, **client: Any) -> dict[str, str]:
        data = bytes(AuthenticatorData.create(hashlib.sha256(HOST.encode()).digest(), flags, 1))
        said = said_by_browser("webauthn.get", digest, **client)
        signature = self.key.sign(data + hashlib.sha256(said).digest(), ec.ECDSA(hashes.SHA256()))
        parts = {
            "credential_id": self.credential_id,
            "signature": signature,
            "authenticator_data": data,
            "client_data": said,
        }
        return {name: b64encode(value).decode() for name, value in parts.items()}


@pytest.fixture
def administrator() -> AppUser:
    return staff(Role.SYSTEM_ADMIN)


def add(device: Device, passkey: dict[str, str]) -> int:
    body = {"id": str(device.id), "public_key": b64encode(device.public_key).decode(), "label": "", "passkey": passkey}
    return signed_in(device.user).post("/api/v1/chat/devices", body, content_type="application/json").status_code


def test_a_passkey_of_the_person_approves_exactly_this_device(administrator: AppUser) -> None:
    device, passkey = Device(administrator), Passkey(administrator)
    passkey.register()
    digest = enrolment_digest(administrator.pk, device.id, device.public_key)
    assert add(device, passkey.approve(digest)) == 201
    with rls_transaction(SYSTEM_CONTEXT):
        stored = ChatDevice.objects.get(pk=device.id)
        assert bytes(stored.passkey_credential_id or b"") == passkey.credential_id


@pytest.mark.parametrize(
    "what", ["another device", "another person", "unknown passkey", "forged", "not verified", "another site"]
)
def test_any_other_approval_is_refused(administrator: AppUser, what: str) -> None:
    device, passkey = Device(administrator), Passkey(administrator)
    passkey.register()
    digest = enrolment_digest(administrator.pk, device.id, device.public_key)
    stranger = Passkey(staff(Role.SYSTEM_ADMIN))
    stranger.register()
    approval = {
        "another device": lambda: passkey.approve(enrolment_digest(administrator.pk, uuid.uuid4(), device.public_key)),
        "another person": lambda: stranger.approve(digest),
        "unknown passkey": lambda: Passkey(administrator).approve(digest),
        "forged": lambda: Passkey(administrator, passkey.credential_id).approve(digest),
        "not verified": lambda: passkey.approve(digest, flags=FLAG.UP),
        "another site": lambda: passkey.approve(digest, origin="https://elsewhere.example"),
    }[what]()
    assert add(device, approval) == 400
    with rls_transaction(SYSTEM_CONTEXT):
        assert not ChatDevice.objects.filter(pk=device.id).exists()
