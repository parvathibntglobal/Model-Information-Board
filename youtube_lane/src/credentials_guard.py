from __future__ import annotations

import os
import hashlib
import shutil
from pathlib import Path
from typing import Optional

from src.settings_provider import get_secret


def _compute_credentials_hash(email: Optional[str], password: Optional[str]) -> Optional[str]:
    """
    One-way fingerprint of current YT credentials. Never stores plaintext.
    """
    e = (email or "").strip()
    p = (password or "").strip()
    if not e or not p:
        return None
    data = f"{e}\n{p}".encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _fingerprint_file(persistent_context_dir: Path) -> Path:
    return persistent_context_dir / ".yt_creds_fingerprint"


def _read_previous_hash(persistent_context_dir: Path) -> Optional[str]:
    try:
        return _fingerprint_file(persistent_context_dir).read_text(encoding="utf-8").strip()
    except Exception:
        return None


def maybe_reset_profile(persistent_context_dir: Path, storage_state_path: Optional[Path] = None) -> bool:
    """
    Ensure the Playwright user-data directory matches the currently configured YouTube credentials.
    Resets only when the stored fingerprint exists and differs, or when explicitly forced by env.

    Behavior changes:
    - Does NOT reset merely due to missing fingerprint (prevents wiping profile every run).
    - Respects YT_RESET_PROFILE=true to force a one-off manual reset if needed.
    """
    try:
        # Optional manual override to force reset (e.g., when rotating accounts)
        force_reset = str(os.getenv("YT_RESET_PROFILE", "false")).lower() in {"1", "true", "yes", "on"}
        if force_reset:
            _wipe_dir_and_state(persistent_context_dir, storage_state_path)
            return True

        email = get_secret("YT_EMAIL")
        password = get_secret("YT_PASSWORD")
        current_hash = _compute_credentials_hash(email, password)
        if current_hash is None:
            # No usable creds configured; do not attempt reset
            return False

        prev_hash = _read_previous_hash(persistent_context_dir)

        # Reset only when we have a previous fingerprint and it differs
        if prev_hash is not None and prev_hash != current_hash:
            _wipe_dir_and_state(persistent_context_dir, storage_state_path)
            return True

        # Otherwise keep existing profile as-is
        return False
    except Exception:
        # Defensive: never block collectors on reset checks
        return False


def _wipe_dir_and_state(persistent_context_dir: Path, storage_state_path: Optional[Path]) -> None:
    try:
        if persistent_context_dir.exists():
            shutil.rmtree(persistent_context_dir, ignore_errors=True)
    except Exception:
        pass
    try:
        persistent_context_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    if storage_state_path is not None:
        try:
            if storage_state_path.exists():
                storage_state_path.unlink()
        except Exception:
            pass


def force_reset_yt_profile() -> bool:
    """
    Force reset YouTube authentication profile when credentials are updated via API.
    Resolves the persistent context directory path and wipes it along with the session file.
    Returns True if reset was performed, False otherwise.
    """
    try:
        # Resolve persistent context directory the same way YouTubeLogin does
        persistent_context_dir: Path
        env_value = os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR")
        if env_value:
            persistent_context_dir = Path(env_value).expanduser().resolve()
        else:
            persistent_context_dir = Path("data/yt_profile").resolve()
        
        # Resolve storage state path
        storage_state_path_str = os.getenv("YT_STORAGE_STATE_PATH", "youtube_session.json").strip()
        storage_state_path = Path(storage_state_path_str).resolve() if storage_state_path_str else None
        
        # Wipe the profile directory and session file
        _wipe_dir_and_state(persistent_context_dir, storage_state_path)
        return True
    except Exception:
        # Defensive: never block API calls on reset attempts
        return False