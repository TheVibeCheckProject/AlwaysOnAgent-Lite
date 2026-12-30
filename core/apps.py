"""The apps in the Start menu: finding one by the name someone says, and opening it.

Read from the shell's Apps folder (shell:AppsFolder), the same list the Start menu shows: desktop programs and Store
apps alike, each with an ID that opens it ("Microsoft.WindowsNotepad_8wekyb3d8bbwe!App"). Reading it takes ~1.5 s, so
it's read once in the background when "Where is…?" starts and again only when a name isn't found.
Windows-only.
"""
from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import List, Optional

logger = logging.getLogger("Apps")

REREAD_AFTER_S = 300          # a name not found re-reads the list, at most this often (a new install shows up)
# Start-menu entries that aren't the app itself
NOT_THE_APP = re.compile(r"\b(uninstall|readme|read me|help|documentation|release notes|license|website|manual|"
                         r"support|faq)\b", re.I)


@dataclass(frozen=True)
class App:
    name: str
    app_id: str


_lock = threading.Lock()
_apps: List[App] = []
_read_at = 0.0


def _read() -> List[App]:
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()                       # this may be any thread
    try:
        shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
        items = shell.NameSpace("shell:AppsFolder").Items()
        out = []
        for i in range(items.Count):
            item = items.Item(i)
            name, app_id = str(item.Name or "").strip(), str(item.Path or "").strip()
            if name and app_id and not NOT_THE_APP.search(name):
                out.append(App(name, app_id))
        return out
    finally:
        comtypes.CoUninitialize()


def installed(refresh: bool = False) -> List[App]:
    """Every app in the Start menu. Cached; `refresh` re-reads it (not more than every REREAD_AFTER_S)."""
    global _apps, _read_at
    with _lock:
        if _apps and not (refresh and time.time() - _read_at > REREAD_AFTER_S):
            return list(_apps)
        try:
            _apps = _read()
        except Exception as e:
            logger.warning("Couldn't read the Start menu's apps: %s", e)
        _read_at = time.time()
        return list(_apps)


def warm_up() -> None:
    """Reads the list in the background, so the first "open …" doesn't wait for it."""
    threading.Thread(target=installed, name="apps-warm-up", daemon=True).start()


def _norm(text: str) -> str:
    text = re.sub(r"[^a-z0-9+#]+", " ", re.sub(r"\.(?:exe|lnk)$", "", (text or "").strip().lower())).strip()
    text = re.sub(r"^(?:up\s+)?(?:(?:the|my|a|an|some|another|new|this|that)\s+)*", "", text)     # "a notepad", "up my notepad"
    return re.sub(r"\s+(?:app|application|program)$", "", text).strip()


def find(name: str, apps: Optional[List[App]] = None) -> List[App]:
    """Apps the name could mean, best first: the exact name, then names that start with it ("word" -> "Word"),
    then names containing all its words. Re-reads the Start menu once when nothing matches."""
    want = _norm(name)
    if not want:
        return []
    for attempt in range(2):
        pool = apps if apps is not None else installed(refresh=attempt == 1)
        exact = [a for a in pool if _norm(a.name) == want]
        if exact:
            return exact
        words = want.split()
        starts = [a for a in pool if _norm(a.name).startswith(want + " ")]
        within = [a for a in pool if a not in starts and all(re.search(rf"\b{re.escape(w)}\b", _norm(a.name))
                                                             for w in words)]
        found = sorted(starts, key=lambda a: len(a.name)) + sorted(within, key=lambda a: len(a.name))
        if found or apps is not None:
            return found[:4]
    return []


def open_app(app: App) -> bool:
    """Opens it the way the Start menu does. False if Windows wouldn't start it."""
    try:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app.app_id}"])
        return True
    except OSError as e:
        logger.warning("Couldn't open %s: %s", app.name, e)
        return False
