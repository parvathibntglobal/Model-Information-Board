import logging  # PORT FIX #22: for _resolve_via_rapidapi's warnings
import re
import json
import subprocess
import threading
import time
from functools import lru_cache
from typing import Iterable, List, Optional, Tuple
import urllib.request
import urllib.error


UC_ID_RE = re.compile(r"^UC[0-9A-Za-z_-]{22}$")


def is_uc_id(value: Optional[str]) -> bool:
    """Return True if value looks like a canonical YouTube channel UC id."""
    if not value:
        return False
    return bool(UC_ID_RE.match(value.strip()))


def _normalize_handle(identifier: str) -> str:
    s = (identifier or "").strip()
    if not s:
        return s
    # If it's a full URL, leave it to the resolver caller
    if "://" in s or "youtube.com" in s or "youtu.be" in s:
        return s
    # Ensure single leading '@'
    while s.startswith("@@"):
        s = s[1:]
    return s if s.startswith("@") else f"@{s}"


def _handle_from_identifier(ident: str) -> Optional[str]:
    """PORT FIX #22: '@x', 'x' or a youtube.com/@x URL -> '@x'; any other URL -> None."""
    s = (ident or "").strip()
    if "://" in s or "youtube.com" in s or "youtu.be" in s:
        if "/@" not in s:
            return None
        s = "@" + s.split("/@", 1)[1].split("/")[0].split("?")[0]
    h = _normalize_handle(s)
    return h if len(h) > 1 else None


def _resolve_via_rapidapi(ident: str, timeout_sec: float) -> Optional[str]:
    """PORT FIX #22: handle -> UC id through the team's RapidAPI channel client.

    Accepts the answer only when channelId is a UC id and channelHandle equals
    the handle asked for (case-folded). Logs and returns None otherwise.
    """
    log = logging.getLogger(__name__)
    handle = _handle_from_identifier(ident)
    if not handle:
        log.warning("channel_id_resolver.unresolved identifier=%s reason=not_a_handle", ident)
        return None
    from src.services.rapidapi_channel_client import get_channel_details_sync

    res = get_channel_details_sync(handle, timeout_sec=timeout_sec)
    data = res.get("data") if isinstance(res, dict) else None
    if not (isinstance(res, dict) and res.get("ok") and isinstance(data, dict)):
        log.warning(
            "channel_id_resolver.unresolved identifier=%s reason=lookup_failed status=%s error=%s",
            ident, (res or {}).get("status_code"), (res or {}).get("error"),
        )
        return None
    uc = data.get("channelId")
    got = str(data.get("channelHandle") or "")
    if not is_uc_id(uc) or got.casefold() != handle.casefold():
        log.warning(
            "channel_id_resolver.unresolved identifier=%s reason=answer_mismatch asked=%s got_handle=%s got_id=%s",
            ident, handle, got, uc,
        )
        return None
    return uc


class ChannelIdResolver:
    """
    Resolve canonical UC channel IDs from inputs that can be:
      - UC… id (returns as-is)
      - @handle (e.g., @ReinikeAI)
      - A YouTube channel/user URL

    Primary implementation scrapes the channel About page HTML to extract the UC… id
    (handles cases where yt-dlp may miss). If that fails, falls back to yt-dlp JSON:
      `yt-dlp --ignore-errors --playlist-items 1 --dump-single-json -q <url>`
    and extracts `.channel_id`. Finally falls back to the print interface:
      `yt-dlp --playlist-items 1 --print channel_id --no-warnings -q <url>`
    Includes simple in-memory caching and retry with backoff.
    """

    def __init__(
        self,
        yt_dlp_bin: str = "yt-dlp",
        max_retries: int = 3,
        base_backoff_sec: float = 0.8,
        timeout_sec: float = 30.0,
    ):
        self.yt_dlp_bin = yt_dlp_bin
        self.max_retries = max_retries
        self.base_backoff_sec = base_backoff_sec
        self.timeout_sec = timeout_sec
        self._lock = threading.Lock()

    @staticmethod
    @lru_cache(maxsize=4096)
    def _cached_resolve_tuple(key: Tuple[str, str, int, float, float]) -> Optional[str]:
        """
        LRU cached resolution. Key parts: (yt_dlp_bin, input, max_retries, base_backoff_sec, timeout_sec)
        """
        yt_dlp_bin, identifier, max_retries, base_backoff_sec, timeout_sec = key
        return ChannelIdResolver._resolve_uncached(yt_dlp_bin, identifier, max_retries, base_backoff_sec, timeout_sec)

    @staticmethod
    def _resolve_uncached(
        yt_dlp_bin: str,
        identifier: str,
        max_retries: int,
        base_backoff_sec: float,
        timeout_sec: float,
    ) -> Optional[str]:
        ident = (identifier or "").strip()
        if not ident:
            return None

        # Already a UC id
        if is_uc_id(ident):
            return ident

        # PORT FIX (team defect #22, 2026-12-11; anooj: "Yes please"): the
        # strategies below are NOT USED. Strategy 1 fetches youtube.com with a
        # browser User-Agent (our 2026-12-09 decision: no disguise) and takes
        # the FIRST UC-shaped string anywhere in the page, which is often not
        # the channel's id: 50 of 192 channel ids our two subscriptions runs
        # stored do not exist (official API, 2026-12-11). Strategies 2-3 run
        # yt-dlp. Instead the handle goes to the team's own RapidAPI client,
        # /channel/about with forUsername (rapidapi_channel_client._params),
        # whose answers were right for 24 of 24 handles in Home run 2. An
        # answer is accepted only when it is a UC id AND its channelHandle is
        # the handle asked for; anything else resolves to None, and the
        # callers skip that channel rather than store a wrong id.
        return _resolve_via_rapidapi(ident, timeout_sec)

        # Build a URL for @handle
        url = ident
        if ident.startswith("@") and "://" not in ident:
            # Strip leading '@'
            url = f"https://www.youtube.com/{ident}"

        # If it's not clearly a URL, attempt to coerce to handle URL
        if "://" not in url and "youtube.com" not in url and "youtu.be" not in url:
            norm = _normalize_handle(url)
            url = f"https://www.youtube.com/{norm}"

        # Try strategies with retries (HTML -> yt-dlp JSON -> yt-dlp print)
        last_err = None
        for attempt in range(max_retries):
            try:
                # 1) Preferred: HTML scrape of the About page (curl|grep equivalent)
                about_url = url.rstrip("/") + "/about" if "/about" not in url else url
                try:
                    req = urllib.request.Request(
                        about_url,
                        headers={
                            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                        html = resp.read().decode("utf-8", errors="ignore")
                        m = re.search(r"UC[0-9A-Za-z_-]{22}", html)
                        if m and is_uc_id(m.group(0)):
                            return m.group(0)
                except Exception:
                    # Continue to JSON path
                    pass

                # 2) Next: yt-dlp JSON output path
                cmd_json = [
                    yt_dlp_bin,
                    "--ignore-errors",
                    "--playlist-items", "1",
                    "--dump-single-json",
                    "-q",
                    url,
                ]
                cp = subprocess.run(
                    cmd_json,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=timeout_sec,
                )
                stdout = (cp.stdout or "").strip()
                stderr = (cp.stderr or "").strip()

                if stdout:
                    try:
                        payload = json.loads(stdout)
                        ch_id = payload.get("channel_id")
                        if ch_id and is_uc_id(ch_id):
                            return ch_id
                    except json.JSONDecodeError:
                        pass

                # 3) Finally: yt-dlp print interface
                cmd_print = [
                    yt_dlp_bin,
                    "--playlist-items", "1",
                    "--print", "channel_id",
                    "--no-warnings",
                    "-q",
                    url,
                ]
                cp2 = subprocess.run(
                    cmd_print,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=timeout_sec,
                )
                stdout2 = (cp2.stdout or "").strip()
                stderr2 = (cp2.stderr or "").strip()

                # yt-dlp sometimes prints extra lines; pick first UC-looking token
                for line in stdout2.splitlines():
                    line = line.strip()
                    if is_uc_id(line):
                        return line

                # Fallback: scan combined output just in case
                for token in re.findall(r"UC[0-9A-Za-z_-]{22}", stdout2 + "\n" + stderr2):
                    if is_uc_id(token):
                        return token

                last_err = RuntimeError(
                    f"no UC id via HTML/JSON/print (json_rc={cp.returncode}, print_rc={cp2.returncode})"
                )
            except subprocess.TimeoutExpired as e:
                last_err = e
            except FileNotFoundError as e:
                # yt-dlp not installed / not on PATH
                return None
            except Exception as e:
                last_err = e

            # backoff before next attempt
            time.sleep(base_backoff_sec * (2 ** attempt))

        return None

    def resolve_uc_from_identifier(self, identifier: str) -> Optional[str]:
        """Resolve UC id from identifier; returns None if not resolvable."""
        key = (self.yt_dlp_bin, identifier, self.max_retries, self.base_backoff_sec, self.timeout_sec)
        return self._cached_resolve_tuple(key)

    def resolve_batch(self, identifiers: Iterable[str]) -> List[Tuple[str, Optional[str]]]:
        out: List[Tuple[str, Optional[str]]] = []
        for ident in identifiers:
            out.append((ident, self.resolve_uc_from_identifier(ident)))
        return out
