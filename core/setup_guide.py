"""Setup's "show me where to click": the plane takes people through getting their free Google AI pass (Windows).

People who have never heard of an "API key" only have to sign in to Google and click where the plane points. Lite
opens Google AI Studio in their browser, reads the browser window every second or so (Windows' accessibility list
plus text recognition, both on this computer: nothing is sent anywhere, and there's no AI key yet anyway), finds the
button for where they are ("Create API key", then "Create key", then "Copy"), and has the plane circle it with a
magnifying lens beside it (core/overlay.py GuideFrames). Meanwhile it watches the clipboard, only for something
shaped like a Google key: the moment they click Copy, setup has the key, the plane flies back to Lite's window, and
setup tests the key. They never paste anything.

Only runs when setup asks for it (they choose "Show me" on that step), stops when setup moves on, and gives up after
15 minutes. If the page changes and no button is found, setup's pictures (the old step by step) are one click away.

"Do it for me" (auto=True) goes one further: once the plane has shown a button, Lite clicks it itself, the way the
"Where is…?" bar clicks (core/doer.py). Only the three key buttons, only inside the browser window in front, and
only once the mouse has been still for a moment. Signing in and agreeing to Google's terms are never clicked: those
are the person's. Moving the mouse after Lite has clicked hands it back to them (the plane keeps pointing), and a
button that's still there after two clicks is left for them to click.
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("SetupGuide")

Rect = Tuple[int, int, int, int]

URLS = {"gemini": "https://aistudio.google.com/app/apikey"}
# The shape of a Google AI key. AI Studio now hands out "AQ." keys ("AQ.Ab8RN6…", about 53 characters, sometimes
# with more dots inside); older keys are "AIza" and 35 more letters, digits, - or _. (2026-11-24, the owner: Lite
# clicked Copy, but only knew the old shape, so it never saw the key and said the button hadn't worked.)
KEY_PATTERNS = {"gemini": re.compile(
    r"(?<![0-9A-Za-z_\-.])(?:AIza[0-9A-Za-z_\-]{35}|AQ\.[0-9A-Za-z_\-]{8,}(?:\.[0-9A-Za-z_\-]+)*)")}
KEY_PATTERNS["groq"] = re.compile(r"(?<![0-9A-Za-z_\-])gsk_[0-9A-Za-z]{40,}")
KEY_MIN_LEN = {"gemini": 39, "groq": 44}
GIVE_UP_S = 15 * 60
LOOK_EVERY_S = 1.0
CLIPBOARD_EVERY_S = 0.4
MISSES_BEFORE_CLEAR = 4         # looks in a row without the button before the plane stops pointing at the old spot

# "Do it for me"
AUTO_SHOW_S = 1.2               # the plane and lens show a button this long before Lite clicks it
AUTO_RETRY_S = 5.0              # the same button still showing this long after a click: one more click
AUTO_TRIES = 2                  # clicks per button, then it's left for them
TAKEOVER_PX = 40                # the mouse this far from where Lite clicked: they've taken over (as in core/doer.py)

# Side by side while it works (2026-11-23, the owner: the browser opened over Lite's window, so setup's words, "Clicking
# Create key for you…", couldn't be seen): Lite on the left, the browser filling the rest, both back where they were
# after
LITE_SHARE_MAX = 0.5            # Lite's window keeps its size, up to this much of the screen's width
BROWSER_MIN_W = 700             # narrower than this and the page gets cramped: then the windows are left alone
SIDE_GAP = 8


@dataclass(frozen=True)
class Stage:
    id: str
    labels: Tuple[str, ...]     # the button's words, lowercase, as Google shows them
    say: str                    # what setup shows while the plane points at it
    tag: str = "Click here"     # the word under the lens
    doing: str = ""             # what setup shows while Lite clicks it for them ("Do it for me")
    theirs: bool = False        # only ever pointed at: Lite never clicks it, even in "Do it for me"


# Furthest along first: a dialog sits on top of the page, so its button wins over the page's
STAGES: Dict[str, List[Stage]] = {
    "gemini": [
        Stage("copy", ("copy key", "copy api key", "copy"), "Click “Copy”. That's the last click: I'll take it from there.",
              "Click to copy", "Clicking “Copy”. That's the last one!"),
        Stage("confirm", ("create key",), "Click “Create key”. Google fills in the rest.", "Click here",
              "Clicking “Create key” for you…"),
        Stage("create", ("create api key",), "Click “Create API key”. I've circled it.", "Click here",
              "Clicking “Create API key” for you…"),
    ],
}
# Everyone new to AI Studio gets this first: a tick box and a button. The plane shows them both, and Lite never clicks
# either: agreeing is theirs to do
TERMS_BOX = Stage("terms", (), "Google wants you to agree to its terms. Read them, then tick the box I've circled.",
                  "Tick this", theirs=True)
TERMS_BUTTON = Stage("terms_ok", (), "Now press this button to agree. That part has to be you.", "Then this", theirs=True)
_TERMS = re.compile(r"(?i)\bterms\b")
_AGREE = re.compile(r"(?i)\b(?:agree|accept|acknowledge|consent)\b")
_AGREE_BUTTON = re.compile(r"(?i)^(?:i\s+)?(?:agree|accept)(?:\s+(?:and|&)\s+continue|\s+all)?$|^continue$")

SIGN_IN_WORDS = ("sign in", "choose an account", "email or phone", "enter your password", "use your google account",
                 "to continue to")
CLICKABLE = {"Button", "SplitButton", "Hyperlink", "MenuItem", "ListItem", "Text", "Image", "TabItem"}

SAYS = {
    "opening": "Opening Google in your browser…",
    "signin": "Sign in to your Google account in your browser. I'll wait right here.",
    "looking": "Looking for the right button… If Google asks you to agree to its terms first, agree, and I'll carry on.",
    "done": "Got it! One moment while I check it…",       # setup tests it next: not "connected" until it passes
    "stopped": "",
    "gave_up": "That took a while, so I stopped watching. Use the pictures instead, or try again.",
    # "Do it for me"
    "auto_signin": "Sign in to your Google account in your browser. Then let go of the mouse, and I'll click the rest.",
    "auto_looking": "Looking for the next button… If Google asks you to agree to its terms, read them and agree, then "
                    "let go of the mouse.",
    "taken_over": "You moved the mouse, so I've stopped clicking.",       # + what to click next
    "your_turn": "That button didn't respond to me. Please click it yourself: I've circled it.",
}


def available() -> bool:
    """Only on Windows, where Lite can read the screen and draw the plane over it."""
    if sys.platform != "win32":
        return False
    try:
        import uiautomation
        return uiautomation is not None
    except Exception:
        return False


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())


def _matches(name: str, label: str) -> int:
    """How well a thing's name matches a button label: 2 exactly, 1 with an icon's word beside it ("add Create API
    key", "content_copy Copy"), 0 not at all."""
    n = _norm(name)
    if n == label:
        return 2
    if len(n) <= len(label) + 14 and (n.startswith(label + " ") or n.endswith(" " + label)):
        return 1
    return 0


def _inside(point: Tuple[float, float], rect: Rect) -> bool:
    return rect[0] <= point[0] <= rect[2] and rect[1] <= point[1] <= rect[3]


def find_terms(items, visible=None) -> Optional[Tuple[Stage, Rect]]:
    """Google's "agree to the terms" box, when it's up: the tick box still to be ticked, or else the button to press.
    Only a tick box that speaks of agreeing to terms counts, never one about getting emails."""
    says = " ".join(i.name for i in items[:400])
    if not (_TERMS.search(says) and _AGREE.search(says)):
        return None
    showing = [i for i in items if i.source == "uia" and (visible is None or visible(i))]
    boxes = [i for i in showing if i.kind == "CheckBox" and _TERMS.search(i.name) and _AGREE.search(i.name)]
    todo = [i for i in boxes if i.value != "on"]
    if todo:
        l, t, r, b = todo[0].rect                                # its words can run right across: point at the box itself
        return TERMS_BOX, (l, t, min(r, l + max(40, 2 * (b - t))), b)
    buttons = [i for i in showing if i.kind == "Button" and not i.off and _AGREE_BUTTON.match(i.name.strip())]
    # "Continue" alone could be any page's button: it counts only once the box above it is ticked
    buttons = [i for i in buttons if boxes or i.name.strip().lower() != "continue"]
    return (TERMS_BUTTON, buttons[0].rect) if buttons else None


def find_step(items, provider: str, ignore: Tuple[Rect, ...] = (),
              visible=None) -> Tuple[str, Optional[Stage], Optional[Rect]]:
    """Where they are, from what's on screen: ("button", stage, its box), ("signin", None, None), or
    ("looking", None, None). Text inside `ignore` (the plane's own lens and ring, which show the button's words
    too) doesn't count; the accessibility list reads the page itself, so it's never fooled by the lens. Accessibility
    items beat text recognition, and an exact name beats a near one."""
    terms = find_terms(items, visible)
    if terms is not None:                              # it covers the page, whose buttons do nothing until it's answered
        return ("button", *terms)
    usable = [i for i in items if i.kind in CLICKABLE
              and not (i.source == "ocr" and any(_inside(i.center(), r) for r in ignore))]
    # The browser's accessibility list can include buttons that aren't showing (2026-11-22: another tab's open
    # dialog, "Copy key", sent the plane to an empty spot). Text recognition only reads what's really on screen, and
    # screen_read.merge gives a listed button the words it saw on it, so a listed button counts only if they were
    # seen, whenever text recognition ran at all. The guide's own lens is left out of screenshots (core/overlay.py),
    # so it never hides a button from this.
    # Text recognition can miss a button's words, though (2026-11-23: dark text on a light blue button), so a listed
    # button it didn't read still counts when `visible` says it's the thing actually under that spot on screen.
    read_text = any(i.source == "ocr" or i.words for i in items)

    def seen(i) -> bool:
        return i.source == "ocr" or bool(i.words) or not read_text or (visible is not None and visible(i))

    for stage in STAGES[provider]:
        best, best_score = None, 0
        for item in usable:
            score = max(_matches(item.name, label) for label in stage.labels)
            if not score or not seen(item):
                continue
            score = score * 2 + (1 if item.source == "uia" else 0)
            if score > best_score:
                best, best_score = item, score
        if best is not None:
            return "button", stage, best.rect
    words = " ".join(_norm(i.name) for i in items[:200])
    if any(w in words for w in SIGN_IN_WORDS):
        return "signin", None, None
    return "looking", None, None


def key_in(text: str, provider: str) -> Optional[str]:
    for m in KEY_PATTERNS[provider].finditer(text or ""):
        if len(m.group(0)) >= KEY_MIN_LEN[provider]:
            return m.group(0)
    return None


def copied_key(provider: str, read: Optional[Callable[[], Tuple[int, str]]] = None) -> Optional[str]:
    """The key on the clipboard right now, or None: nothing else that's there is ever returned. For setup's picture
    steps, so nobody has to paste."""
    if provider not in KEY_PATTERNS or read is None and sys.platform != "win32":
        return None
    try:
        return key_in((read or _clipboard_reader())()[1], provider)
    except Exception as e:
        logger.info("Couldn't look at the clipboard: %s", e)
        return None


# ---------------------------------------------------------------- Windows bits

def _clipboard_reader() -> Callable[[], Tuple[int, str]]:
    """(sequence number, text). The text is read only when the clipboard has changed since last time."""
    u32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")       # private copies: argtypes stay ours
    u32.GetClipboardData.restype = ctypes.c_void_p
    u32.GetClipboardData.argtypes = [ctypes.c_uint]
    u32.OpenClipboard.argtypes = [ctypes.c_void_p]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    last = {"seq": None}

    def read() -> Tuple[int, str]:
        seq = u32.GetClipboardSequenceNumber()
        if seq == last["seq"]:
            return seq, ""
        last["seq"] = seq
        if not u32.IsClipboardFormatAvailable(13) or not u32.OpenClipboard(None):     # CF_UNICODETEXT
            return seq, ""
        try:
            h = u32.GetClipboardData(13)
            p = k32.GlobalLock(h) if h else None
            if not p:
                return seq, ""
            try:
                return seq, ctypes.wstring_at(p, 4096)
            finally:
                k32.GlobalUnlock(h)
        except Exception:
            return seq, ""
        finally:
            u32.CloseClipboard()

    return read


def _lite_window() -> Tuple[Optional[int], Optional[Rect]]:
    """Lite's own visible window (setup), and its box on screen."""
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32")
    found: List[int] = []
    me = os.getpid()
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == me and u32.IsWindowVisible(hwnd):
            n = u32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value.startswith("AlwaysOnAgent Lite"):
                found.append(hwnd)
        return True

    u32.EnumWindows(proc(each), 0)
    if not found:
        return None, None
    r = wintypes.RECT()
    u32.GetWindowRect(found[0], ctypes.byref(r))
    return found[0], (r.left, r.top, r.right, r.bottom)


def _bring_up(hwnd: int) -> None:
    """A window (Lite's, or the browser's) to the front. Windows only lets the app that has the keyboard pick the
    front window, and right after they click Copy that's the browser (2026-11-22: Lite's window stayed behind it), so
    this thread borrows the front window's input for a moment, the way a click would. Asynchronous moves, so a busy
    window can't hold this thread up."""
    from ctypes import wintypes
    u32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u32.GetForegroundWindow.restype = wintypes.HWND
    flags = 0x0001 | 0x0002 | 0x0040 | 0x4000         # NOSIZE | NOMOVE | SHOWWINDOW | ASYNCWINDOWPOS
    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, 9)                        # SW_RESTORE
    me = k32.GetCurrentThreadId()
    front = u32.GetForegroundWindow()
    front_thread = u32.GetWindowThreadProcessId(front, None) if front else 0
    attached = bool(front_thread and front_thread != me and u32.AttachThreadInput(me, front_thread, True))
    try:
        u32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)  # HWND_TOPMOST
        u32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)  # HWND_NOTOPMOST
        u32.BringWindowToTop(hwnd)
        u32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            u32.AttachThreadInput(me, front_thread, False)


BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe", "arc.exe"}
PAGE_WORDS = ("ai studio", "api key", "sign in", "google")


def _browser_window(words=PAGE_WORDS) -> Optional[int]:
    """The browser window showing Google's page (by its title), if there is one on screen."""
    from ctypes import wintypes
    import psutil
    u32 = ctypes.WinDLL("user32")
    found: List[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if not u32.IsWindowVisible(hwnd):
            return True
        n = u32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.lower()
        if not any(w in title for w in words):
            return True
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            if psutil.Process(pid.value).name().lower() in BROWSERS:
                found.append(hwnd)
        except Exception:
            pass
        return True

    u32.EnumWindows(proc(each), 0)
    return found[0] if found else None             # EnumWindows goes front to back: the topmost such window


def _front_is_browser() -> bool:
    from ctypes import wintypes
    import psutil
    u32 = ctypes.WinDLL("user32")
    hwnd = u32.GetForegroundWindow()
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name().lower() in BROWSERS
    except Exception:
        return False


def _on_top(item) -> bool:
    """Whether a listed button is what's really on screen at its centre (not one in a hidden tab or under a dialog):
    Windows is asked what's at that point, and that, or something it sits in, must be the same button."""
    import uiautomation as auto
    x, y = item.center()
    try:
        with auto.UIAutomationInitializerInThread():
            c = auto.ControlFromPoint(x, y)
            for _ in range(4):                      # the point may land on the button's label: look a little way up
                if c is None:
                    return False
                r = c.BoundingRectangle
                if (_norm(c.Name) == _norm(item.name) and abs(r.left - item.rect[0]) <= 6
                        and abs(r.top - item.rect[1]) <= 6):
                    return True
                c = c.GetParentControl()
    except Exception:
        return False
    return False


def _front_browser_box() -> Optional[Rect]:
    """The browser window in front, on screen; None when the window in front isn't a browser. "Do it for me" clicks
    only inside it: never in Lite's own window, which shows the button names too."""
    from ctypes import wintypes
    if not _front_is_browser():
        return None
    u32 = ctypes.WinDLL("user32")
    u32.GetForegroundWindow.restype = wintypes.HWND
    r = wintypes.RECT()
    if not u32.GetWindowRect(u32.GetForegroundWindow(), ctypes.byref(r)):
        return None
    return r.left, r.top, r.right, r.bottom


def _user32():
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32")
    u32.MonitorFromWindow.restype = wintypes.HANDLE
    u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    u32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u32.SetWindowPlacement.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, wintypes.UINT]
    u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.IsZoomed.argtypes = [wintypes.HWND]
    return u32


def _frame(u32, hwnd) -> Tuple[Rect, Tuple[int, int, int, int]]:
    """A window's visible box, and how far its outer box reaches past it on each side (Windows 10/11 windows have
    invisible resize borders: placing the outer box at x leaves a gap of ~7 px)."""
    from ctypes import wintypes
    outer = wintypes.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(outer))
    seen = wintypes.RECT()
    try:
        if ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(seen),
                                                          ctypes.sizeof(seen)) != 0:
            seen = outer
    except Exception:
        seen = outer
    pad = (seen.left - outer.left, seen.top - outer.top, outer.right - seen.right, outer.bottom - seen.bottom)
    return (seen.left, seen.top, seen.right, seen.bottom), pad


def _place(u32, hwnd, x: int, y: int, w: int, h: int) -> None:
    _, (pl, pt, pr, pb) = _frame(u32, hwnd)
    flags = 0x0004 | 0x0010 | 0x4000                  # NOZORDER | NOACTIVATE | ASYNCWINDOWPOS
    u32.SetWindowPos(hwnd, None, x - pl, y - pt, w + pl + pr, h + pt + pb, flags)


def _side_by_side(lite_hwnd: int, browser_hwnd: int):
    """Lite's window on the left of its screen, the browser filling the rest. Returns what puts both back (their
    sizes, places, and whether the browser was maximized), or None when there's no room to do it well."""
    from ctypes import wintypes as w
    from core.screen_read import dpi_aware_thread

    class Placement(ctypes.Structure):
        _fields_ = [("length", w.UINT), ("flags", w.UINT), ("showCmd", w.UINT), ("ptMinPosition", w.POINT),
                    ("ptMaxPosition", w.POINT), ("rcNormalPosition", w.RECT)]

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

    dpi_aware_thread()
    u32 = _user32()
    saved = []
    for hwnd in (lite_hwnd, browser_hwnd):
        wp = Placement()
        wp.length = ctypes.sizeof(wp)
        if not u32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
            return None
        saved.append((hwnd, wp))
    info = MonitorInfo()
    info.cbSize = ctypes.sizeof(info)
    if not u32.GetMonitorInfoW(u32.MonitorFromWindow(lite_hwnd, 2), ctypes.byref(info)):   # MONITOR_DEFAULTTONEAREST
        return None
    wl, wt, wr, wb = info.rcWork.left, info.rcWork.top, info.rcWork.right, info.rcWork.bottom
    (ll, lt, lr, lb), _ = _frame(u32, lite_hwnd)
    lw = min(lr - ll, int((wr - wl) * LITE_SHARE_MAX))
    lh = min(lb - lt, wb - wt)
    bx = wl + lw + SIDE_GAP
    if wr - bx < BROWSER_MIN_W:
        return None
    if u32.IsZoomed(browser_hwnd):
        u32.ShowWindow(browser_hwnd, 9)               # SW_RESTORE: a maximized window can't be moved
    _place(u32, lite_hwnd, wl, wt + (wb - wt - lh) // 2, lw, lh)
    _place(u32, browser_hwnd, bx, wt, wr - bx, wb - wt)

    def put_back() -> None:
        for hwnd, wp in saved:
            u32.SetWindowPlacement(hwnd, ctypes.byref(wp))
    return put_back


def _cursor() -> Optional[Tuple[int, int]]:
    from ctypes import wintypes
    pt = wintypes.POINT()
    if ctypes.WinDLL("user32").GetCursorPos(ctypes.byref(pt)):
        return pt.x, pt.y
    return None


def _click_at(x: int, y: int) -> None:
    """The real mouse there, then a click (as core/doer.py does). The reading thread is DPI-aware, and so is this."""
    import uiautomation as auto
    from core.screen_read import dpi_aware_thread
    dpi_aware_thread()
    auto.MoveTo(x, y)
    auto.Click(x, y)


def _screen_box() -> Rect:
    u32 = ctypes.WinDLL("user32")
    return 0, 0, u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)


# ---------------------------------------------------------------- the guide

class SetupGuide:
    """One run at a time. start() returns at once; status() says where it's at; stop() ends it."""

    def __init__(self, overlay=None, snapshot=None, clipboard=None, opener=None, lite_window=None,
                 browser_forward=None, clicker=None, cursor=None, front_box=None, arranger=None):
        self._overlay = overlay
        self._snapshot = snapshot
        self._clipboard = clipboard
        self._opener = opener or webbrowser.open
        self._lite_window = lite_window or _lite_window
        self._browser_forward = browser_forward if browser_forward is not None else self._bring_browser_forward
        self._click = clicker or _click_at
        self._cursor = cursor or _cursor
        self._front_box = front_box or _front_browser_box
        self._visible = _on_top if snapshot is None else None     # faked screens: no real screen to ask
        self._arrange = arranger or self._side_by_side
        self._put_back = None                                     # puts the windows back, once they've been moved
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._state = {"running": False, "stage": "stopped", "say": "", "key": None, "auto": False}
        self._run_id = 0
        self._reset_auto(False)

    def _reset_auto(self, auto: bool) -> None:
        self._auto = auto
        self._tries: Dict[str, int] = {}
        self._last_click = 0.0
        self._shown_at = 0.0
        self._mouse_at: Optional[Tuple[int, int]] = None     # where Lite last clicked
        self._still_at: Optional[Tuple[int, int]] = None     # where the mouse was at the last look, before any click
        self._took_over = False                               # they moved the mouse: they click from here

    # -- from the server
    def start(self, provider: str = "gemini", url: Optional[str] = None, auto: bool = False) -> bool:
        """auto: "Do it for me", Lite clicks the buttons too (see the module's notes)."""
        if provider not in STAGES:
            raise ValueError(f"no guide for {provider!r}")
        self.stop()
        with self._lock:
            self._run_id += 1
            run_id = self._run_id
            self._stop = threading.Event()
            self._reset_auto(auto)
            self._state = {"running": True, "stage": "opening", "say": SAYS["opening"], "key": None, "auto": auto}
        url = url or os.environ.get("LITE_SETUP_GUIDE_URL") or URLS[provider]      # the env var: tests' fake page
        threading.Thread(target=self._watch_screen, args=(provider, url, run_id, self._stop), name="setup-guide",
                         daemon=True).start()
        threading.Thread(target=self._watch_clipboard, args=(provider, run_id, self._stop),
                         name="setup-guide-clipboard", daemon=True).start()
        return True

    def stop(self) -> None:
        """Ends a run that's still going (setup moved on). A finished run is left alone, so the plane's flight back
        to Lite's window isn't cut short."""
        with self._lock:
            self._stop.set()
            was_running = self._state["running"]
            if was_running:
                self._state.update(running=False, stage="stopped", say="")
        if was_running and self._overlay is not None:
            self._overlay.clear()
        if was_running:
            self._windows_back()

    def status(self) -> Dict[str, object]:
        with self._lock:
            return dict(self._state)

    # -- inside
    def _set(self, run_id: int, **change) -> bool:
        with self._lock:
            if run_id != self._run_id:
                return False
            self._state.update(change)
            return True

    def _get_overlay(self):
        if self._overlay is None:
            from core.overlay import Overlay
            self._overlay = Overlay()
        return self._overlay

    def _watch_clipboard(self, provider: str, run_id: int, stop: threading.Event) -> None:
        read = self._clipboard or _clipboard_reader()
        # Only a copy made from now on counts: an old key left on the clipboard (2026-11-22: a test key from an
        # earlier try) would skip Google's page before it even opened, and might not work any more
        try:
            read()
        except Exception:
            pass
        while not stop.wait(CLIPBOARD_EVERY_S):
            try:
                _, text = read()
            except Exception:
                continue
            key = key_in(text, provider)
            if key:
                self._got_key(key, run_id, stop)
                return

    def _got_key(self, key: str, run_id: int, stop: threading.Event) -> None:
        if not self._set(run_id, running=False, stage="done", say=SAYS["done"], key=key):
            return
        stop.set()
        logger.info("Setup guide: got the key from the clipboard")            # never the key itself
        overlay = self._get_overlay()
        self._windows_back()                         # Lite's window back where it was, then up front
        time.sleep(0.3)
        hwnd, box = self._lite_window()
        if hwnd and box:
            try:
                _bring_up(hwnd)
            except Exception as e:
                logger.info("Couldn't bring Lite's window up: %s", e)
            # The plane flies back to Lite's window and circles the middle of it: "come back here"
            w, h = box[2] - box[0], box[3] - box[1]
            middle = (int(box[0] + w * 0.3), int(box[1] + h * 0.38), int(box[2] - w * 0.3), int(box[1] + h * 0.58))
            overlay.play(self._last_point or ((box[0] + box[2]) / 2, box[3]), middle)
        else:
            overlay.clear()

    _last_point: Optional[Tuple[float, float]] = None

    @staticmethod
    def _bring_browser_forward() -> None:
        """The page normally opens in front (they just clicked in Lite), but a browser that was already open can put
        the new tab behind other windows: then its window is brought up, since the plane can only point at what's
        showing."""
        for _ in range(16):
            if _front_is_browser():
                return
            hwnd = _browser_window()
            if hwnd:
                _bring_up(hwnd)
                return
            time.sleep(0.5)

    # -- side by side
    def _side_by_side(self):
        """Lite and the browser showing Google's page, next to each other."""
        lite, _ = self._lite_window()
        browser = _browser_window()
        if not lite or not browser:
            return None
        return _side_by_side(lite, browser)

    def _windows_back(self) -> None:
        put_back, self._put_back = self._put_back, None
        if put_back is not None:
            try:
                put_back()
            except Exception as e:
                logger.info("Couldn't put the windows back: %s", e)

    # -- "Do it for me"
    def _check_taken_over(self, run_id: int) -> None:
        """After Lite has clicked, the mouse somewhere else means they've taken over: no more clicking, the plane
        keeps pointing."""
        if not self._auto or self._mouse_at is None:
            return
        now = self._cursor()
        if now and max(abs(now[0] - self._mouse_at[0]), abs(now[1] - self._mouse_at[1])) > TAKEOVER_PX:
            self._auto = False
            self._took_over = True
            self._set(run_id, auto=False, say=SAYS["taken_over"])
            logger.info("Setup guide: they moved the mouse, so they're clicking from here")

    def _click_for_them(self, run_id: int, stage: Stage, rect: Rect) -> None:
        tries = self._tries.get(stage.id, 0)
        if tries >= AUTO_TRIES:
            # Clicked twice and still there: it's theirs to click, where the plane points
            self._set(run_id, stage=stage.id, say=SAYS["your_turn"])
            return
        self._set(run_id, stage=stage.id, say=stage.doing or stage.say)
        now = time.time()
        if now - self._shown_at < AUTO_SHOW_S or (tries and now - self._last_click < AUTO_RETRY_S):
            return
        box = self._front_box()
        x, y = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        if box is None or not _inside((x, y), box):
            return                                     # only ever into the browser window in front
        if self._mouse_at is None:
            # Before the first click they may still be using the mouse (signing in, agreeing to the terms): wait
            # until it has stayed put since the last look
            here = self._cursor()
            if here is None or self._still_at is None or max(abs(here[0] - self._still_at[0]),
                                                             abs(here[1] - self._still_at[1])) > 3:
                self._still_at = here
                return
        try:
            self._click(x, y)
        except Exception as e:
            logger.warning("Setup guide couldn't click %s: %s", stage.id, e)
            self._tries[stage.id] = AUTO_TRIES
            return
        self._mouse_at = (x, y)
        self._tries[stage.id] = tries + 1
        self._last_click = time.time()
        logger.info("Setup guide clicked %s for them (try %d)", stage.id, tries + 1)

    def _watch_screen(self, provider: str, url: str, run_id: int, stop: threading.Event) -> None:
        from core import screen_read
        from core.overlay import lens_crop, lens_place, lens_size, ring_for

        snapshot = self._snapshot or (lambda: screen_read.snapshot(True))
        try:
            self._opener(url)
        except Exception as e:
            logger.warning("Couldn't open the browser: %s", e)
        try:
            self._browser_forward()
        except Exception as e:
            logger.info("Couldn't bring the browser up: %s", e)
        try:
            self._put_back = self._arrange()
            if self._put_back is not None:
                time.sleep(0.6)                      # the windows settle before the screen is read
        except Exception as e:
            logger.info("Couldn't put the windows side by side: %s", e)
        if stop.is_set():                            # setup moved on meanwhile
            self._windows_back()
            return
        started = time.time()
        _, lite_box = self._lite_window()
        self._last_point = (((lite_box[0] + lite_box[2]) / 2, (lite_box[1] + lite_box[3]) / 2) if lite_box
                            else None)
        pointing: Optional[Tuple[str, Rect]] = None       # the stage and box the plane points at now
        ignore: Tuple[Rect, ...] = ()                     # the lens, if Windows can't leave it out of screenshots
        misses = 0
        screen = None
        while not stop.wait(LOOK_EVERY_S):
            if time.time() - started > GIVE_UP_S:
                self._set(run_id, running=False, stage="gave_up", say=SAYS["gave_up"])
                self._get_overlay().clear()
                self._windows_back()
                return
            try:
                snap = snapshot()
            except Exception as e:
                logger.warning("Setup guide couldn't read the screen: %s", e)
                continue
            if stop.is_set():
                return
            where, stage, rect = find_step(snap.items, provider, ignore, visible=self._visible)
            self._check_taken_over(run_id)
            if where != "button":
                misses += 1
                # One look that misses (the page redrawing) leaves the plane and the words where they are
                if pointing and misses < MISSES_BEFORE_CLEAR:
                    continue
                say = SAYS[f"auto_{where}"] if self._auto else SAYS[where]
                self._set(run_id, stage=where, say=say)
                self._still_at = self._cursor() if self._auto else None
                if pointing:
                    self._get_overlay().clear()
                    pointing, ignore = None, ()
                continue
            misses = 0
            moved = pointing is None or pointing[0] != stage.id or max(
                abs(a - b) for a, b in zip(pointing[1], rect)) > 8
            if pointing is None or pointing[0] != stage.id:
                self._shown_at = time.time()            # a new button: the plane shows it before Lite clicks
            if self._auto and stage.theirs:
                self._still_at = self._cursor()          # they need the mouse for this: no clicking until it rests again
                self._set(run_id, stage=stage.id, say=stage.say)
            elif self._auto:
                self._click_for_them(run_id, stage, rect)
            else:
                say = f"{SAYS['taken_over']} {stage.say}" if self._took_over else stage.say
                self._set(run_id, stage=stage.id, say=say)
            if not moved:
                continue
            # A new button (or the page scrolled): the plane flies there and shows it up close
            if screen is None:
                try:
                    screen = _screen_box()
                except Exception:
                    screen = (0, 0, 1920, 1080)
            crop, _ = lens_crop(rect)
            close_up = None
            if snap.image is not None:
                ox, oy = snap.origin
                close_up = snap.image.crop((crop[0] - ox, crop[1] - oy, crop[2] - ox, crop[3] - oy))
            if close_up is None:
                continue
            origin = self._last_point or ((screen[0] + screen[2]) / 2, screen[3] - 120)
            self._get_overlay().guide(origin, rect, close_up, stage.tag)
            cx, cy, rx, ry = ring_for(rect)
            lx, ly = lens_place(rect, screen)
            pad = lens_size(rect)[0] + 70                      # the lens, its handle and its word
            ignore = ((int(lx - pad), int(ly - pad), int(lx + pad), int(ly + pad)),)
            self._last_point = (cx, cy - ry)
            pointing = (stage.id, rect)
