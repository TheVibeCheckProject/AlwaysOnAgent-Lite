"""Back up everything Lite knows about you to one .zip, and restore it, on this computer or a new one.

In the backup: the chat history, memories, notes, tasks, reminders and open loops (memory.db), the lessons the plane has
given (lessons/), and your settings.
Not in it: the API keys, the Google sign-in and the phone pairing code. A backup gets copied to USB sticks and cloud
drives, and those would let anyone holding it use your accounts. After restoring on a new computer, add the keys
again in Settings.
"""
from __future__ import annotations

import datetime
import json
import logging
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from typing import Any, BinaryIO, Dict, Optional

from core.config import CONFIG_DIR, editing_config, get_data_dir, load_config
from core.my_lessons import KEEP_MOST, Lessons
from core.version import __version__

logger = logging.getLogger("Backup")

FORMAT = 1
APP = "AlwaysOnAgent Lite"
MAX_BACKUP_BYTES = 1024 * 1024 * 1024        # a backup bigger than this isn't one of ours
MAX_LESSON_BYTES = 256 * 1024
NEEDED_TABLES = {"messages", "memories"}

# What a restore puts back. Everything else stays as this computer has it: keys, sign-ins, the pairing code, the
# network port, and things that need setting up on this computer first (semantic memory, Google, Point Me's consent).
RESTORED_SETTINGS = ("user_name", "assistant_name", "profile", "minimize_to_tray", "check_for_updates", "theme")
SECRET_SETTINGS = ("gemini_api_key", "groq_api_key", "pair_token")


class BackupError(ValueError):
    """The file isn't a Lite backup, or is damaged. str(e) is what to tell the user."""


def _db_path() -> Path:
    return get_data_dir() / "memory.db"


def _lessons() -> Lessons:
    return Lessons(CONFIG_DIR / "lessons")


def _without_secrets(cfg: Dict[str, Any]) -> Dict[str, Any]:
    out = json.loads(json.dumps(cfg))
    for key in SECRET_SETTINGS:
        out.pop(key, None)
    for section in (out.get("google_oauth"), (out.get("integrations") or {}).get("google")):
        if isinstance(section, dict):
            section.pop("client_secret", None)
    return out


def file_name(now: Optional[datetime.datetime] = None) -> str:
    return f"lite-backup-{(now or datetime.datetime.now()).strftime('%Y-%m-%d-%H%M')}.zip"


def create_backup(dest: Path) -> Path:
    """Writes the backup .zip to `dest`. The database is copied with SQLite's own backup, so a chat being saved at
    the same moment can't leave a half-written copy."""
    with tempfile.TemporaryDirectory(prefix="lite-backup-") as tmp:
        db_copy = Path(tmp) / "memory.db"
        src = sqlite3.connect(str(_db_path()))
        dst = sqlite3.connect(str(db_copy))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        manifest = {"app": APP, "format": FORMAT, "version": __version__,
                    "created": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
            z.writestr("settings.json", json.dumps(_without_secrets(load_config()), indent=2))
            z.write(db_copy, "memory.db")
            for name, text in _lessons().files().items():
                z.writestr(f"lessons/{name}", text)
    return dest


def _check_db(path: Path) -> None:
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("The backup's database is damaged.")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
    except sqlite3.DatabaseError as e:
        raise BackupError(f"The backup's database can't be read ({e}).") from e
    if not NEEDED_TABLES <= tables:
        raise BackupError("That database isn't from Lite.")


def restore_backup(upload: BinaryIO) -> Dict[str, Any]:
    """Checks the whole file before changing anything, keeps a copy of the current database next to it, then puts
    the backup's database and settings in place. Returns {"created", "version", "kept_copy"}."""
    with tempfile.TemporaryDirectory(prefix="lite-restore-") as tmp:
        zpath = Path(tmp) / "backup.zip"
        with open(zpath, "wb") as out:
            copied = 0
            while chunk := upload.read(1024 * 1024):
                copied += len(chunk)
                if copied > MAX_BACKUP_BYTES:
                    raise BackupError("That file is too big to be a Lite backup.")
                out.write(chunk)
        try:
            with zipfile.ZipFile(zpath) as z:
                names = set(z.namelist())
                if not {"manifest.json", "settings.json", "memory.db"} <= names:
                    raise BackupError("That file isn't a Lite backup.")
                manifest = json.loads(z.read("manifest.json"))
                settings = json.loads(z.read("settings.json"))
                if manifest.get("app") != APP:
                    raise BackupError("That file isn't a Lite backup.")
                if int(manifest.get("format", 0)) > FORMAT:
                    raise BackupError("That backup is from a newer Lite. Update Lite, then restore it.")
                if z.getinfo("memory.db").file_size > MAX_BACKUP_BYTES:
                    raise BackupError("That file is too big to be a Lite backup.")
                db_new = Path(tmp) / "memory.db"
                with z.open("memory.db") as src, open(db_new, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                lessons = [z.read(i) for i in z.infolist() if i.filename.startswith("lessons/")
                           and i.filename.endswith(".json") and i.file_size <= MAX_LESSON_BYTES][:KEEP_MOST]
        except (zipfile.BadZipFile, ValueError, KeyError) as e:
            if isinstance(e, BackupError):
                raise
            raise BackupError("That file isn't a Lite backup, or it's damaged.") from e
        if not isinstance(settings, dict):
            raise BackupError("The backup's settings can't be read.")
        _check_db(db_new)

        # The current database, kept in case this was the wrong file
        live = _db_path()
        kept = live.with_name(f"memory.before-restore-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}.db")
        if live.exists():
            src = sqlite3.connect(str(live))
            dst = sqlite3.connect(str(kept))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()

        # Into the live file (every MemoryDB call opens its own connection, so the next one sees the restored data)
        src = sqlite3.connect(str(db_new))
        dst = sqlite3.connect(str(live))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

    # Beside the ones learned here since; the same lesson is the backup's. (Older backups have none.)
    taught = sum(_lessons().put_back(text) for text in lessons)

    with editing_config() as cfg:
        for key in RESTORED_SETTINGS:
            if key in settings:
                cfg[key] = settings[key]
        point_me = settings.get("point_me")
        if isinstance(point_me, dict):
            current = dict(cfg.get("point_me") or {})
            current.update({k: point_me[k] for k in ("enabled", "hotkey") if k in point_me})
            cfg["point_me"] = current
    logger.info("Restored a backup from %s (Lite %s) with %d lessons; the old database is at %s",
                manifest.get("created"), manifest.get("version"), taught, kept)
    return {"created": manifest.get("created", ""), "version": manifest.get("version", ""),
            "kept_copy": str(kept) if kept.exists() else ""}

