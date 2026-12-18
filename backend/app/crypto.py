from __future__ import annotations

import base64
import hashlib
import os
from typing import Mapping

from Crypto.Cipher import AES
from Crypto.Random import get_random_bytes

from .errors import ConfigError, CryptoError

_PREFIX = "v1:"


def derive_key(raw_key: str) -> bytes:
    if not raw_key or len(raw_key.strip()) < 24 or raw_key.strip().startswith("replace-with"):
        raise ConfigError(
            "SIM_ENCRYPTION_KEY is missing or too short. Generate one with: python -m app.cli generate-key"
        )
    return hashlib.sha256(raw_key.strip().encode("utf-8")).digest()


class CredentialCipher:
    """AES-256-GCM encryption for credentials and login data."""

    def __init__(self, raw_key: str):
        self._key = derive_key(raw_key)

    def encrypt(self, plaintext: str) -> str:
        if plaintext is None:
            raise CryptoError("Cannot encrypt None")
        nonce = get_random_bytes(12)
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce)
        ciphertext, tag = cipher.encrypt_and_digest(plaintext.encode("utf-8"))
        payload = nonce + tag + ciphertext
        return _PREFIX + base64.urlsafe_b64encode(payload).decode("ascii")

    def decrypt(self, token: str | None) -> str:
        if not token:
            return ""
        if not token.startswith(_PREFIX):
            raise CryptoError("Unsupported encrypted payload format")
        try:
            payload = base64.urlsafe_b64decode(token[len(_PREFIX) :].encode("ascii"))
            if len(payload) < 28:
                raise ValueError("payload too short")
            nonce, tag, ciphertext = payload[:12], payload[12:28], payload[28:]
            cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce)
            return cipher.decrypt_and_verify(ciphertext, tag).decode("utf-8")
        except Exception as exc:
            raise CryptoError("Unable to decrypt stored credential") from exc


def generate_encryption_key() -> str:
    raw = os.urandom(32)
    return base64.urlsafe_b64encode(raw).decode("ascii")


def mask_phone(phone: str) -> str:
    if len(phone) >= 7:
        return f"{phone[:3]}****{phone[-4:]}"
    return "***"


def redact_text(text: str, secrets: Mapping[str, str] | None = None) -> str:
    result = text or ""
    for value in (secrets or {}).values():
        if value and len(value) >= 4:
            result = result.replace(value, "[REDACTED]")
    return result
