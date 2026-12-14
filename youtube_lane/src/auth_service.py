from __future__ import annotations

import logging
import os
import uuid as _uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple, ContextManager
from contextlib import contextmanager

logger = logging.getLogger("yt.auth")

try:
    import psycopg
    from psycopg import Connection
    from psycopg.rows import dict_row
except Exception:  # pragma: no cover - psycopg optional import guard
    psycopg = None  # type: ignore[assignment]
    Connection = object  # type: ignore[misc,assignment]

from src.exceptions import (
    AuthBackendUnavailableError,
    InactiveAccountError,
    InvalidCredentialsError,
    InvalidTokenError,
    RefreshTokenReuseError,
    TokenExpiredError,
)
from src.security import generate_bearer_token, hash_password, verify_password


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str
    full_name: Optional[str]
    role: str
    is_active: bool


@dataclass(frozen=True)
class TokenMetadata:
    id: str
    label: Optional[str]
    created_at: datetime
    expires_at: Optional[datetime]
    last_used_at: Optional[datetime]
    revoked_at: Optional[datetime]

    def as_dict(self) -> Dict[str, Optional[str]]:
        def _iso(dt: Optional[datetime]) -> Optional[str]:
            return dt.astimezone(timezone.utc).isoformat() if dt else None

        return {
            "id": self.id,
            "label": self.label,
            "createdAt": _iso(self.created_at),
            "expiresAt": _iso(self.expires_at),
            "lastUsedAt": _iso(self.last_used_at),
            "revokedAt": _iso(self.revoked_at),
        }


class AuthService:
    """Database-backed authentication and token issuance helpers."""

    def __init__(self, conn: Connection) -> None:  # type: ignore[valid-type]
        if psycopg is None:
            raise AuthBackendUnavailableError("psycopg is not installed; auth backend unavailable.")
        self.conn = conn

    # --------------------------------------------------------------------- #
    # User management helpers
    # --------------------------------------------------------------------- #

    def ensure_admin_user(
        self,
        *,
        email: str,
        password: str,
        full_name: Optional[str] = None,
        reset_password: bool = False,
        activate: bool = True,
    ) -> Tuple[bool, bool]:
        """
        Ensure a super admin account exists.

        Returns:
            (created, password_updated)
        """
        now = self._now()
        hashed = hash_password(password)
        created = False
        password_updated = False
        modified = False
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, role, is_active
                FROM users
                WHERE LOWER(email) = LOWER(%s)
                """,
                (email,),
            )
            row = cur.fetchone()

            if not row:
                cur.execute(
                    """
                    INSERT INTO users (email, full_name, password_hash, role, is_active, created_at, updated_at)
                    VALUES (%s, %s, %s, 'super_admin', %s, %s, %s)
                    RETURNING id
                    """,
                    (email, full_name, hashed, activate, now, now),
                )
                cur.fetchone()
                created = True
                modified = True
            else:
                updates = []
                params: List[object] = []

                if reset_password:
                    updates.append("password_hash = %s")
                    params.append(hashed)
                    password_updated = True
                if full_name is not None:
                    updates.append("full_name = %s")
                    params.append(full_name)
                if row["role"] != 'super_admin':
                    updates.append("role = 'super_admin'")
                if activate and not row["is_active"]:
                    updates.append("is_active = TRUE")

                if updates:
                    updates.append("updated_at = %s")
                    params.append(now)
                    params.append(row["id"])
                    cur.execute(
                        f"""
                        UPDATE users
                        SET {', '.join(updates)}
                        WHERE id = %s
                        """,
                        params,
                    )
                    modified = True

        if modified:
            self._commit()
        return created, password_updated

    def authenticate(self, email: str, password: str, allowed_roles: Optional[list[str]] = None) -> AuthenticatedUser:
        normalized_email = (email or "").strip()
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, email, full_name, password_hash, role, is_active
                FROM users
                WHERE LOWER(email) = LOWER(%s)
                """,
                (normalized_email,),
            )
            row = cur.fetchone()
        if not row:
            logger.warning(
                "auth.login.fail reason=user_not_found email=%s allowed_roles=%s",
                normalized_email,
                allowed_roles,
            )
            raise InvalidCredentialsError("Invalid credentials.")
        if not verify_password(password, row["password_hash"]):
            logger.warning(
                "auth.login.fail reason=wrong_password email=%s user_id=%s role=%s",
                normalized_email,
                row["id"],
                row["role"],
            )
            raise InvalidCredentialsError("Invalid credentials.")
        if not row["is_active"]:
            logger.warning(
                "auth.login.fail reason=inactive_account email=%s user_id=%s role=%s",
                normalized_email,
                row["id"],
                row["role"],
            )
            raise InactiveAccountError("Account is inactive.")
        if allowed_roles is not None and row["role"] not in allowed_roles:
            logger.warning(
                "auth.login.fail reason=role_not_allowed email=%s user_id=%s role=%s allowed_roles=%s",
                normalized_email,
                row["id"],
                row["role"],
                allowed_roles,
            )
            raise InvalidCredentialsError("Login is restricted.")
        logger.info(
            "auth.login.success email=%s user_id=%s role=%s",
            normalized_email,
            row["id"],
            row["role"],
        )
        return AuthenticatedUser(
            id=str(row["id"]),
            email=row["email"],
            full_name=row["full_name"],
            role=row["role"] or 'user',
            is_active=bool(row["is_active"]),
        )

    def get_user_by_id(self, user_id: str) -> Optional[AuthenticatedUser]:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, email, full_name, role, is_active
                FROM users
                WHERE id = %s
                """,
                (user_id,),
            )
            row = cur.fetchone()
        if not row:
            return None
        return AuthenticatedUser(
            id=str(row["id"]),
            email=row["email"],
            full_name=row["full_name"],
            role=row["role"] or 'user',
            is_active=bool(row["is_active"]),
        )

    # --------------------------------------------------------------------- #
    # Bearer token helpers
    # --------------------------------------------------------------------- #

    def create_token(
        self,
        *,
        user_id: str,
        label: Optional[str] = None,
        ttl_hours: Optional[int] = None,
    ) -> Tuple[str, TokenMetadata]:
        token_plain, token_hash = generate_bearer_token()
        expires_at = None
        if ttl_hours and ttl_hours > 0:
            expires_at = self._now() + timedelta(hours=ttl_hours)
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO auth_tokens (user_id, token_hash, token_label, expires_at)
                VALUES (%s, %s, %s, %s)
                RETURNING id, token_label, created_at, expires_at, last_used_at, revoked_at
                """,
                (user_id, token_hash, label, expires_at),
            )
            row = cur.fetchone()
        metadata = TokenMetadata(
            id=str(row["id"]),
            label=row["token_label"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            last_used_at=row["last_used_at"],
            revoked_at=row["revoked_at"],
        )
        self._commit()
        return token_plain, metadata

    def get_token_record(self, token_id: str) -> Optional[Tuple[str, TokenMetadata]]:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, user_id, token_label, created_at, expires_at, last_used_at, revoked_at
                FROM auth_tokens
                WHERE id = %s
                """,
                (token_id,),
            )
            row = cur.fetchone()
        if not row:
            return None
        metadata = TokenMetadata(
            id=str(row["id"]),
            label=row["token_label"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            last_used_at=row["last_used_at"],
            revoked_at=row["revoked_at"],
        )
        return str(row["user_id"]), metadata

    def validate_bearer_token(self, token: str) -> Tuple[AuthenticatedUser, TokenMetadata]:
        token_hash = self._hash_token(token)
        now = self._now()
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    t.id,
                    t.user_id,
                    t.token_label,
                    t.created_at,
                    t.expires_at,
                    t.last_used_at,
                    t.revoked_at,
                    u.email,
                    u.full_name,
                    u.role,
                    u.is_active
                FROM auth_tokens t
                JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = %s
                """,
                (token_hash,),
            )
            row = cur.fetchone()

        if not row:
            raise InvalidTokenError("Token is not recognized.")
        if row["revoked_at"] is not None:
            raise InvalidTokenError("Token has been revoked.")
        if row["expires_at"] and row["expires_at"] < now:
            raise TokenExpiredError("Token has expired.")
        if not row["is_active"]:
            raise InactiveAccountError("Account is inactive.")

        metadata = TokenMetadata(
            id=str(row["id"]),
            label=row["token_label"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            last_used_at=row["last_used_at"],
            revoked_at=row["revoked_at"],
        )
        user = AuthenticatedUser(
            id=str(row["user_id"]),
            email=row["email"],
            full_name=row["full_name"],
            role=row["role"] or 'user',
            is_active=bool(row["is_active"]),
        )
        self._touch_token(metadata.id, now)
        return user, metadata

    def list_tokens_for_user(self, user_id: str, include_revoked: bool = False) -> List[TokenMetadata]:
        clauses = ["user_id = %s"]
        params: List[object] = [user_id]
        if not include_revoked:
            clauses.append("revoked_at IS NULL")
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"""
                SELECT id, token_label, created_at, expires_at, last_used_at, revoked_at
                FROM auth_tokens
                WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC
                """,
                params,
            )
            rows = cur.fetchall() or []
        return [
            TokenMetadata(
                id=str(row["id"]),
                label=row["token_label"],
                created_at=row["created_at"],
                expires_at=row["expires_at"],
                last_used_at=row["last_used_at"],
                revoked_at=row["revoked_at"],
            )
            for row in rows
        ]

    def revoke_token(self, token_id: str, *, user_id: Optional[str] = None, allow_admin_override: bool = False) -> bool:
        now = self._now()
        clauses = ["id = %s", "revoked_at IS NULL"]
        params: List[object] = [token_id]
        if not allow_admin_override:
            if user_id is None:
                raise ValueError("user_id is required when admin override is disabled")
            clauses.append("user_id = %s")
            params.append(user_id)
        with self.conn.cursor() as cur:
            cur.execute(
                f"""
                UPDATE auth_tokens
                SET revoked_at = %s
                WHERE {' AND '.join(clauses)}
                """,
                [now, *params],
            )
            updated = cur.rowcount > 0
        if updated:
            self._commit()
        return updated

    # --------------------------------------------------------------------- #
    # Refresh token helpers
    # --------------------------------------------------------------------- #

    def create_refresh_token(
        self,
        *,
        user_id: str,
        ttl_days: int = 30,
        family_id: Optional[str] = None,
    ) -> Tuple[str, str]:
        """
        Create a refresh token for the given user.

        Args:
            user_id: Owner of the token.
            ttl_days: Lifetime in days.
            family_id: Reuse an existing family (for rotation). If None a new family is started.

        Returns:
            (plaintext_token, family_id)
        """
        token_plain, token_hash = generate_bearer_token()
        fam = family_id or str(_uuid.uuid4())
        expires_at = self._now() + timedelta(days=ttl_days)
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO refresh_tokens (user_id, token_hash, family_id, expires_at)
                VALUES (%s, %s, %s, %s)
                """,
                (user_id, token_hash, fam, expires_at),
            )
        self._commit()
        return token_plain, fam

    def rotate_refresh_token(
        self,
        token: str,
        *,
        access_ttl_hours: Optional[int] = None,
        refresh_ttl_days: int = 30,
    ) -> Tuple[AuthenticatedUser, str, str, str]:
        """
        Validate and rotate a refresh token (single-use rotation).

        Returns:
            (user, new_access_token_plain, new_refresh_token_plain, family_id)

        Raises:
            RefreshTokenReuseError — if the token was already used (replay attack detection).
                                     The entire family is revoked in this case.
            InvalidTokenError      — if the token is unknown or revoked.
            TokenExpiredError       — if the token has expired.
            InactiveAccountError   — if the user's account is inactive.
        """
        from src.exceptions import RefreshTokenReuseError

        token_hash = self._hash_token(token)
        now = self._now()

        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                    r.id, r.user_id, r.family_id, r.expires_at,
                    r.used_at, r.revoked_at,
                    u.email, u.full_name, u.role, u.is_active
                FROM refresh_tokens r
                JOIN users u ON u.id = r.user_id
                WHERE r.token_hash = %s
                """,
                (token_hash,),
            )
            row = cur.fetchone()

        if not row:
            raise InvalidTokenError("Refresh token is not recognized.")
        if row["revoked_at"] is not None:
            raise InvalidTokenError("Refresh token has been revoked.")

        # --- Replay detection: token already used → revoke entire family ---
        if row["used_at"] is not None:
            self._revoke_refresh_family(row["family_id"])
            raise RefreshTokenReuseError(
                "Refresh token reuse detected; all tokens in this session have been revoked."
            )

        if row["expires_at"] and row["expires_at"] < now:
            raise TokenExpiredError("Refresh token has expired.")
        if not row["is_active"]:
            raise InactiveAccountError("Account is inactive.")

        user = AuthenticatedUser(
            id=str(row["user_id"]),
            email=row["email"],
            full_name=row["full_name"],
            role=row["role"] or "user",
            is_active=bool(row["is_active"]),
        )
        family_id = str(row["family_id"])

        # Mark old refresh token as used
        with self.conn.cursor() as cur:
            cur.execute(
                "UPDATE refresh_tokens SET used_at = %s WHERE id = %s",
                (now, row["id"]),
            )
        self._commit()

        # Issue new access token
        new_access_plain, _ = self.create_token(
            user_id=user.id,
            label="refresh-rotated",
            ttl_hours=access_ttl_hours,
        )

        # Issue new refresh token in the same family
        new_refresh_plain, _ = self.create_refresh_token(
            user_id=user.id,
            ttl_days=refresh_ttl_days,
            family_id=family_id,
        )

        return user, new_access_plain, new_refresh_plain, family_id

    def revoke_refresh_tokens_for_user(self, user_id: str) -> int:
        """Revoke all active refresh tokens for a user."""
        now = self._now()
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE refresh_tokens
                SET revoked_at = %s
                WHERE user_id = %s AND revoked_at IS NULL
                """,
                (now, user_id),
            )
            count = cur.rowcount
        self._commit()
        return count

    def _revoke_refresh_family(self, family_id: str) -> None:
        """Revoke every refresh token in the given family (theft response)."""
        now = self._now()
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE refresh_tokens
                SET revoked_at = %s
                WHERE family_id = %s AND revoked_at IS NULL
                """,
                (now, family_id),
            )
        self._commit()

    # --------------------------------------------------------------------- #
    # Internal helpers
    # --------------------------------------------------------------------- #

    def _touch_token(self, token_id: str, timestamp: datetime) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                UPDATE auth_tokens
                SET last_used_at = %s
                WHERE id = %s
                """,
                (timestamp, token_id),
            )
        self._commit()

    @staticmethod
    def _hash_token(token: str) -> str:
        from src.security import hash_token  # Local import to avoid cycles

        return hash_token(token)

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    def _commit(self) -> None:
        try:
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

@contextmanager
def auth_service() -> ContextManager[AuthService]:
    """Get a database-backed AuthService instance."""
    from src.db_pool import get_connection
    try:
        with get_connection() as conn:
            yield AuthService(conn)
    except Exception as exc:
        # If pool is unavailable, surface as auth backend error
        if "pool" in str(exc).lower() or "dsn" in str(exc).lower():
            raise AuthBackendUnavailableError(str(exc)) from exc
        raise