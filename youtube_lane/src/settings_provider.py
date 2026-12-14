from __future__ import annotations

import logging
import os
from typing import Optional, Tuple

try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except Exception:
    pass

try:
    import psycopg
    from psycopg.rows import dict_row
except Exception:
    psycopg = None  # type: ignore[assignment]

from src.crypto_utils import decrypt_secret, is_encrypted_value

logger = logging.getLogger("yt.settings_provider")


def _get_conn() -> Optional["psycopg.Connection"]:  # type: ignore[name-defined]
    """
    Best-effort connection creator. Returns None if psycopg is missing or POSTGRES_URL not set/invalid.
    """
    if psycopg is None:
        logger.warning("psycopg not available — cannot read settings from DB")
        return None
    dsn = os.getenv("POSTGRES_URL")
    if not dsn:
        logger.warning("POSTGRES_URL not set — cannot read settings from DB")
        return None
    try:
        return psycopg.connect(dsn)
    except Exception as exc:
        logger.warning("DB connection failed for settings lookup: %s", exc)
        return None


def _fetch_setting_raw(key: str) -> Optional[Tuple[Optional[str], Optional[str]]]:
    """
    Returns (value, type) from settings table for given key, or None if not found/unavailable.
    """
    conn = _get_conn()
    if conn is None:
        return None
    try:
        with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[name-defined]
            cur.execute(
                """
                SELECT value, type
                FROM settings
                WHERE key = %s
                LIMIT 1
                """,
                (key,),
            )
            row = cur.fetchone()
            if not row:
                logger.debug("Setting '%s' not found in DB", key)
                return None
            return (row.get("value"), row.get("type"))
    except Exception as exc:
        logger.warning("DB query failed for setting '%s': %s", key, exc)
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


def get_setting_value(key: str, default: Optional[str] = None) -> Optional[str]:
    """
    General setting resolver with precedence:
      1) DB settings.value (decrypt when value looks encrypted, regardless of type),
      2) Environment variable of the same key,
      3) Provided default.
    """
    rec = _fetch_setting_raw(key)
    if rec:
        value, s_type = rec
        # Always attempt decrypt when it looks like an encrypted token (enc:v1:...)
        if isinstance(value, str) and is_encrypted_value(value):
            plain = decrypt_secret(value)
            if isinstance(plain, str) and plain.strip() != "":
                return plain
            # If decrypt failed or empty, fall through to env/other sources

        # For password-typed records, accept legacy plaintext too
        if (s_type or "").strip().lower() == "password":
            if isinstance(value, str) and value.strip() != "":
                return value.strip()

        # For all other types, return non-empty raw string as-is
        if value is not None and str(value).strip() != "":
            return str(value).strip()

    env_val = os.getenv(key)
    if env_val is not None and str(env_val).strip() != "":
        return env_val.strip()
    return default


def get_secret(key: str, default: Optional[str] = None) -> Optional[str]:
    """
    Secret-specific alias to get_setting_value.
    Intended for keys of type 'password' like:
      - YT_EMAIL
      - YT_PASSWORD
      - OPENROUTER_API_KEY
      - RAPID_API_KEY
    """
    return get_setting_value(key, default=default)

def get_bool(key: str, default: bool = False) -> bool:
    """
    Resolve boolean setting with DB->env precedence using get_setting_value().
    Truthy: 1,true,yes,on; Falsy: 0,false,no,off (case-insensitive).
    Falls back to provided default if value is unrecognized or missing.
    """
    val = get_setting_value(key)
    if val is None or str(val).strip() == "":
        return bool(default)
    v = str(val).strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    return bool(default)