"""AES-GCM encryption for LangGraph checkpoints (enabled in cloud by CHECKPOINT_ENCRYPTION_KEY_B64).

Checkpoints carry patient summaries, medication and allergy results and the clinician's request,
so cloud deployments encrypt them before they reach the checkpoint database. Local development
keeps the unencrypted default; previously written plaintext checkpoints remain readable."""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from langgraph.checkpoint.serde.base import CipherProtocol
from langgraph.checkpoint.serde.encrypted import EncryptedSerializer

CIPHER_NAME = "aesgcm"
NONCE_BYTES = 12


class AesGcmCipher(CipherProtocol):
    def __init__(self, key: bytes):
        if len(key) != 32:
            raise ValueError("Checkpoint encryption requires a 32-byte key.")
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: bytes) -> tuple[str, bytes]:
        nonce = os.urandom(NONCE_BYTES)
        return CIPHER_NAME, nonce + self._aead.encrypt(nonce, plaintext, CIPHER_NAME.encode())

    def decrypt(self, ciphername: str, ciphertext: bytes) -> bytes:
        if ciphername != CIPHER_NAME:
            raise ValueError(f"Unsupported checkpoint cipher {ciphername!r}.")
        nonce, body = ciphertext[:NONCE_BYTES], ciphertext[NONCE_BYTES:]
        return self._aead.decrypt(nonce, body, CIPHER_NAME.encode())


def checkpoint_serializer(key_b64: str) -> EncryptedSerializer | None:
    """The encrypting serializer for a configured key, or None to keep LangGraph's default."""
    key_b64 = (key_b64 or "").strip()
    if not key_b64:
        return None
    return EncryptedSerializer(AesGcmCipher(base64.b64decode(key_b64, validate=True)))
