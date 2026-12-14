import os  # PORT FIX (2026-12-14): the settings fallback uses os.getenv, never imported (ruff F821)
import uuid
import logging
import secrets
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException, status
from fastapi.responses import Response
from psycopg.rows import dict_row

from src.auth_service import auth_service
from src.api.models.auth import (
    LoginRequest, SignupRequest, GuestLoginRequest,
    TokenRevokeRequest, ChangePasswordRequest, EditProfileRequest,
    ForgotPasswordRequest, ResetPasswordRequest, GoogleAuthRequest,
    RefreshRequest,
)
from src.auth_service import AuthService, AuthenticatedUser, TokenMetadata
from src.exceptions import (
    AuthBackendUnavailableError, InactiveAccountError,
    InvalidCredentialsError, InvalidTokenError, RefreshTokenReuseError,
    TokenExpiredError,
)
from src.security import hash_password, verify_password, hash_token
from src.api.utils import (
    get_db_connection, _extract_bearer_token, _resolve_authenticated_user,
    _resolve_requested_ttl_hours, _user_payload, _token_payload,
    API_PREFIX, require_auth, provision_guest_user,
    _isoformat, GUEST_TOKEN_TTL_HOURS,
    ACCESS_TOKEN_TTL_MINUTES, REFRESH_TOKEN_TTL_DAYS, GUEST_REFRESH_TOKEN_TTL_DAYS,
)

router = APIRouter(prefix=f"{API_PREFIX}/auth", tags=["auth"])
logger = logging.getLogger(__name__)


def _access_ttl_hours() -> int:
    """Convert ACCESS_TOKEN_TTL_MINUTES to hours (minimum 1)."""
    return max(1, (ACCESS_TOKEN_TTL_MINUTES + 59) // 60)


def _build_auth_response(
    user: AuthenticatedUser,
    token_plain: str,
    metadata: TokenMetadata,
    refresh_token: Optional[str] = None,
) -> dict:
    """Standard auth response shape including optional refresh token."""
    resp: dict = {
        "token": token_plain,
        "tokenId": metadata.id,
        "expiresAt": _isoformat(metadata.expires_at),
        "user": _user_payload(user),
    }
    if refresh_token is not None:
        resp["refreshToken"] = refresh_token
    return resp

@router.post("/signup", status_code=201)
def auth_signup(payload: SignupRequest = Body(...)):
    """
    Create a new user account using name (full name), email, and password.
    If username is not provided, a safe username is derived from name.
    Enforces case-insensitive uniqueness for both email and username.
    Returns a bearer token on success (same shape as /auth/login).
    """
    username = (payload.username or "").strip()
    if not username:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "Username is required"},
        )

    email = str(payload.email).strip()
    ttl_hours = _resolve_requested_ttl_hours(payload.ttl_hours)
    token_label = payload.token_label.strip() if payload.token_label else "signup"
    full_name = payload.name.strip() if getattr(payload, "name", None) else None

    try:
        conn = get_db_connection()
        try:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT 1 FROM users WHERE LOWER(email) = LOWER(%s) LIMIT 1",
                    (email,),
                )
                if cur.fetchone():
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "Email is already in use"},
                    )

                try:
                    cur.execute(
                        "SELECT 1 FROM users WHERE LOWER(username) = LOWER(%s) LIMIT 1",
                        (username,),
                    )
                except Exception:
                    try:
                        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS username TEXT")
                        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_ci ON users (LOWER(username))")
                        conn.commit()
                    except Exception:
                        conn.rollback()
                    cur.execute(
                        "SELECT 1 FROM users WHERE LOWER(username) = LOWER(%s) LIMIT 1",
                        (username,),
                    )
                if cur.fetchone():
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={"error": "Username is already in use"},
                    )

                cur.execute("SELECT 1 FROM users WHERE role = 'super_admin' LIMIT 1")
                has_super = cur.fetchone() is not None
                assigned_role = 'user' if has_super else 'super_admin'
        finally:
            try:
                conn.close()
            except Exception:
                pass

        pwd_hash = hash_password(payload.password)

        conn = get_db_connection()
        try:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    INSERT INTO users (
                        email, full_name, password_hash, role, is_admin, is_active, username, created_at, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                    RETURNING id, email, full_name, role, is_active
                    """,
                    (email, full_name, pwd_hash, assigned_role, False, True, username),
                )
                row = cur.fetchone()
                if not row:
                    raise HTTPException(status_code=500, detail={"error": "Failed to create user"})
                conn.commit()

                user = AuthenticatedUser(
                    id=str(row["id"]),
                    email=row["email"],
                    full_name=row.get("full_name"),
                    role=row.get("role") or 'user',
                    is_active=bool(row["is_active"]),
                )
        finally:
            try:
                conn.close()
            except Exception:
                pass

        with auth_service() as service:
            effective_ttl = ttl_hours if ttl_hours is not None else _access_ttl_hours()
            token_plain, metadata = service.create_token(
                user_id=user.id,
                label=token_label,
                ttl_hours=effective_ttl,
            )
            refresh_plain, _ = service.create_refresh_token(
                user_id=user.id,
                ttl_days=REFRESH_TOKEN_TTL_DAYS,
            )
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unexpected error during signup")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        )

    return _build_auth_response(user, token_plain, metadata, refresh_token=refresh_plain)

@router.post("/login")
def auth_login(payload: LoginRequest = Body(...)):
    ttl_hours = _resolve_requested_ttl_hours(payload.ttl_hours)
    token_label = payload.token_label.strip() if payload.token_label else None

    try:
        with auth_service() as service:
            user = service.authenticate(str(payload.email), payload.password, allowed_roles=['user'])
            effective_ttl = ttl_hours if ttl_hours is not None else _access_ttl_hours()
            token_plain, metadata = service.create_token(
                user_id=user.id,
                label=token_label,
                ttl_hours=effective_ttl,
            )
            refresh_plain, _ = service.create_refresh_token(
                user_id=user.id,
                ttl_days=REFRESH_TOKEN_TTL_DAYS,
            )

            # Optional migration: move guest-owned collections to the logging-in user and revoke guest token
            migrate_token = getattr(payload, "migrate_from_guest_token", None)
            if migrate_token:
                try:
                    guest_user, guest_meta = service.validate_bearer_token(migrate_token)
                    # Verify that the source account is a guest
                    conn = get_db_connection()
                    try:
                        with conn.cursor(row_factory=dict_row) as cur:
                            cur.execute("SELECT is_guest FROM users WHERE id::text = %s LIMIT 1", (guest_user.id,))
                            row = cur.fetchone() or {}
                            if bool(row.get("is_guest")):
                                # Reassign collections owned by the guest user to the logged-in user
                                with conn.cursor() as cur2:
                                    cur2.execute(
                                        "UPDATE collections SET user_id = %s, updated_at = NOW() WHERE user_id::text = %s",
                                        (user.id, guest_user.id),
                                    )
                                    conn.commit()
                                # Revoke the guest token to prevent reuse
                                try:
                                    service.revoke_token(guest_meta.id, user_id=guest_user.id)
                                except Exception:
                                    logger.warning("Failed to revoke guest token during migration", exc_info=True)
                            else:
                                logger.warning("migrateFromGuestToken did not belong to a guest user; skipping migration")
                    finally:
                        try:
                            conn.close()
                        except Exception:
                            pass
                except Exception as mig_exc:
                    logger.warning("Guest migration skipped due to error: %s", mig_exc)
    except InvalidCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Email or password is incorrect"},
        ) from exc
    except InactiveAccountError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": str(exc)},
        ) from exc
    except AuthBackendUnavailableError as exc:
        logger.error("Auth backend unavailable during login: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth backend unavailable"},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error during login")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        ) from exc

    return _build_auth_response(user, token_plain, metadata, refresh_token=refresh_plain)

@router.post("/admin/login")
def auth_admin_login(payload: LoginRequest = Body(...)):
    ttl_hours = _resolve_requested_ttl_hours(payload.ttl_hours)
    token_label = payload.token_label.strip() if payload.token_label else None

    migrate_token = getattr(payload, "migrate_from_guest_token", None)
    guest_user = None
    guest_meta = None
    try:
        with auth_service() as service:
            user = service.authenticate(str(payload.email), payload.password, allowed_roles=['admin', 'super_admin'])
            effective_ttl = ttl_hours if ttl_hours is not None else _access_ttl_hours()
            token_plain, metadata = service.create_token(
                user_id=user.id,
                label=token_label,
                ttl_hours=effective_ttl,
            )
            refresh_plain, _ = service.create_refresh_token(
                user_id=user.id,
                ttl_days=REFRESH_TOKEN_TTL_DAYS,
            )

            if migrate_token:
                try:
                    guest_user, guest_meta = service.validate_bearer_token(migrate_token)
                except Exception as mig_exc:
                    logger.warning("Guest migration skipped due to error: %s", mig_exc)
                    guest_user = None
                    guest_meta = None
    except InvalidCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Email or password is incorrect"},
        ) from exc
    except InactiveAccountError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": str(exc)},
        ) from exc
    except AuthBackendUnavailableError as exc:
        logger.error("Auth backend unavailable during login: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth backend unavailable"},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error during login")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        ) from exc

    if migrate_token and guest_user is not None and guest_meta is not None:
        try:
            should_revoke = False
            conn = get_db_connection()
            try:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute("SELECT is_guest FROM users WHERE id::text = %s LIMIT 1", (guest_user.id,))
                    row = cur.fetchone() or {}
                    if bool(row.get("is_guest")):
                        with conn.cursor() as cur2:
                            cur2.execute(
                                "UPDATE collections SET user_id = %s, updated_at = NOW() WHERE user_id::text = %s",
                                (user.id, guest_user.id),
                            )
                            conn.commit()
                        should_revoke = True
                    else:
                        logger.warning("migrateFromGuestToken did not belong to a guest user; skipping migration")
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

            if should_revoke:
                try:
                    with auth_service() as service:
                        service.revoke_token(guest_meta.id, user_id=guest_user.id)
                except Exception:
                    logger.warning("Failed to revoke guest token during migration", exc_info=True)
        except Exception as mig_exc:
            logger.warning("Guest migration skipped due to error: %s", mig_exc)

    return _build_auth_response(user, token_plain, metadata, refresh_token=refresh_plain)

@router.post("/guest")
def auth_guest_login(
    payload: Optional[GuestLoginRequest] = Body(default=None),
    authorization: Optional[str] = Header(None, alias="Authorization"),
):
    """
    Issue a bearer token for a per-browser guest.
    - If a valid existing guest token is presented, reuse its user_id.
    - Otherwise, provision a new guest user and issue a token.
    """
    # Determine TTL: prefer request, else env GUEST_TOKEN_TTL_HOURS (or no expiry when <=0)
    requested = (payload.ttl_hours if payload else None)
    if requested is None:
        ttl_hours = GUEST_TOKEN_TTL_HOURS if GUEST_TOKEN_TTL_HOURS > 0 else None
    else:
        ttl_hours = _resolve_requested_ttl_hours(requested)

    token_label = (payload.token_label.strip() if payload and payload.token_label else "guest")

    user_id_to_issue: Optional[str] = None

    # Try to reuse an existing guest token if provided
    token_candidate: Optional[str] = None
    try:
        if authorization and authorization.startswith("Bearer "):
            token_candidate = authorization.split(" ", 1)[1].strip()
    except Exception:
        token_candidate = None

    if token_candidate:
        try:
            with auth_service() as service:
                existing_user, existing_meta = service.validate_bearer_token(token_candidate)
                # Check DB flag to ensure it's truly a guest account
                conn_chk = get_db_connection()
                try:
                    with conn_chk.cursor(row_factory=dict_row) as cur:
                        cur.execute("SELECT is_guest FROM users WHERE id::text = %s LIMIT 1", (existing_user.id,))
                        row = cur.fetchone() or {}
                        if bool(row.get("is_guest")):
                            user_id_to_issue = str(existing_user.id)
                finally:
                    try:
                        conn_chk.close()
                    except Exception:
                        pass
        except Exception:
            # Ignore invalid/expired token and fall back to provisioning
            pass

    try:
        # Provision a new guest user when no reusable guest user_id determined
        if not user_id_to_issue:
            user_id_to_issue = provision_guest_user()

        with auth_service() as service:
            # Use short-lived access token for guests too
            effective_ttl = ttl_hours if ttl_hours is not None else _access_ttl_hours()
            token_plain, metadata = service.create_token(
                user_id=user_id_to_issue,
                label=token_label,
                ttl_hours=effective_ttl,
            )
            refresh_plain, _ = service.create_refresh_token(
                user_id=user_id_to_issue,
                ttl_days=GUEST_REFRESH_TOKEN_TTL_DAYS,
            )
            user = service.get_user_by_id(user_id_to_issue)
            if not user:
                # Fallback payload if lookup failed
                user = AuthenticatedUser(
                    id=user_id_to_issue,
                    email="guest@local",
                    full_name="Guest",
                    role='user',
                    is_active=True,
                )
    except AuthBackendUnavailableError as exc:
        logger.error("Auth backend unavailable during guest login: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth backend unavailable"},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error during guest login")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        ) from exc

    return _build_auth_response(user, token_plain, metadata, refresh_token=refresh_plain)

@router.get("/me")
def auth_me(authorization: Optional[str] = Header(None, alias="Authorization")):
    token = _extract_bearer_token(authorization)
    user, metadata = _resolve_authenticated_user(token)
    return {"user": _user_payload(user), "token": _token_payload(metadata)}


@router.post("/refresh")
def auth_refresh(payload: RefreshRequest = Body(...)):
    """
    Exchange a valid refresh token for a new access token + rotated refresh token.

    - The old refresh token becomes single-use (marked as used).
    - If a used refresh token is replayed, the entire token family is revoked
      (theft detection) and the caller receives a 401.
    - The caller should store the new refreshToken and use the new token for API calls.
    """
    try:
        with auth_service() as service:
            user, new_access, new_refresh, _ = service.rotate_refresh_token(
                payload.refresh_token,
                access_ttl_hours=_access_ttl_hours(),
                refresh_ttl_days=REFRESH_TOKEN_TTL_DAYS,
            )
            # Look up fresh metadata for the newly created access token
            # (rotate_refresh_token already created it via create_token)
    except RefreshTokenReuseError as exc:
        logger.warning("Refresh token reuse detected: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Refresh token reuse detected. Please log in again."},
        ) from exc
    except (InvalidTokenError, TokenExpiredError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": str(exc)},
        ) from exc
    except InactiveAccountError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": str(exc)},
        ) from exc
    except AuthBackendUnavailableError as exc:
        logger.error("Auth backend unavailable during refresh: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth backend unavailable"},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error during token refresh")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        ) from exc

    return {
        "token": new_access,
        "refreshToken": new_refresh,
        "user": _user_payload(user),
    }

@router.post("/logout")
def auth_logout(authorization: Optional[str] = Header(None, alias="Authorization")):
    """
    Revoke the currently authenticated bearer token.
    """
    token = _extract_bearer_token(authorization)
    user, metadata = _resolve_authenticated_user(token)

    if metadata is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "Static tokens cannot be revoked via logout"},
        )

    if metadata.revoked_at:
        token_payload = _token_payload(metadata)
        return {"ok": False, "revokedAt": token_payload["revokedAt"]}

    success = False
    updated_metadata = metadata
    try:
        with auth_service() as service:
            success = service.revoke_token(metadata.id, user_id=user.id)
            # Also revoke all refresh tokens for this user on explicit logout
            try:
                service.revoke_refresh_tokens_for_user(user.id)
            except Exception:
                logger.warning("Failed to revoke refresh tokens during logout", exc_info=True)
            updated_record = service.get_token_record(metadata.id)
            if updated_record:
                updated_metadata = updated_record[1]
    except AuthBackendUnavailableError as exc:
        logger.error("Auth backend unavailable during logout: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth backend unavailable"},
        ) from exc
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unexpected error during logout")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        )

    token_payload = _token_payload(updated_metadata)
    return {"ok": bool(success), "revokedAt": token_payload["revokedAt"]}

@router.post("/tokens/{token_id}/revoke")
def revoke_token(
    token_id: str,
    payload: Optional[TokenRevokeRequest] = Body(default=None),
    current_user: AuthenticatedUser = Depends(require_auth),
):
    try:
        token_uuid = uuid.UUID(token_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "Invalid UUID format for tokenId"},
        ) from exc

    body = payload or TokenRevokeRequest()

    if body.admin_override and current_user.role not in ['admin', 'super_admin']:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Admin override requires admin privileges"},
        )

    allow_override = bool(body.admin_override and current_user.role in ['admin', 'super_admin'])

    try:
        with auth_service() as service:
            record = service.get_token_record(str(token_uuid))
            if not record:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "Token not found"},
                )
            owner_id, metadata = record

            if metadata.revoked_at:
                token_payload = _token_payload(metadata)
                return {"ok": False, "revokedAt": token_payload["revokedAt"]}

            if not allow_override and owner_id != current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "Cannot revoke token belonging to another user"},
                )

            success = service.revoke_token(
                str(token_uuid),
                user_id=None if allow_override else current_user.id,
                allow_admin_override=allow_override,
            )

            updated_record = service.get_token_record(str(token_uuid))
            updated_metadata = updated_record[1] if updated_record else metadata
            token_payload = _token_payload(updated_metadata)
            return {
                "ok": bool(success),
                "revokedAt": token_payload["revokedAt"],
            }
    except AuthBackendUnavailableError as exc:
        logger.error("Auth backend unavailable during token revoke: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth backend unavailable"},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error during token revoke")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        ) from exc

@router.post("/change-password")
def auth_change_password(
    payload: ChangePasswordRequest = Body(...),
    current_user: AuthenticatedUser = Depends(require_auth),
):
    # Disallow change for non-DB backed identities (e.g., legacy/static or anonymous)
    try:
        uuid.UUID(str(current_user.id))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Password change is not allowed for this account"},
        )

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT password_hash, COALESCE(is_guest, FALSE) AS is_guest FROM users WHERE id::text = %s LIMIT 1",
                (current_user.id,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail={"error": "User not found"})
            current_hash = row["password_hash"]
            is_guest = bool(row.get("is_guest"))
    finally:
        try:
            conn.close()
        except Exception:
            pass

    if is_guest:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Password change is not allowed for guest accounts"},
        )

    if not verify_password(payload.current_password, current_hash):
        raise HTTPException(status_code=400, detail={"error": "Invalid current password"})

    new_hash = hash_password(payload.new_password)

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "UPDATE users SET password_hash = %s, updated_at = NOW() WHERE id::text = %s",
                (new_hash, current_user.id),
            )
            conn.commit()
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return {"ok": True}


def _send_password_reset_safe(to_email: str, reset_url: str) -> None:
    """Background-task wrapper: never raise — just log any send failure."""
    try:
        from src.email_service import send_password_reset_email
        send_password_reset_email(to_email, reset_url)
    except Exception as exc:
        logger.warning("Password reset email send failed for to=%s: %s", to_email, exc)


@router.post("/forgot-password")
def auth_forgot_password(
    background_tasks: BackgroundTasks,
    payload: ForgotPasswordRequest = Body(...),
):
    """
    Initiate password reset. Always returns 200 to prevent email enumeration.
    """
    email = str(payload.email).strip()
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id FROM users WHERE LOWER(email) = LOWER(%s) AND COALESCE(is_guest, FALSE) = FALSE LIMIT 1",
                (email,),
            )
            row = cur.fetchone()
            if row:
                user_id = row["id"]
                token = secrets.token_urlsafe(48)
                token_hashed = hash_token(token)

                cur.execute(
                    """
                    INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
                    VALUES (%s, %s, NOW() + INTERVAL '1 hour')
                    """,
                    (user_id, token_hashed),
                )
                conn.commit()

                try:
                    from src.settings_provider import get_setting_value
                    base_url = get_setting_value("APP_BASE_URL", "http://localhost:3000")
                except Exception:
                    base_url = "http://localhost:3000"
                reset_url = f"{base_url}/reset-password?token={token}"
                logger.info("Password reset requested for user_id=%s | reset_url=%s", user_id, reset_url)
                background_tasks.add_task(_send_password_reset_safe, email, reset_url)
            else:
                logger.info("Password reset requested for unknown email=%s", email)
    except Exception as exc:
        logger.exception("Unexpected error during forgot-password: %s", exc)
        try:
            conn.rollback()
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return {"ok": True, "message": "If an account exists with that email, a reset link has been sent."}


@router.post("/reset-password")
def auth_reset_password(payload: ResetPasswordRequest = Body(...)):
    """
    Reset password using a valid, unexpired token.
    """
    token_hashed = hash_token(payload.token)

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, user_id, expires_at, used_at
                FROM password_reset_tokens
                WHERE token_hash = %s
                """,
                (token_hashed,),
            )
            row = cur.fetchone()

            if not row:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"error": "Invalid or expired reset token"},
                )
            if row["used_at"] is not None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"error": "Token already used"},
                )
            if row["expires_at"] < datetime.now(timezone.utc):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"error": "Token has expired"},
                )

            new_hash = hash_password(payload.new_password)
            cur.execute(
                "UPDATE users SET password_hash = %s, updated_at = NOW() WHERE id = %s",
                (new_hash, row["user_id"]),
            )

            cur.execute(
                "UPDATE password_reset_tokens SET used_at = NOW() WHERE id = %s",
                (row["id"],),
            )
            conn.commit()

        return {"ok": True}
    except HTTPException:
        raise
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.exception("Unexpected error during reset-password: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        ) from exc
    finally:
        try:
            conn.close()
        except Exception:
            pass


@router.post("/google")
def auth_google(payload: GoogleAuthRequest = Body(...)):
    """
    Authenticate via Google Sign-In. Creates account if needed.
    """
    import httpx
    try:
        from src.settings_provider import get_setting_value
    except Exception:
        get_setting_value = lambda k, d=None: os.getenv(k, d)

    # Verify the Google ID token
    try:
        resp = httpx.get(
            f"https://oauth2.googleapis.com/tokeninfo?id_token={payload.id_token}",
            timeout=10.0,
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"error": "Invalid Google token"},
            )
        idinfo = resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Google token verification failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Failed to verify Google token"},
        ) from exc

    # Validate audience
    google_client_id = get_setting_value("GOOGLE_CLIENT_ID")
    if google_client_id and idinfo.get("aud") != google_client_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Google token audience mismatch"},
        )

    google_id = idinfo.get("sub")
    email = idinfo.get("email", "").strip()
    name = idinfo.get("name", "").strip() or None

    if not google_id or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Invalid Google token payload"},
        )

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, email, full_name, role, is_active
                FROM users
                WHERE google_id = %s OR LOWER(email) = LOWER(%s)
                LIMIT 1
                """,
                (google_id, email),
            )
            row = cur.fetchone()

            if row:
                if not row["is_active"]:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"error": "Account is inactive"},
                    )

                if not row.get("google_id"):
                    cur.execute(
                        "UPDATE users SET google_id = %s, updated_at = NOW() WHERE id = %s",
                        (google_id, row["id"]),
                    )

                user = AuthenticatedUser(
                    id=str(row["id"]),
                    email=row["email"],
                    full_name=row.get("full_name"),
                    role=row.get("role") or "user",
                    is_active=bool(row["is_active"]),
                )
            else:
                # First-time Google sign-in — auto-create as a regular user.
                # password_hash is required (NOT NULL); set to a random unusable
                # hash so password login is disabled until the user runs the
                # forgot-password flow.
                random_pwd_hash = hash_password(secrets.token_urlsafe(32))
                cur.execute(
                    """
                    INSERT INTO users (
                        email, full_name, password_hash, role, is_admin,
                        is_active, username, google_id, created_at, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                    RETURNING id, email, full_name, role, is_active
                    """,
                    (email, name, random_pwd_hash, 'user', False, True, email, google_id),
                )
                new_row = cur.fetchone()
                if not new_row:
                    raise HTTPException(
                        status_code=500,
                        detail={"error": "Failed to create user"},
                    )
                user = AuthenticatedUser(
                    id=str(new_row["id"]),
                    email=new_row["email"],
                    full_name=new_row.get("full_name"),
                    role=new_row.get("role") or "user",
                    is_active=bool(new_row["is_active"]),
                )

            conn.commit()

        with auth_service() as service:
            token_plain, metadata = service.create_token(
                user_id=user.id,
                label="google-auth",
                ttl_hours=_access_ttl_hours(),
            )
            refresh_plain, _ = service.create_refresh_token(
                user_id=user.id,
                ttl_days=REFRESH_TOKEN_TTL_DAYS,
            )

            migrate_token = payload.migrate_from_guest_token
            if migrate_token:
                try:
                    guest_user, guest_meta = service.validate_bearer_token(migrate_token)
                    conn2 = get_db_connection()
                    try:
                        with conn2.cursor(row_factory=dict_row) as cur2:
                            cur2.execute(
                                "SELECT is_guest FROM users WHERE id::text = %s LIMIT 1",
                                (guest_user.id,),
                            )
                            guest_row = cur2.fetchone() or {}
                            if bool(guest_row.get("is_guest")):
                                with conn2.cursor() as cur3:
                                    cur3.execute(
                                        "UPDATE collections SET user_id = %s, updated_at = NOW() WHERE user_id::text = %s",
                                        (user.id, guest_user.id),
                                    )
                                    conn2.commit()
                                try:
                                    service.revoke_token(guest_meta.id, user_id=guest_user.id)
                                except Exception:
                                    logger.warning("Failed to revoke guest token during Google auth migration", exc_info=True)
                            else:
                                logger.warning("migrateFromGuestToken did not belong to a guest user; skipping migration")
                    finally:
                        try:
                            conn2.close()
                        except Exception:
                            pass
                except Exception as mig_exc:
                    logger.warning("Guest migration skipped during Google auth: %s", mig_exc)

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error during Google auth: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Auth service error"},
        ) from exc
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return _build_auth_response(user, token_plain, metadata, refresh_token=refresh_plain)