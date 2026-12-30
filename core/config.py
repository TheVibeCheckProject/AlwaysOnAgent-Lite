"""Configuration management for AlwaysOnAgent Lite."""
from __future__ import annotations

import copy
import json
import logging
import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

logger = logging.getLogger("Config")

# App config directory in User's Home folder
CONFIG_DIR = Path(os.environ.get("ALWAYSON_HOME", Path.home() / ".alwayson_lite"))
CONFIG_FILE = CONFIG_DIR / "config.json"
DATA_DIR = CONFIG_DIR / "data"

DEFAULT_CONFIG: Dict[str, Any] = {
    "configured": False,
    "user_name": "Friend",
    "assistant_name": "Nova",
    "gemini_api_key": "",
    "groq_api_key": "",
    "primary_model": "gemini-3.5-flash-lite",
    "host": "0.0.0.0",
    "port": 8080,
    "pair_token": "",
    "phone_access": False,      # Lite listens for phones only once you turn this on (setup's Phone step, Connect Phone)
    "minimize_to_tray": True,
    "check_for_updates": True,  # ask GitHub for a newer release, twice a day at most (core/updates.py)
    # "Where is…?": a hotkey from any app, then the plane circles what you asked about (docs/dev/FEATURE_POINT_ME.md).
    # agreed: the privacy note was read (nothing is read from the screen before that)
    # button: the plane at the edge of the screen (core/plane_button.py)
    "point_me": {"enabled": True, "hotkey": "ctrl+alt+space", "agreed": False, "button": True,
                 "aloud": False, "voice": "", "speed": "normal"},
    # "Fill in the form": the user's details, filled into form boxes by the bar.
    # Empty by default; the owner fills them in, or the agent chat learns them.
    # Never a password, and the form is never submitted.
    "profile": {
        "full_name": "", "first_name": "", "last_name": "", "middle_name": "",
        "email": "", "phone": "", "address": "", "city": "", "state": "", "zip": "",
        "country": "", "dob": "", "company": "", "nickname": "",
    },
    "theme": "dark",
    "use_semantic_memory": False,
    "embedding_model": "all-minilm",
    "google_oauth": {
        "client_id": "",
        "client_secret": "",
        "project_id": "",
    },
    "integrations": {
        "google": {
            "enabled": False,
            "client_id": "",
            "client_secret": "",
        },
        "local_files": {"enabled": False},
        "proactive": {"enabled": True},
    },
}


def get_data_dir() -> Path:
    """Ensure and return local data directory for sqlite database and logs."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


# One lock for every read and write of config.json in this process. Many threads use it (each request, the proactive
# loop, the hotkey bar); before this a read that landed mid-write saw a half-written file, fell back to the defaults
# and saved them, wiping the API keys and the pairing token.
_lock = threading.RLock()


def _defaults() -> Dict[str, Any]:
    return copy.deepcopy(DEFAULT_CONFIG)          # never hand out the shared nested dicts


def _merge(loaded: Dict[str, Any]) -> Dict[str, Any]:
    """The defaults, with what's saved on top. One level deep, so a setting added in a newer version (a new profile
    field, say) appears in an older config.json too."""
    cfg = _defaults()
    for key, value in loaded.items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key] = {**cfg[key], **value}
        else:
            cfg[key] = value
    return cfg


def _read_file() -> Optional[Dict[str, Any]]:
    """config.json as saved, or None if there isn't one. A file that isn't valid JSON is moved aside (kept, for
    recovery) and treated as missing; a file that can't be opened right now (antivirus, say) is retried, then the
    error is raised, never quietly swapped for the defaults."""
    for attempt in range(5):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                text = f.read()
            break
        except FileNotFoundError:
            return None
        except OSError:
            if attempt == 4:
                raise
            time.sleep(0.05)
    try:
        loaded = json.loads(text)
        if not isinstance(loaded, dict):
            raise ValueError("config.json doesn't hold an object")
        return loaded
    except ValueError as e:
        aside = CONFIG_FILE.with_name(f"config.json.corrupt-{int(time.time())}")
        logger.error("config.json couldn't be read (%s); moved it to %s and started from the defaults", e, aside)
        try:
            os.replace(CONFIG_FILE, aside)
        except OSError:
            pass
        return None


def _write_file(cfg: Dict[str, Any]) -> None:
    """Writes to a temporary file, then swaps it in: a reader sees the old file or the new one, never half of one, and
    a crash or power cut mid-save leaves the old file whole."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_name(f"config.json.{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(5):
        try:
            os.replace(tmp, CONFIG_FILE)
            return
        except PermissionError:                   # Windows: another program has config.json open this instant
            if attempt == 4:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.05)


def _load_saved() -> Dict[str, Any]:
    """The settings as saved (no environment overrides), creating the file with a pairing token if there's none."""
    with _lock:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg = _merge(_read_file() or {})
        # Ensure a random pairing token exists
        if not cfg.get("pair_token"):
            cfg["pair_token"] = secrets.token_hex(16)
            _write_file(cfg)
        return cfg


def load_config() -> Dict[str, Any]:
    """Load configuration from disk, creating defaults if not present. Environment variables (GEMINI_API_KEY and so
    on) override what's saved; they're never written to the file."""
    cfg = _load_saved()

    # Allow environment variable overrides
    if os.environ.get("GEMINI_API_KEY"):
        cfg["gemini_api_key"] = os.environ["GEMINI_API_KEY"]
    if os.environ.get("GROQ_API_KEY"):
        cfg["groq_api_key"] = os.environ["GROQ_API_KEY"]
    if os.environ.get("GOOGLE_BUILTIN_CLIENT_ID") or os.environ.get("GOOGLE_CLIENT_ID"):
        cfg.setdefault("google_oauth", {})["client_id"] = (
            os.environ.get("GOOGLE_BUILTIN_CLIENT_ID") or os.environ.get("GOOGLE_CLIENT_ID", "")
        )
    if os.environ.get("GOOGLE_BUILTIN_CLIENT_SECRET") or os.environ.get("GOOGLE_CLIENT_SECRET"):
        cfg.setdefault("google_oauth", {})["client_secret"] = (
            os.environ.get("GOOGLE_BUILTIN_CLIENT_SECRET") or os.environ.get("GOOGLE_CLIENT_SECRET", "")
        )

    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    """Save configuration dictionary to disk. To change a setting, prefer `editing_config()`: a load followed by a
    save here can lose a change another thread saved in between."""
    with _lock:
        _write_file(cfg)


@contextmanager
def editing_config() -> Iterator[Dict[str, Any]]:
    """Read, change, save, with no other change slipping in between:

        with editing_config() as cfg:
            cfg["phone_access"] = True
    """
    with _lock:
        cfg = _load_saved()
        yield cfg
        _write_file(cfg)


def is_onboarded(cfg: Optional[Dict[str, Any]] = None) -> bool:
    """Return True if at least one LLM key is configured and onboarding completed."""
    if cfg is None:
        cfg = load_config()
    has_key = bool(cfg.get("gemini_api_key") or cfg.get("groq_api_key"))
    return bool(cfg.get("configured") and has_key)
