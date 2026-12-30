"""Making a folder when someone says so: "create a folder", "make a folder called Recipes in my documents".

It goes where they said; otherwise in the folder they have open, or on the desktop, where it's easy to see. An existing
folder is never touched: a name that's taken is said to be taken. File Explorer then shows it, picked out.
Asked how, Lite teaches it instead (core/starters/14-new-folder.json). Windows-only.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
from typing import Dict, Optional, Tuple

from core import files

logger = logging.getLogger("Folders")

_MAKE = re.compile(r"^(?:make|create|add|start|set\s+up|put|new)\s+(?:me\s+|us\s+)?(?:(?:a|an|another|one|the|my)\s+)?"
                   r"(?P<new>new\s+|empty\s+|blank\s+)*(?:(?P<before>[^,]+?)\s+)?(?:folder|directory)\b\s*(?P<rest>.*)$", re.I)
_CALLED = re.compile(r"^(?:and\s+)?(?:(?:please\s+)?(?:called|named|titled|labell?ed|with\s+the\s+name|for(?:\s+(?:my|our|the|all\s+my))?)|(?:and\s+)?(?:call|name|title|label)\s+it)\s+"
                     r"(?P<name>.+)$", re.I)
_WHERE = re.compile(r"\s*\b(?:in|on|inside|to|under|into)\s+(?:(?:my|the|our)\s+)?"
                    r"(?P<where>desktop|downloads?|documents?|pictures?|photos?|music|videos?)(?:\s+(?:folder|screen))?\s*$", re.I)
_KEYS = {"desktop": "desktop", "download": "downloads", "document": "documents", "picture": "pictures", "photo": "pictures",
         "music": "music", "video": "videos"}
_NEVER = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_TAKEN_BY_WINDOWS = re.compile(r"(?i)^(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?$")
LONGEST = 80


def clean_name(name: str) -> str:
    """A name Windows takes, as close to theirs as it can be."""
    name = _NEVER.sub(" ", name or "").strip().strip("\"'\u201c\u201d\u2018\u2019")
    name = re.sub(r"\s+", " ", name).strip(" .")[:LONGEST].strip(" .")
    return "" if _TAKEN_BY_WINDOWS.match(name) else name


def parse(text: str) -> Optional[Dict[str, str]]:
    """{"kind": "make_folder", "name": ..., "in": ...} when the words say it plainly. None leaves it to the AI."""
    m = _MAKE.match(text.strip())
    if m is None:
        return None
    rest, where, name = m.group("rest").strip(), "", ""
    if found := _WHERE.search(" " + rest):
        where, rest = _KEYS[found.group("where").lower().rstrip("s") if found.group("where").lower() != "music" else "music"], (" " + rest)[:found.start()].strip()
    if called := _CALLED.match(rest):
        name, rest = called.group("name"), ""
    before = m.group("before") or ""
    if before and not name:                                  # "make a Taxes folder"
        name, before = before, ""
    if rest or before or re.search(r"(?i)\b(?:and|then|with)\b", name):
        return None                                          # more to it than that
    return {"kind": "make_folder", "name": clean_name(name), "in": where}


def _open_now(hwnd: int) -> str:
    """The folder File Explorer is showing in this window, or ""."""
    try:
        from core import places
        for w in places._shell().Windows():
            if int(w.HWND) == hwnd:
                path = str(w.Document.Folder.Self.Path)
                return path if os.path.isdir(path) else ""
    except Exception as e:
        logger.info("Which folder is open couldn't be read: %s", e)
    return ""


def _free(parent: str, name: str) -> str:
    n, path = 2, os.path.join(parent, name)
    while os.path.exists(path):
        path, n = os.path.join(parent, f"{name} ({n})"), n + 1
    return path


def make(action: Dict[str, str], front: Dict[str, object]) -> Tuple[str, bool]:
    """Makes it and shows it. (what to say, whether it was made)."""
    where, name = action.get("in", ""), clean_name(action.get("name", ""))
    here = "" if where or front.get("process") != "explorer.exe" else _open_now(int(front.get("hwnd") or 0))
    parent = here or files._folder_path(where or "desktop")
    place = "in the folder you have open" if here else "on your desktop" if (where or "desktop") == "desktop" else f"in {where.capitalize()}"
    path = os.path.join(parent, name) if name else _free(parent, "New folder")
    if name and os.path.exists(path):
        _show(path)
        return f"You already have \"{name}\" {place}. Here it is", False
    try:
        os.mkdir(path)
    except OSError as e:
        logger.warning("Couldn't make a folder: %s", e)
        return f"I couldn't make a folder {place}: Windows wouldn't let me.", False
    _show(path)
    if name:
        return f"Made a folder called \"{name}\" {place}", True
    return f"Made a folder {place}, called \"{os.path.basename(path)}\". Next time, say what to call it", True


def _show(path: str) -> None:
    subprocess.Popen(f'explorer.exe /select,"{os.path.normpath(path)}"')
