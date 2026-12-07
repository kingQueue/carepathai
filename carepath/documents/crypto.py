from __future__ import annotations

import base64
import hashlib
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _encryption_key() -> bytes:
    configured = settings.DISCHARGE_DOCUMENT_KEK_B64.strip()
    if configured:
        try:
            key = base64.b64decode(configured, validate=True)
        except ValueError as exc:
            raise ImproperlyConfigured(
                "DISCHARGE_DOCUMENT_KEK_B64 must be valid base64."
            ) from exc
        if len(key) != 32:
            raise ImproperlyConfigured(
                "DISCHARGE_DOCUMENT_KEK_B64 must decode to exactly 32 bytes."
            )
        return key
    if not settings.DEBUG:
        raise ImproperlyConfigured(
            "DISCHARGE_DOCUMENT_KEK_B64 is required outside local DEBUG mode."
        )
    return hashlib.sha256(
        f"carepath-local-document-key:{settings.SECRET_KEY}".encode()
    ).digest()


def canonical_json(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def payload_digest(payload: dict) -> str:
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def associated_data(*, workflow_id: str, patient_id: str, key_version: str) -> bytes:
    return f"carepath:discharge:{workflow_id}:{patient_id}:{key_version}".encode()


def encrypt_payload(payload: dict, *, aad: bytes) -> tuple[bytes, bytes]:
    nonce = os.urandom(12)
    ciphertext = AESGCM(_encryption_key()).encrypt(nonce, canonical_json(payload), aad)
    return nonce, ciphertext


def decrypt_payload(*, nonce: bytes, ciphertext: bytes, aad: bytes) -> dict:
    plaintext = AESGCM(_encryption_key()).decrypt(nonce, ciphertext, aad)
    return json.loads(plaintext.decode("utf-8"))
