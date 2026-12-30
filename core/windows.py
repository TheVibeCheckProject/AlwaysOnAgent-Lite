"""The windows that are open: which one is Notepad's, and closing one the way its X does.

Closing asks the app to close, so it can still ask about unsaved work. Nothing is ever forced. Windows-only.
"""
from __future__ import annotations

import ctypes
import os
import re
from dataclasses import dataclass
from typing import List

import psutil

# The desktop and the taskbar are windows too. Closing those would bring up "Shut down Windows"
_SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}


@dataclass(frozen=True)
class Window:
    hwnd: int
    title: str
    process: str                                             # small letters, without ".exe"


def title_of(name: str) -> "re.Pattern[str]":
    """Matches a window title that is this app's. A test version's says so: "Microsoft Edge Beta"."""
    return re.compile(rf"(?:^|\s[-–—|]\s){re.escape(name.lower())}(?: (?:beta|dev|canary|preview|nightly|insiders))?$")


def open_now() -> List[Window]:
    """The windows someone can see or has minimized, front one first. Never Lite's own."""
    from ctypes import wintypes
    u32, out = ctypes.windll.user32, []

    def look(hwnd, _l):
        try:
            if not u32.IsWindowVisible(hwnd):
                return True
            text, kind = ctypes.create_unicode_buffer(512), ctypes.create_unicode_buffer(128)
            u32.GetWindowTextW(hwnd, text, 512)
            u32.GetClassNameW(hwnd, kind, 128)
            if not text.value or kind.value in _SHELL:
                return True
            hidden, pid = wintypes.DWORD(), wintypes.DWORD()     # a Store app that's asleep still has a "visible" window
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(hidden), 4)
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if hidden.value or pid.value == os.getpid():
                return True
            try:
                process = re.sub(r"\.exe$", "", psutil.Process(pid.value).name().lower())
            except Exception:
                process = ""
            title = re.sub(r"[\u200b-\u200f\ufeff]", "", text.value).strip()
            out.append(Window(int(hwnd), title, process))
        except Exception:
            pass
        return True
    try:
        u32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(look), 0)
    except Exception:
        pass
    return out


def of(name: str) -> List[Window]:
    """The open windows of this app (its title is the app's name, or ends with it: "Inbox - Outlook"), or of this
    folder."""
    ends, name = title_of(name), name.lower()
    return [w for w in open_now() if ends.search(w.title.lower()) or w.process == name
            or w.title.lower() == f"{name} - file explorer"]


def nearly(name: str) -> List[Window]:
    """Windows of an app whose name only starts with it: "antigravity", when Antigravity IDE is what's open."""
    return [w for w in open_now() if w.process.startswith(name.lower() + " ")]


def app_name(w: Window) -> str:
    return " ".join(p.upper() if len(p) < 4 else p.capitalize() for p in w.process.split())


_SORTS = {"chrome": "a web browser", "msedge": "a web browser", "firefox": "a web browser", "brave": "a web browser", "opera": "a web browser",
          "explorer": "File Explorer", "notepad": "Notepad", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint",
          "outlook": "an email program", "olk": "an email program", "thunderbird": "an email program", "acrobat": "a PDF reader"}


def sort_of_front() -> str:
    """What sort of window they were in when they asked, never its title. "" when it's nothing Lite has a word for."""
    try:
        w = next((w for w in open_now() if not ctypes.windll.user32.IsIconic(w.hwnd)), None)
        return _SORTS.get(w.process, "") if w else "none: they're looking at the desktop"
    except Exception:
        return ""


def close(hwnd: int) -> None:
    from ctypes import wintypes
    ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)     # WM_CLOSE: what the X sends


def still_there(hwnd: int) -> bool:
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    return bool(u32.IsWindow(wintypes.HWND(hwnd)) and u32.IsWindowVisible(wintypes.HWND(hwnd)))
