from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from .exceptions import AuthenticationRequiredError


def recover_authentication(
    *,
    reason: str,
    persistent_context_dir: Path,
    headless: bool,
    env_file: Optional[Path | str] = None,
) -> None:
    """Invoke the login bootstrap in a separate process to refresh the authenticated YouTube session.
    
    Always forces reauthentication to ensure fresh login with current credentials from DB/env.
    This is called when authentication fails, so we should always perform a fresh login.
    """
    # PORT FIX: no automatic sign-in in this lane. The team's bootstrap runs
    # src/youtube_login.py, which signs in through Playwright with stored
    # credentials and the flag that hides automation; neither is ported
    # (decided 2026-12-09). A signed-out profile stops the run here, and a
    # person signs in with port/youtube_login.py. The code below is kept
    # unchanged and does not run.
    raise AuthenticationRequiredError(
        f"YouTube profile is signed out ({reason}). Sign in by hand: "
        f"port/youtube_login.py (profile {persistent_context_dir})"
    )
    script = (
        "import os\n"
        "from pathlib import Path\n"
        "from src.youtube_login import YouTubeLogin\n"
        f"env_file = Path(r\"{str(env_file)}\") if {env_file is not None} else None\n"
        # Always force reauth when recovering from authentication failure
        # Explicitly run headful for reliability across consent/interstitials
        f"login = YouTubeLogin(env_file=env_file, persistent_context_dir=Path(r\"{persistent_context_dir}\"), force_reauth=True, headless=False)\n"
        "login.login()\n"
    )
    env = os.environ.copy()
    env["PLAYWRIGHT_PERSISTENT_CONTEXT_DIR"] = str(persistent_context_dir)
    # Decide how to run the bootstrap on this host:
    # - Prefer headful when a DISPLAY is available (more stable on Google interstitials)
    # - If no DISPLAY but xvfb-run exists, wrap the process to simulate an X server
    # - Otherwise fall back to headless
    try:
        import shutil as _shutil  # local import to avoid global dependency at import time
        import platform as _platform
        platform_system = _platform.system()
        has_display = bool(os.environ.get("DISPLAY"))
        supports_xvfb = (platform_system == "Linux") and (_shutil.which("xvfb-run") is not None)
    except Exception:
        platform_system = ""
        has_display = False
        supports_xvfb = False

    # Build the command
    cmd = [sys.executable, "-c", script]

    # Always run headful for authentication bootstrap for reliability across interstitials/consent flows
    if platform_system == "Linux" and (not has_display) and supports_xvfb:
        env["PLAYWRIGHT_HEADLESS"] = "false"
        cmd = ["xvfb-run", "-a", "--server-args=-screen 0 1280x720x24"] + cmd
    else:
        env["PLAYWRIGHT_HEADLESS"] = "false"

    # Increase robustness for slower networks during bootstrap
    env.setdefault("YT_LOGIN_AVATAR_TIMEOUT_MS", "25000")
    env.setdefault("YT_LOGIN_POST_FLOW_MAX_MS", "90000")

    # Capture stdout/stderr so operator can see exactly what the login subprocess did.
    # Tee through the parent logger too — subprocess runs with its own stdout which would
    # otherwise be invisible in the main backend log.
    import logging as _logging
    _logger = _logging.getLogger("yt.auth_recovery")
    _logger.info(
        "recover_authentication: launching login subprocess | reason=%s | context_dir=%s | "
        "platform=%s headless_env=%s",
        reason,
        str(persistent_context_dir),
        platform_system,
        env.get("PLAYWRIGHT_HEADLESS"),
    )
    try:
        completed = subprocess.run(
            cmd,
            check=False,  # we handle exit code manually so we can log output before raising
            env=env,
            cwd=str(Path.cwd()),
            capture_output=True,
            text=True,
            timeout=int(os.getenv("YT_LOGIN_SUBPROCESS_TIMEOUT_SEC", "300")),
        )
        # Always log subprocess stdout/stderr — even on success this gives visibility into MFA/consent flow
        stdout_tail = (completed.stdout or "").strip().splitlines()[-40:]
        stderr_tail = (completed.stderr or "").strip().splitlines()[-40:]
        if stdout_tail:
            _logger.info("login subprocess stdout (last %d lines):", len(stdout_tail))
            for line in stdout_tail:
                _logger.info("  [login.stdout] %s", line)
        if stderr_tail:
            _logger.info("login subprocess stderr (last %d lines):", len(stderr_tail))
            for line in stderr_tail:
                _logger.info("  [login.stderr] %s", line)
        if completed.returncode != 0:
            raise AuthenticationRequiredError(
                f"Automatic login bootstrap failed (exit code {completed.returncode}). {reason}. "
                f"Check [login.stderr] above for the underlying error."
            )
        _logger.info("login subprocess exited successfully (exit code 0)")
    except subprocess.TimeoutExpired as exc:
        raise AuthenticationRequiredError(
            f"Automatic login bootstrap timed out after {exc.timeout}s. {reason}. "
            f"If running in manual mode (no YT_EMAIL/YT_PASSWORD), set YT_LOGIN_SUBPROCESS_TIMEOUT_SEC "
            f"to a higher value (>= YT_LOGIN_MANUAL_TIMEOUT_MS/1000)."
        ) from exc
    except AuthenticationRequiredError:
        raise
    except Exception as exc:  # pragma: no cover - defensive guard
        raise AuthenticationRequiredError(
            f"Automatic login bootstrap encountered an unexpected error: {exc}. {reason}"
        ) from exc