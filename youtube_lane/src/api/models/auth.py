from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, EmailStr, model_validator

class LoginRequest(BaseModel):
    # Allow local emails like "user@local" (no dot required in domain)
    email: str = Field(..., min_length=3, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(..., min_length=1)
    token_label: Optional[str] = Field(None, alias="tokenLabel", max_length=255)
    ttl_hours: Optional[int] = Field(None, alias="ttlHours", ge=0)
    migrate_from_guest_token: Optional[str] = Field(None, alias="migrateFromGuestToken", min_length=1)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

class SignupRequest(BaseModel):
    # Accept either "username" or fallback to "name" (from client) and derive a username
    username: Optional[str] = Field(None, min_length=3, max_length=30, pattern=r"^[A-Za-z0-9._-]+$")
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    email: EmailStr
    password: str = Field(..., min_length=8)
    token_label: Optional[str] = Field(None, alias="tokenLabel", max_length=255)
    ttl_hours: Optional[int] = Field(None, alias="ttlHours", ge=0)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _map_name_to_username(cls, data):
        # If the client sent "name" but not "username", generate a safe username
        if isinstance(data, dict):
            username = (data.get("username") or "").strip()
            if not username:
                raw_name = (data.get("name") or "").strip()
                if raw_name:
                    # Keep only allowed characters [A-Za-z0-9._-], lowercased
                    safe = "".join(ch for ch in raw_name if ch.isalnum() or ch in "._-").lower()
                    if not safe:
                        safe = "user"
                    if len(safe) < 3:
                        safe = (safe + "123")[:3]
                    data["username"] = safe
        return data

class GuestLoginRequest(BaseModel):
    token_label: Optional[str] = Field(None, alias="tokenLabel", max_length=255)
    ttl_hours: Optional[int] = Field(None, alias="ttlHours", ge=0)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

class TokenRevokeRequest(BaseModel):
    reason: Optional[str] = None
    admin_override: bool = Field(False, alias="adminOverride")

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., alias="currentPassword", min_length=1)
    new_password: str = Field(..., alias="newPassword", min_length=8)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

class EditProfileRequest(BaseModel):
    email: Optional[EmailStr] = None
    full_name: Optional[str] = Field(None, alias="fullName", min_length=1, max_length=255)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, pattern=r"^[^@\s]+@[^@\s]+$")

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=1)
    new_password: str = Field(..., alias="newPassword", min_length=8)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)


class GoogleAuthRequest(BaseModel):
    id_token: str = Field(..., alias="idToken", min_length=1)
    migrate_from_guest_token: Optional[str] = Field(
        None, alias="migrateFromGuestToken", min_length=1
    )

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., alias="refreshToken", min_length=1)

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)