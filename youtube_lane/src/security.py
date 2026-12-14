from __future__ import annotations

import hashlib
import secrets
from types import SimpleNamespace
from typing import Tuple

from passlib.context import CryptContext

try:
    import bcrypt  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - optional defensive import
    bcrypt = None  # type: ignore[assignment]

if bcrypt is not None and not hasattr(bcrypt, "__about__"):
    bcrypt.__about__ = SimpleNamespace(
        __version__=getattr(bcrypt, "__version__", "unknown")
    )  # type: ignore[attr-defined]

_PASSWORD_CONTEXT = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string")
    # Prefer passlib; fallback to bcrypt module if passlib backend is unavailable
    try:
        return _PASSWORD_CONTEXT.hash(password)
    except Exception:
        if bcrypt is not None:
            try:
                salt = bcrypt.gensalt(rounds=12)
                return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")
            except Exception:
                pass
        # Re-raise original error so callers can handle if needed
        raise


def verify_password(password: str, hashed: str) -> bool:
    if not password or not hashed:
        return False
    # Try passlib verify first
    try:
        return _PASSWORD_CONTEXT.verify(password, hashed)
    except Exception:
        # Fallback to bcrypt module if available (supports $2a$, $2b$)
        if bcrypt is not None:
            try:
                return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
            except Exception:
                return False
        return False


def generate_bearer_token() -> Tuple[str, str]:
    token = secrets.token_urlsafe(48)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    if not isinstance(token, str) or not token:
        raise ValueError("Token must be a non-empty string")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()