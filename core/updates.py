"""Is there a newer Lite? Asks GitHub for the latest release, at most twice a day, and never blocks anything on it.

The only thing sent is an ordinary request for the public release list (no ID, nothing about you); Settings has a
switch to turn it off.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

from core.version import __version__

logger = logging.getLogger("Updates")

REPO = "TheVibeCheckProject/AlwaysOnAgent-Lite"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
CHECK_EVERY = 12 * 3600
RETRY_AFTER_FAILURE = 3600

_lock = threading.Lock()
_cache: Dict[str, Any] = {"at": 0.0, "ok": False, "latest": None, "url": RELEASES_PAGE}


def parse_version(text: str) -> Optional[Tuple[int, ...]]:
    """"v1.2.3" or "1.2" -> (1, 2, 3) / (1, 2, 0). None for anything else (a pre-release like 1.3.0-beta isn't offered)."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", (text or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def is_newer(latest: str, current: str = __version__) -> bool:
    a, b = parse_version(latest), parse_version(current)
    return bool(a and b and a > b)


def _fetch_latest() -> Tuple[str, str]:
    req = urllib.request.Request(LATEST_URL, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"AlwaysOnAgent-Lite/{__version__}",     # GitHub refuses requests without one
    })
    with urllib.request.urlopen(req, timeout=6) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("draft") or data.get("prerelease"):
        raise ValueError("latest release is a draft or pre-release")
    return str(data.get("tag_name") or ""), str(data.get("html_url") or RELEASES_PAGE)


def check(force: bool = False) -> Dict[str, Any]:
    """{"version", "latest", "update_available", "url", "checked"}. Cached; a failed check is retried after an hour
    and reads as "no update", never as an error the user has to deal with."""
    with _lock:
        age = time.time() - _cache["at"]
        fresh = age < (CHECK_EVERY if _cache["ok"] else RETRY_AFTER_FAILURE)
        if force or not fresh:
            try:
                tag, url = _fetch_latest()
                _cache.update(at=time.time(), ok=True, latest=tag.lstrip("v") or None, url=url)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    # No releases yet (or the repo is private, which GitHub also answers with 404): nothing newer
                    _cache.update(at=time.time(), ok=True, latest=None, url=RELEASES_PAGE)
                else:
                    logger.info("Couldn't check for a new version: %s", e)
                    _cache.update(at=time.time(), ok=False)
            except Exception as e:
                logger.info("Couldn't check for a new version: %s", e)
                _cache.update(at=time.time(), ok=False)
        latest = _cache["latest"]
        return {
            "version": __version__,
            "latest": latest,
            "update_available": bool(latest and is_newer(latest)),
            "url": _cache["url"],
            "checked": _cache["ok"],
        }
