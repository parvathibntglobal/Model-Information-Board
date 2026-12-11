from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, HTTPException, status
from psycopg.rows import dict_row

from src.api.models.settings import (
    SettingRecord, SettingCreateRequest, SettingUpdateRequest,
    ALLOWED_SETTING_TYPES
)
from src.api.utils import (
    _stringify_value, _json_param, get_db_connection, require_auth,
    API_PREFIX, _serialize_setting, _reload_scheduler_jobs_internal,
    encryption_available, encrypt_secret, is_encrypted_value,
    _update_cron_interval_only
)
from src.auth_service import AuthenticatedUser
from src.credentials_guard import force_reset_yt_profile

router = APIRouter(prefix=f"{API_PREFIX}", tags=["settings"])

@router.get("/settings")
def list_settings(auth: AuthenticatedUser = Depends(require_auth)):
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    key,
                    display_name,
                    value,
                    type,
                    options,
                    category,
                    visible,
                    created_at,
                    updated_at
                FROM settings
                ORDER BY category, display_name
                """
            )
            rows = cur.fetchall() or []
            items = [_serialize_setting(dict(r)) for r in rows]
            grouped: Dict[str, List[Dict[str, Any]]] = {}
            for item in items:
                grouped.setdefault(item["category"], []).append(item)
            return {"items": items, "grouped": grouped}
    finally:
        conn.close()

@router.put("/settings/{key}")
def update_setting(
    key: str,
    payload: SettingUpdateRequest = Body(...),
    auth: AuthenticatedUser = Depends(require_auth),
):
    data = payload.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail={"error": "No fields provided for update"})
    if "type" in data and data["type"] not in ALLOWED_SETTING_TYPES:
        raise HTTPException(
            status_code=400,
            detail={"error": f"Invalid type '{data['type']}'. Allowed: {', '.join(sorted(ALLOWED_SETTING_TYPES))}"},
        )

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Determine effective type for encryption decision
            effective_type: Optional[str] = data.get("type")
            if "value" in data and not effective_type:
                cur.execute("SELECT type FROM settings WHERE key = %s LIMIT 1", (key,))
                existing = cur.fetchone()
                if existing:
                    effective_type = existing.get("type")

            assignments: List[str] = []
            params: Dict[str, Any] = {"key": key}

            if "display_name" in data:
                assignments.append("display_name = %(display_name)s")
                params["display_name"] = data["display_name"]

            if "value" in data:
                raw_val = _stringify_value(data["value"])
                if (
                    (effective_type or "").strip().lower() == "password"
                    and isinstance(raw_val, str)
                    and raw_val.strip()
                    and not is_encrypted_value(raw_val)
                ):
                    raw_val = encrypt_secret(raw_val)
                assignments.append("value = %(value)s")
                params["value"] = raw_val

            if "type" in data:
                assignments.append("type = %(type)s")
                params["type"] = data["type"]

            if "options" in data:
                assignments.append("options = %(options)s")
                params["options"] = _json_param(data["options"])

            if "category" in data:
                assignments.append("category = %(category)s")
                params["category"] = data["category"]

            if "visible" in data:
                assignments.append("visible = %(visible)s")
                params["visible"] = data["visible"]

            assignments.append("updated_at = NOW()")
            set_clause = ", ".join(assignments)

            cur.execute(
                f"""
                UPDATE settings
                SET {set_clause}
                WHERE key = %(key)s
                RETURNING
                    key,
                    display_name,
                    value,
                    type,
                    options,
                    category,
                    visible,
                    created_at,
                    updated_at
                """,
                params,
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail={"error": f"Setting '{key}' not found"})
            
            # If CRON_REFRESH_INTERVAL_HOURS updated, cascade update step-interval in per-job daily cron settings
            if key == "CRON_REFRESH_INTERVAL_HOURS":
                new_hours: Optional[int] = None
                try:
                    new_hours = int(str((data.get("value") if "value" in data else row.get("value")) or "").strip())
                except Exception:
                    new_hours = None
                if new_hours and new_hours > 0:
                    try:
                        # Fetch existing cron settings for the three daily jobs
                        cur.execute(
                            """
                            SELECT key, value
                            FROM settings
                            WHERE key IN (
                                'SUBSCRIPTIONS_DAILY_CRON',
                                'HOME_RECS_DAILY_CRON',
                                'KEYWORD_RECS_DAILY_CRON',
                                'AI_FILTERED_DAILY_CRON',
                                'AI_FILTERED_PARTIAL_CRON'
                            )
                            """
                        )
                        cron_rows = cur.fetchall() or []
                        for cr in cron_rows:
                            skey = str(cr.get("key") or "")
                            cval = str(cr.get("value") or "").strip()
                            updated = _update_cron_interval_only(cval, new_hours)
                            if updated and updated != cval:
                                cur.execute(
                                    """
                                    UPDATE settings
                                    SET value = %s,
                                        updated_at = NOW()
                                    WHERE key = %s
                                    """,
                                    (updated, skey),
                                )
                    except Exception:
                        pass
            
            conn.commit()
            
            # If YouTube credentials were updated, force reset the authentication profile
            if key in ("YT_EMAIL", "YT_PASSWORD") and "value" in data:
                try:
                    force_reset_yt_profile()
                except Exception:
                    # Non-fatal: log but don't fail the API call
                    pass
            
            # Reload scheduler so new cadence takes effect immediately
            # Include DB cron override keys that should trigger scheduler reload
            # Note: AI_FILTERED_CRON is mapped in internal_api.SETTING_TO_CONFIG_KEY
            RELOAD_KEYS = {
                "CRON_REFRESH_INTERVAL_HOURS",
                "SUBSCRIPTIONS_DAILY_CRON",
                "HOME_RECS_DAILY_CRON",
                "KEYWORD_RECS_DAILY_CRON",
                "AI_FILTERED_DAILY_CRON",
                "AI_FILTERED_PARTIAL_CRON",
                "AI_FILTERED_CRON",
                "TRANSCRIPTION_DAILY_CRON",
                "ENABLE_TRANSCRIPTION_CRON",
            }
            if key in RELOAD_KEYS:
                try:
                    _reload_scheduler_jobs_internal()
                except Exception:
                    pass
            
            return {"item": _serialize_setting(dict(row))}
    finally:
        conn.close()

@router.post("/settings", status_code=201)
def create_setting(
    payload: SettingCreateRequest = Body(...),
    auth: AuthenticatedUser = Depends(require_auth),
):
    data = payload.model_dump()
    setting_type = data["type"]
    if setting_type not in ALLOWED_SETTING_TYPES:
        raise HTTPException(
            status_code=400,
            detail={"error": f"Invalid type '{setting_type}'. Allowed: {', '.join(sorted(ALLOWED_SETTING_TYPES))}"},
        )

    # Prepare value with optional encryption for password type
    prepared_value = _stringify_value(data.get("value"))
    if (
        setting_type.strip().lower() == "password"
        and isinstance(prepared_value, str)
        and prepared_value.strip()
        and not is_encrypted_value(prepared_value)
    ):
        prepared_value = encrypt_secret(prepared_value)

    params: Dict[str, Any] = {
        "key": data["key"],
        "display_name": data["display_name"],
        "value": prepared_value,
        "type": setting_type,
        "options": _json_param(data.get("options")),
        "category": data.get("category") or "General",
        "visible": data.get("visible", False),
    }

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO settings (
                    key,
                    display_name,
                    value,
                    type,
                    options,
                    category,
                    visible
                )
                VALUES (
                    %(key)s,
                    %(display_name)s,
                    %(value)s,
                    %(type)s,
                    %(options)s,
                    %(category)s,
                    %(visible)s
                )
                ON CONFLICT (key) DO NOTHING
                RETURNING
                    key,
                    display_name,
                    value,
                    type,
                    options,
                    category,
                    visible,
                    created_at,
                    updated_at
                """,
                params,
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=409, detail={"error": f"Setting '{params['key']}' already exists"})

            conn.commit()
            return {"item": _serialize_setting(dict(row))}
    finally:
        conn.close()

@router.get("/settings/{key}/reveal")
def reveal_setting(key: str, current_user: AuthenticatedUser = Depends(require_auth)):
    """Super-admin only: return the decrypted plaintext value for a single setting."""
    if current_user.role != "super_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Super-admin privileges required"},
        )
    from src.crypto_utils import decrypt_secret as _decrypt
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT value FROM settings WHERE key = %s", (key,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail={"error": "Setting not found"})
            raw = row.get("value") or ""
            if is_encrypted_value(raw):
                raw = _decrypt(raw)
            return {"key": key, "value": raw}
    finally:
        conn.close()

@router.post("/settings/encrypt-passwords")
def settings_encrypt_passwords(current_user: AuthenticatedUser = Depends(require_auth)):
    """
    Admin-only: encrypt all existing plaintext settings with type='password' in the DB.
    Uses SETTINGS_ENCRYPTION_KEY to perform Fernet encryption.
    Response includes a summary of scanned/encrypted/skipped/errors and list of updated keys.
    """
    if current_user.role not in ['admin', 'super_admin']:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Admin privileges required"},
        )
    if not encryption_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Encryption key not configured. Set SETTINGS_ENCRYPTION_KEY."},
        )

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT key, value
                FROM settings
                WHERE type = 'password'
                  AND value IS NOT NULL
                  AND TRIM(value) <> ''
                """
            )
            rows = cur.fetchall() or []

            scanned = len(rows)
            encrypted = 0
            skipped = 0
            errors = 0
            changed_keys: List[str] = []

            for r in rows:
                k = str(r.get("key") or "").strip()
                v = r.get("value")
                if not k or not isinstance(v, str) or is_encrypted_value(v):
                    skipped += 1
                    continue
                enc_val = encrypt_secret(v)
                # Safety: ensure the result is in encrypted form
                if not is_encrypted_value(enc_val):
                    skipped += 1
                    continue
                try:
                    cur.execute(
                        """
                        UPDATE settings
                        SET value = %s,
                            updated_at = NOW()
                        WHERE key = %s
                        """,
                        (enc_val, k),
                    )
                    encrypted += 1
                    changed_keys.append(k)
                except Exception:
                    errors += 1

            conn.commit()
            return {
                "ok": True,
                "scanned": scanned,
                "encrypted": encrypted,
                "skipped": skipped,
                "errors": errors,
                "keys": changed_keys,
            }
    finally:
        conn.close()
