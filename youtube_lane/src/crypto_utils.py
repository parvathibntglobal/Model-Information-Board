from __future__ import annotations

import base64
import hashlib
import logging
import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

_LOG = logging.getLogger("yt.crypto")
_ENC_PREFIX = "enc:v1:"


def _normalize_key(raw: str) -> Optional[bytes]:
    """
    Accepts either:
      - A valid Fernet key (urlsafe base64-encoded 32 bytes, typically 44 chars)
      - Any passphrase string, which will be SHA-256 hashed and base64-url encoded to 32 bytes

    Returns a Fernet-compatible urlsafe base64 key or None.
    """
    if not raw:
        return None
    s = raw.strip()

    # Try as direct urlsafe base64 key that decodes to 32 bytes
    try:
        decoded = base64.urlsafe_b64decode(s.encode("utf-8"))
        if len(decoded) == 32:
            return s.encode("utf-8")
    except Exception:
        pass

    # Derive from passphrase (compat convenience). Not KDF-hardened; for higher security,
    # supply a proper Fernet key via SETTINGS_ENCRYPTION_KEY.
    digest = hashlib.sha256(s.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _get_fernet() -> Optional[Fernet]:
    raw = os.getenv("SETTINGS_ENCRYPTION_KEY") or ""
    key = _normalize_key(raw)
    if not key:
        return None
    try:
        return Fernet(key)
    except Exception as exc:
        _LOG.error("Invalid SETTINGS_ENCRYPTION_KEY; encryption disabled: %s", exc)
        return None


def encryption_available() -> bool:
    return _get_fernet() is not None


def is_encrypted_value(value: Optional[str]) -> bool:
    return isinstance(value, str) and value.startswith(_ENC_PREFIX)


def encrypt_secret(plaintext: Optional[str]) -> Optional[str]:
    """
    Encrypt plaintext with Fernet if SETTINGS_ENCRYPTION_KEY is configured.
    Returns value prefixed with enc:v1: and base64-encoded token. If encryption
    is unavailable, returns plaintext.
    """
    if plaintext is None:
        return None
    f = _get_fernet()
    if not f:
        return plaintext
    token = f.encrypt(plaintext.encode("utf-8"))
    b64 = base64.urlsafe_b64encode(token).decode("utf-8")
    return f"{_ENC_PREFIX}{b64}"


def decrypt_secret(value: Optional[str]) -> Optional[str]:
    """
    Decrypt a value produced by encrypt_secret. Returns None if decryption
    is not possible (e.g., missing key, invalid token). If value is not
    prefixed with enc:v1:, it is returned as-is (legacy plaintext).
    """
    if value is None:
        return None
    if not is_encrypted_value(value):
        return value
    token_b64 = value[len(_ENC_PREFIX) :]
    try:
        token = base64.urlsafe_b64decode(token_b64.encode("utf-8"))
    except Exception:
        _LOG.warning("Stored secret has invalid base64; returning None")
        return None
    f = _get_fernet()
    if not f:
        _LOG.warning("Encryption key unavailable; cannot decrypt stored secret")
        return None
    try:
        decrypted = f.decrypt(token)
        return decrypted.decode("utf-8")
    except InvalidToken:
        _LOG.error("Failed to decrypt secret: Invalid token")
        return None
    except Exception as exc:
        _LOG.error("Failed to decrypt secret: %s", exc)
        return None