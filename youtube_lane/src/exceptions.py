"""Custom exception types used across the YouTube Video Collection project."""

class AuthenticationRequiredError(RuntimeError):
    """Raised when an authenticated YouTube session is required to proceed."""


class AuthServiceError(RuntimeError):
    """Base exception for authentication service failures."""


class AuthBackendUnavailableError(AuthServiceError):
    """Raised when the authentication backend (database) is not available."""


class InvalidCredentialsError(AuthServiceError):
    """Raised when supplied credentials are invalid."""


class InactiveAccountError(AuthServiceError):
    """Raised when a user account is inactive or disabled."""


class InvalidTokenError(AuthServiceError):
    """Raised when a bearer token is not recognized or has been revoked."""


class TokenExpiredError(AuthServiceError):
    """Raised when a bearer token is expired."""


class RefreshTokenReuseError(AuthServiceError):
    """Raised when a refresh token is replayed after rotation (possible theft)."""