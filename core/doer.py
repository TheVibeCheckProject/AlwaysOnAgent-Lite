"""Do it, don't ask about it: the bar's action commands (go to / open an app / click / type / press / search /
write a note / fill in the form). When a request could mean more than one thing ("open Netflix": the app or the
website? "write a note": where?), the bar asks with clickable choices (NeonBar.choose) instead of guessing.

Assistive, for someone sitting at their computer: one step, or a short chain of up to three ("go to Amazon and search
for headphones"), never an automation loop (that's the separate AgentComputerUse project). The plane is the visible
mouse: it flies to the thing, the real mouse follows, and the click happens there. Between steps the screen is read
again. The person stays in charge:
- moving the mouse while it works stops it ("you've taken over");
- a click that buys, sends, deletes or submits isn't made: the plane circles it and the person clicks;
- it types only into a text box (keys typed anywhere else can set off a page's shortcuts), never into a password box,
  and reads the text back to check it went in.
Windows-only (uiautomation). A form is never submitted.
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
import time
import webbrowser
from dataclasses import replace
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote_plus

import psutil
import uiautomation as auto

from core import apps, clipboard, commands, details, files, folders, places, point_me, remind, windows, writing
from core import profile_questions, screen_read
from core.config import editing_config, load_config
from core.llm import LLMUnavailable
from core.overlay import FLY_S
from core.screen_read import Rect

logger = logging.getLogger("Doer")
_sleep = time.sleep  # tests patch this so the plane-arrival waits are instant

# Well-known sites, so "go to Amazon" works without a URL. Keys are lowercased names.
SITES: Dict[str, str] = {
    "amazon": "https://www.amazon.com",
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "facebook": "https://www.facebook.com",
    "netflix": "https://www.netflix.com",
    "reddit": "https://www.reddit.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "ebay": "https://www.ebay.com",
    "walmart": "https://www.walmart.com",
    "target": "https://www.target.com",
    "github": "https://github.com",
    "yahoo": "https://www.yahoo.com",
    "bing": "https://www.bing.com",
    "instagram": "https://www.instagram.com",
    "tiktok": "https://www.tiktok.com",
    "twitch": "https://www.twitch.tv",
    "spotify": "https://open.spotify.com",
    "wikipedia": "https://www.wikipedia.org",
    "craigslist": "https://www.craigslist.org",
    "doordash": "https://www.doordash.com",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
}
# Only for "go to": "open PayPal" doesn't ask "the app or the website?" for these. Checked by hand, as SITES is: a wrong
# address here could be a trap, which is why the AI isn't asked for one
MORE_SITES: Dict[str, str] = {
    "chase": "https://www.chase.com", "bank of america": "https://www.bankofamerica.com",
    "wells fargo": "https://www.wellsfargo.com", "capital one": "https://www.capitalone.com",
    "citibank": "https://www.citi.com", "american express": "https://www.americanexpress.com",
    "paypal": "https://www.paypal.com", "outlook": "https://outlook.live.com", "hotmail": "https://outlook.live.com",
    "yahoo mail": "https://mail.yahoo.com", "google maps": "https://www.google.com/maps",
    "google drive": "https://drive.google.com", "linkedin": "https://www.linkedin.com",
    "pinterest": "https://www.pinterest.com", "etsy": "https://www.etsy.com", "costco": "https://www.costco.com",
    "best buy": "https://www.bestbuy.com", "home depot": "https://www.homedepot.com", "lowes": "https://www.lowes.com",
    "lowe's": "https://www.lowes.com", "hulu": "https://www.hulu.com", "disney plus": "https://www.disneyplus.com",
    "usps": "https://www.usps.com", "post office": "https://www.usps.com", "ups": "https://www.ups.com",
    "fedex": "https://www.fedex.com", "irs": "https://www.irs.gov", "social security": "https://www.ssa.gov",
    "medicare": "https://www.medicare.gov",
}

# Keys "press" understands, to the SendKeys token that presses them.
KEYS: Dict[str, str] = {
    "enter": "{Enter}", "return": "{Enter}",
    "escape": "{Esc}", "esc": "{Esc}",
    "tab": "{Tab}",
    "space": "{Space}", "spacebar": "{Space}",
    "backspace": "{Back}",
    "delete": "{Delete}", "del": "{Delete}",
    "up": "{Up}", "up arrow": "{Up}",
    "down": "{Down}", "down arrow": "{Down}",
    "left": "{Left}", "left arrow": "{Left}",
    "right": "{Right}", "right arrow": "{Right}",
    "home": "{Home}", "end": "{End}",
    "page up": "{PageUp}", "pageup": "{PageUp}", "pgup": "{PageUp}",
    "page down": "{PageDown}", "pagedown": "{PageDown}", "pgdn": "{PageDown}",
}

# A browser is its process, NOT its window class: every Electron app (Antigravity,
# VS Code, Discord, Slack) shares the Chrome_WidgetWin_1 class, so the
# class alone would call an Electron app a browser and circle its title bar.
_BROWSER_PROCS = {"msedge.exe", "chrome.exe", "firefox.exe"}


# Seconds between typed characters. uiautomation's default (0.01) is faster than some apps take them: Windows 11's
# Notepad dropped and mixed up letters at that speed ("call mum at 5" -> "call um at 5", "abc 123 xyz" ->
# "abc 223 zzz": 0 of 3 right), and got 3 of 3 right at 0.03 and 0.05 (measured 2026-11-16). 0.04 leaves a margin.
TYPE_INTERVAL_S = 0.04
SLOW_TYPE_INTERVAL_S = 0.08   # the second try, after a read-back found it wrong


def _type_literally(text: str, interval: float = TYPE_INTERVAL_S) -> None:
    """Types text exactly as written. uiautomation's SendKeys reads "{...}" as key names ({Win}, {Ctrl}, {Enter}),
    so a profile value, a URL or what someone asked to type could press keys instead, and a lone "{" made it raise.
    Braces are escaped ("{" as "{{}", "}" as "{}}"); without a hold key before them, nothing else is special."""
    if text:
        auto.SendKeys("".join("{{}" if c == "{" else "{}}" if c == "}" else c for c in text), interval=interval)


# ---------------- keeping the person in charge ----------------

MAX_STEPS = 3                 # a short chain they can watch, not an automation flow
TAKEOVER_PX = 40              # the mouse this far from where Lite put it: they've moved it
TEXT_KINDS = {"Edit", "ComboBox"}
# Clicks Lite leaves to the person (from AgentComputerUse's rules.py): the plane circles the button instead
RISKY_CLICK = re.compile(
    r"\b(submit|send|pay|buy|purchase|place (?:your )?order|order now|checkout|check out|delete|remove|post|"
    r"publish|install|uninstall|"
    r"confirm order|sign up|create account|register|unsubscribe|transfer|donate|book now|reserve|enter now|"
    r"enter giveaway|apply now)\b", re.I)
# How long the screen gets to settle after a step before it's read again for the next one
SETTLE_S = {"goto": 3.0, "search": 2.0, "open": 1.5, "show_app": 1.0, "place": 1.5, "make_folder": 1.5, "files": 2.0, "note": 1.0}
SETTLE_DEFAULT_S = 0.8


class _Stop(Exception):
    """Stops the run on purpose (taken over, a risky click, not a text box). str(e) is what the bar says."""


_mouse_at: Optional[Tuple[int, int]] = None    # where this run last put the mouse


def _cursor() -> Optional[Tuple[int, int]]:
    """Where the mouse is now."""
    try:
        from ctypes import wintypes
        pt = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return pt.x, pt.y
    except Exception:
        pass
    return None


def _move_mouse(x: int, y: int) -> None:
    global _mouse_at
    auto.MoveTo(x, y)
    _mouse_at = (x, y)


_handed_back = False         # whether this run has sent the bar off and given the keyboard back yet


def _hand_back(bar) -> None:
    """Sends the bar's plane off (the bar hides) and waits for the keyboard to be back in the person's window. Done
    once per run, just before the first thing that touches their screen, and AFTER any question in the bar: a
    question asked once the bar had gone wouldn't have the keyboard, and pressing "2" would type a 2 into their app."""
    global _handed_back
    if _handed_back:
        return
    _handed_back = True
    if bar is not None and hasattr(bar, "launch"):
        bar.launch()
    _wait_for_focus_back()


def handed_back() -> bool:
    """Whether the bar went away during the last run, taking anything it says with it."""
    return _handed_back


_SEEN = {"place", "open", "goto", "lookup", "show_app", "close", "files", "click", "type", "type_in", "press", "search", "write", "find"}
_SEEN_COMMANDS = {"paste", "select all", "redo", "find on page", "scroll down", "scroll up", "top", "bottom", "zoom in", "zoom out",
                  "zoom normal", "refresh", "new tab", "reopen tab", "next tab", "back", "forward", "maximize", "play pause", "next song"}


def shows_itself(step: Dict[str, str]) -> bool:
    """Whether anyone can see that it happened. A reminder, a copy or a checked form has to be told."""
    return step["kind"] in _SEEN or step["kind"] == "command" and step["command"] in _SEEN_COMMANDS


def _wait_for_focus_back(seconds: float = 2.0) -> None:
    """Waits until the bar has given the keyboard back to the window the person was using. Enter is pressed in the
    bar, so for a moment the bar (Lite's own window) still has the focus: "type hello" checked the bar, found it
    wasn't a text box, and refused (2026-11-16, in Notepad)."""
    for _ in range(int(seconds / 0.1)):
        front = _front_window()
        if front.get("hwnd") and front.get("pid") != os.getpid():
            return
        _sleep(0.1)


def _check_still_mine() -> None:
    """Stops when the person has moved the mouse since Lite last put it somewhere: they've taken over."""
    if _mouse_at is None:
        return
    now = _cursor()
    if now and max(abs(now[0] - _mouse_at[0]), abs(now[1] - _mouse_at[1])) > TAKEOVER_PX:
        raise _Stop("You moved the mouse, so I stopped and left the rest to you.")


def _focused() -> Optional[Dict[str, object]]:
    """The element with the keyboard focus: {"kind", "name", "value", "read_only", "password"}. None if unreadable."""
    try:
        c = auto.GetFocusedControl()
        if c is None:
            return None
        read_only = None
        try:
            pat = c.GetPattern(_VALUE_PATTERN_ID)
            read_only = bool(pat.IsReadOnly) if pat is not None else None
        except Exception:
            pass
        password = False
        try:
            password = bool(c.IsPassword)
        except Exception:
            pass
        # A document (Notepad's page, Word's) has no Value; its text comes from the Text pattern. Never a password's.
        text = None
        if not password:
            try:
                pat = c.GetPattern(_TEXT_PATTERN_ID)
                if pat is not None:
                    text = pat.DocumentRange.GetText(READ_BACK_MAX)
            except Exception:
                pass
        return {"kind": c.ControlTypeName.replace("Control", ""), "name": c.Name or "",
                "value": _live_value_of(c), "text": text, "read_only": read_only, "password": password}
    except Exception:
        return None


CLICK_FIRST = "Click in the box you want first. I only type into text boxes."


def _ready_to_type(where: str = "") -> None:
    """Typing goes only into a text box: keys typed into a web page or an app can set off its shortcuts (in Gmail,
    "#" deletes). Never a password box. When the focus can't be read at all, the click before is trusted."""
    f = _focused()
    if f is None:
        return
    if f["password"] or profile_questions.is_password_label(str(f["name"])):
        raise _Stop("That's a password box. I never type passwords: that one's yours.")
    front = _front_window()
    if front["process"] in CONSOLE_PROCESSES:
        raise _Stop("That's a command window. I don't type there: what's typed in it runs as a command.")
    kind = f["kind"]
    # A web page itself is a "Document" you can't type into (letters set off its shortcuts); Notepad's or Word's
    # page is one you can. A Document that doesn't say whether it's read-only counts as typeable outside a browser.
    in_browser = front["process"] in _BROWSER_PROCS
    typeable = (kind in TEXT_KINDS and f["read_only"] is not True) or (
        kind == "Document" and (f["read_only"] is False or (f["read_only"] is None and not in_browser)))
    if not typeable:
        if where:
            raise _Stop(f"I clicked {where}, but it isn't a box I can type in, so I didn't type.")
        raise _Stop(CLICK_FIRST)


def _may_press(key: str) -> None:
    """Whether a key can be pressed where the keyboard is now. Enter sends most forms and chat messages, Space presses
    a button and Delete deletes a file: those stay the person's, like the same thing done with a click."""
    token = KEYS[key]
    if token not in ("{Enter}", "{Space}", "{Delete}"):
        return
    f, front = _focused(), _front_window()["process"]
    kind, name = (f["kind"], str(f["name"] or "")) if f else ("", "")
    if token == "{Enter}" and front in CONSOLE_PROCESSES:
        raise _Stop("That's a command window. Pressing Enter runs what's typed there, so that one's yours.")
    if kind not in TEXT_KINDS and RISKY_CLICK.search(name):
        raise _Stop(f"\"{name}\" is what that would press, and it looks like it sends, buys or deletes something. "
                    "That one's yours.")
    page = kind == "Document" and (f["read_only"] is False or front not in _BROWSER_PROCS)      # Notepad's, Word's
    if token == "{Delete}" and f and kind not in TEXT_KINDS and not page:
        raise _Stop("Pressing Delete here could delete something, so that one's yours.")
    if token != "{Enter}":
        return
    if kind in TEXT_KINDS:
        sends = not _SEARCHES.search(name)
    else:                                        # on a page, only a button, a link, or the page itself is safe
        sends = front in _BROWSER_PROCS and kind not in _PRESSED and not (kind == "Document" and f["read_only"])
    if sends:
        raise _Stop("Pressing Enter here could send it, so that one's yours.")


_PRESSED = {"Button", "SplitButton", "Hyperlink", "MenuItem", "ListItem", "TabItem", "TreeItem"}
_SEARCHES = re.compile(r"(?i)\bsearch|\baddress and search|\bfind\b|\blook ?up\b|\bfile ?name\b|\bfilter\b")
PASTE_FROM = 120               # letters: typing more than this key by key takes too long to sit through
SHOWS_S = 2.0                  # apps like chat windows say what's in a box a moment after it's there


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\ufffc", " ").replace("\u2019", "'").replace("\u2018", "'")
                  .replace("\u201c", '"').replace("\u201d", '"')).strip().lower()


def _shows(text: str) -> Optional[bool]:
    """Whether the box says it has the text. None when it doesn't say, or it's too long to read whole."""
    f = _focused()
    if not f:
        return None
    shown = [v for v in (f.get("value"), f.get("text")) if isinstance(v, str)]
    if not shown or len(shown[0]) >= READ_BACK_MAX:
        return None
    return any(_norm(text) in _norm(v) for v in shown)


def _wait_until_it_shows(text: str) -> None:
    for _ in range(int(SHOWS_S / 0.2)):
        _sleep(0.2)
        if _shows(text):
            return


def _put_text(text: str) -> None:
    """Types it, or pastes it when it's long or has lines: Enter would send a half-written chat message."""
    if len(text) < PASTE_FROM and "\n" not in text:
        return _type_literally(text)
    if clipboard.paste(text, lambda: auto.SendKeys("{Ctrl}v"), lambda: _wait_until_it_shows(text)):
        return
    f = _focused()                                           # no clipboard: by key, and only a page gets new lines
    for i, line in enumerate(text.split("\n") if f and f["kind"] == "Document" else [re.sub(r"\s*\n\s*", " ", text)]):
        if i:
            auto.SendKeys("{Enter}")
        _type_literally(line)


def _check_typed(text: str, where: str = "the box") -> None:
    """Reads the box back: the text should be in it now, exactly. A text box says what's in it through its Value, a
    document (Notepad's page) through its Text; skipped when it says neither, or the document is too long to read
    whole. (Notepad's page has no Value, so before 2026-11-16 a garbled note went unnoticed.)"""
    if _shows(text) is not False:
        return
    _wait_until_it_shows(text)
    if _shows(text) is False:
        raise _Stop(f"I typed it, but it doesn't show right in {where}. Have a look before going on.")


# Command windows: what's typed in them runs. Lite opens one if asked, but never types into it.
CONSOLE_PROCESSES = {"cmd.exe", "conhost.exe", "windowsterminal.exe", "openconsole.exe", "powershell.exe",
                     "pwsh.exe", "wsl.exe", "bash.exe", "wt.exe"}

# Where "write a note" can go: an app from the Start menu (how to spot its window, the key for a fresh note), or
# Lite's own Notes (saved straight to Notes & Memory, no app needed)
NOTE_APPS: Dict[str, Dict[str, object]] = {
    "Notepad": {"processes": {"notepad.exe"}, "title": "notepad", "new": "{Ctrl}n", "done": "a new Notepad tab"},
    "Sticky Notes": {"processes": {"microsoft.notes.exe"}, "title": "sticky notes", "new": "{Ctrl}n",
                     "done": "a new sticky note"},
}
LITE_NOTES = "Lite's notes"


def _front_window() -> Dict[str, object]:
    """The window in front: {"hwnd", "pid", "title", "process" (lowercase .exe name), "rect"}. Empty values when
    unreadable."""
    out: Dict[str, object] = {"hwnd": 0, "pid": 0, "title": "", "process": "", "rect": None}
    try:
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return out
        out["hwnd"] = int(hwnd)
        buf = ctypes.create_unicode_buffer(512)
        u32.GetWindowTextW(hwnd, buf, 512)
        out["title"] = buf.value
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        out["pid"] = int(pid.value)
        out["process"] = psutil.Process(pid.value).name().lower()
        r = wintypes.RECT()
        if u32.GetWindowRect(hwnd, ctypes.byref(r)):
            out["rect"] = (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    return out


def _parse_note(t: str) -> Optional[Dict[str, str]]:
    """ "write a note saying call mum", "jot down buy milk", "write buy milk in Notepad", "make a note". """
    m = re.match(r"(?i)^(?:write|type|put|jot(?:\s+down)?)\s+(.+?)\s+(?:in|into|on)\s+(?:a\s+)?(?:new\s+)?"
                 r"(notepad|sticky\s+notes?|a\s+sticky(?:\s+note)?|lite'?s\s+notes|my\s+notes)$", t)
    if m:
        where = m.group(2).lower()
        app = "Notepad" if "notepad" in where else "Sticky Notes" if "sticky" in where else LITE_NOTES
        return {"kind": "note", "text": _unquote(m.group(1)), "app": app}
    m = re.match(r"(?i)^(?:(?:write|make|take|add|create)\s+(?:me\s+)?(?:a\s+)?(?:quick\s+|new\s+)?note|"
                 r"jot(?:\s+down)?(?:\s+a\s+note)?|note(?:\s+down)?)\b\s*"
                 # "saying", and how it gets typed in a hurry ("sayng", "sayin", "saing")
                 r"(?:(?:sayi?ng|sayin'?|saing|that\s+says|that\s+reads|reading|to\s+say|:|-)\s*)?(.*)$", t)
    if m:
        return {"kind": "note", "text": _unquote(m.group(1))}
    return None


def _unquote(text: str) -> str:
    return (text or "").strip().strip("\"'“”‘’").strip()


def _choose(bar, question: str, options: List[str]) -> Optional[int]:
    """Asks the person which one, in the bar. With no bar to ask in, the first (best) option."""
    if bar is None or not hasattr(bar, "choose"):
        return 0
    return bar.choose(question, options)


_SHOW_APP = re.compile(r"(?i)^(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
                       r"(?:(show\s+me|let\s+me\s+see)|bring\s+up|pull\s+up|switch(?:\s+over)?\s+to)\s+"
                       r"((?:the|my)\s+)?(\S.*?)(?:\s+(?:please|for\s+me|now|again|app|window))*$")


def _parse_show_app(t: str) -> Optional[Dict[str, str]]:
    """ "switch to Chrome", "show me Spotify": an app on this computer, by a name only one has. "show me the clock"
    could as well be about the screen, so "ask" is in it then."""
    m = _SHOW_APP.match(t)
    if m is None or len(m.group(3)) < 3:
        return None
    name = m.group(3)
    found = apps.find(name, apps.installed())
    exact = [a for a in found if a.name.lower() == name.lower()]
    unsure = bool(m.group(1) and m.group(2))
    app = exact[0] if exact else found[0] if len(found) == 1 and not unsure else None
    if app is None:
        return None
    return {"kind": "show_app", "target": app.name, **({"ask": name} if unsure else {})}


_CLOSE = re.compile(r"(?i)^(?:close(?:\s+(?:down|out\s+of|out))?|quit|exit(?:\s+out\s+of)?)\s+(?:out\s+)?"
                    r"((?:the|my|this|that)\s+)?(\S.*?)(?:\s+(?:app|program|window|folder|please|for\s+me|now))*$")
_NOT_A_WINDOW = re.compile(r"(?i)\b(?:everything|all|every|both|tabs?|pop-?\s?ups?|menu|dialog|message|button|ad|ads|box|"
                           r"panel|sidebar|account|notification|lite|computer|laptop|pc|it|them|and)\b")


def _parse_close(t: str) -> Optional[Dict[str, str]]:
    """ "close the notepad", "quit Spotify", "close this window": one window, by the name of an app or a folder that's
    here. "close the pop-up" stays a thing on the screen to point at."""
    t = places._POLITE.sub("", t.lower(), count=1)
    if re.match(r"^close\s+(?:this|the|my)\s+(?:window|app|program|folder)$", t):
        return {"kind": "close", "target": "this window"}
    m = _CLOSE.match(t)
    if m is None or _NOT_A_WINDOW.search(m.group(2)):
        return None
    name = m.group(2)
    found = apps.find(name, apps.installed())
    exact = [a for a in found if a.name.lower() == name]
    if found:
        return {"kind": "close", "target": (exact or found)[0].name}
    return {"kind": "close", "target": name} if windows.of(name) else None


_ON_TASKBAR = re.compile(r"(?i)^(?:open(?:\s+up)?|launch|start|switch\s+to|go\s+to|bring\s+up|pull\s+up)\s+(?:the\s+|my\s+)?"
                         r"(\S.*?)(?:\s+(?:icon|app|window))?(?:\s+that(?:'s|\s+is))?\s+(?:in|on|from|at)\s+(?:my|the)\s+"
                         r"task\s?bar$")

# Where the cursor already is, as people put it: "type in the box, hey how are you"
_HERE = (r"(?:(?:this|the|that|my)\s+)?(?:text\s*box|chat\s*box|message\s*box|chat|box|field|notepad|document|doc|page|"
         r"window)")
_TYPE_HERE = re.compile(rf"(?i)^(?:type|write|enter|put)\s+(?:in|into|inside|on)\s+({_HERE})\s*(?:[,:]|\s)\s*(\S.*)$")
_TYPE_LAST = re.compile(rf"(?i)^(?:type|enter|put)\s+(\S.*?)\s+(?:in|into|inside|on)\s+({_HERE}|here)$")
_DETAILS = re.compile(r"(?i)^(?:type|write|enter|put|insert|add|input|fill\s+in|fill\s+out)(?:\s+(?:in|out|down))?\s+(my\s+.+)$")


def _parse_typing(t: str) -> Optional[Dict[str, str]]:
    """What to type where the cursor is, without the words that say where. A box with a name of its own ("the search
    box") is found on the screen instead (type_in, below)."""
    t = re.sub(r"(?i)^(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?", "", t)
    m = _DETAILS.match(t)
    if m:                                                    # "type in my name address and phone number"
        what, last = m.group(1), re.match(rf"(?i)^(.+?)\s+(?:in|into|on)\s+({_HERE}|here)$", m.group(1))
        if last and details.named(last.group(1)):
            return {"kind": "type", "text": last.group(1), "field": last.group(2)}
        if details.named(what):
            return {"kind": "type", "text": what}
    m = _TYPE_HERE.match(t)
    if m:
        return {"kind": "type", "text": m.group(2).strip(), "field": m.group(1)}
    m = _TYPE_LAST.match(t)
    if m:
        return {"kind": "type", "text": m.group(1).strip(), "field": m.group(2)}
    return None


def _parse_files(t: str) -> Optional[Dict[str, str]]:
    """ "find any mp4 files". Not "where is Chrome on my computer": that's an app, to be pointed at."""
    found = files.parse(t)
    if found and not found["types"] and not re.search(r"(?i)\b(?:files?|called|named)\b", t):
        name = found["name"]
        if any(re.search(rf"(?:^|\s){re.escape(name)}$", a.name.lower()) for a in apps.installed()):
            return None
    return found


def parse_action(text: str) -> Optional[Dict[str, str]]:
    """An action command, or None for a plain "where is" find. Case-insensitive."""
    t = (text or "").strip().rstrip(".!?").strip()
    if not t:
        return None
    # "scroll down", "make a folder called Recipes": only when every word of it is accounted for
    small = commands.parse(t.lower()) or folders.parse(t) or remind.parse(t)
    if small is not None:
        return small
    # "show me the desktop", "open my downloads", "switch to Chrome": before websites, which "go to" means otherwise
    # "find any mp4 files": before the page's search box, which "search for" means otherwise
    known = places.parse(t, bare=False) or _parse_files(t) or _parse_show_app(t)
    if known is not None:
        return known
    m = _ON_TASKBAR.match(t)
    if m:                                         # "open antigravity in my taskbar" searched the web for all of it
        return {"kind": "show_app", "target": m.group(1), "on": "taskbar"}
    known = _parse_close(t) or writing.parse(t)   # "type a 200 word story" is for the AI to write
    if known is not None:
        return known
    m = re.match(r"(?i)^(go to|go(?! to\b)|open|launch|start)\s+(.+)$", t)  # "go to" alone isn't goto "to"
    if m and m.group(2).strip():
        # A site name never contains " and ": "go to X and fill out the form" means go to X only.
        target = re.split(r"(?i)\s+and\s+", m.group(2).strip(), maxsplit=1)[0].strip()
        if target:
            # "go to" is a website; "open" can be an app ("open Notepad"), unless it's plainly an address
            web = m.group(1).lower().startswith("go") or target.lower().startswith(("http://", "https://")) \
                or ("." in target and " " not in target and not target.lower().endswith((".exe", ".lnk", ".msc")))
            return {"kind": "goto" if web else "open", "target": target}
    note = _parse_note(t) or _parse_typing(t)
    if note is not None:
        return note
    m = re.match(r"(?i)^click(?:\s+on)?\s+(.+)$", t)
    if m and m.group(1).strip():
        return {"kind": "click", "what": m.group(1).strip()}
    # "check the form" family — read what is typed in now and check it. Never a
    # fill, and "and submit it" is refused, as it is for fill.
    # The old version was four anchored regexes that only allowed "the"/"that"
    # before "form", only "and make sure", and only "it's" with an apostrophe —
    # so the owner's live phrasings all fell through to a find:
    # "check this form", "check this form to make sure its accurate",
    # "look at this form and make sure its accurate", "is this form accurate".
    # This version normalizes first, then matches intent: any check/verify verb
    # + "form", any "is this form accurate/right/correct", any "make sure ...
    # accurate/right/correct" + "form", and the bare "make sure it's accurate".
    # Bare "look at this form" (no accuracy words) is still a find, not a check.
    _tn = t.lower().replace("\u2019", "'")
    _tn = re.sub(r"[^a-z0-9' ]", " ", _tn)
    _tn = re.sub(r"\s+", " ", _tn).strip()
    _tn = re.sub(r"\bit's\b", "it is", _tn)
    _tn = re.sub(r"\bits\b", "it is", _tn)
    _tn = re.sub(r"^please\s+", "", _tn)
    _tn = re.sub(r"\s+(please|for me)$", "", _tn)
    _words = _tn.split()
    if "submit" not in _words and "form" in _words:
        if re.match(r"^(check|verify|double check|review|confirm)\b", _tn):
            return {"kind": "check_form"}
        if re.match(r"^(is|does)\b.*\bform\b.*\b(accurate|right|correct)\b", _tn):
            return {"kind": "check_form"}
        if re.match(r"^make sure\b", _tn) and re.search(r"\b(accurate|right|correct)\b", _tn):
            return {"kind": "check_form"}
        if re.search(r"\bmake sure\b.*\b(accurate|right|correct)\b", _tn):
            return {"kind": "check_form"}
    if "submit" not in _words and re.match(r"^make sure it is (accurate|right|correct)$", _tn):
        return {"kind": "check_form"}
    m = re.match(r"(?i)^fill\s+(?:(?:in|out)\s+)?(?:this\s+)?(?:the\s+)?form(?:\s+(?:out|for\s+me|on\s+(?:my|the)\s+screen|here|please))*\s*$", t)
    if m:
        return {"kind": "fill_form"}
    # "type X in Y" before plain "type X", or the field would swallow the "in Y"
    m = re.match(r"(?i)^type\s+(.+?)\s+into\s+(.+)$", t)
    if m and m.group(1).strip() and m.group(2).strip():
        return {"kind": "type_in", "text": m.group(1).strip(), "field": m.group(2).strip()}
    m = re.match(r"(?i)^type\s+(.+?)\s+in\s+(.+)$", t)
    if m and m.group(1).strip() and m.group(2).strip():
        return {"kind": "type_in", "text": m.group(1).strip(), "field": m.group(2).strip()}
    m = re.match(r"(?i)^type\s+(?:(?:out\s+)?the\s+words?\s+|(?:in|out)\s+(?!(?:the|this|that|my|an?)\b))?(.+)$", t)
    if m and m.group(1).strip():
        return {"kind": "type", "text": m.group(1).strip()}
    m = re.match(r"(?i)^press\s+(.+)$", t)
    if m:
        key = re.sub(r"\s+", " ", m.group(1).strip().lower())
        if key in KEYS:
            return {"kind": "press", "key": key}
    # "search for headphones": the page's own search box ("find" stays "where is": "find the print button")
    m = re.match(r"(?i)^(?:search(?:\s+for)?|look\s+for|look\s+up)\s+(.+)$", t)
    if m and m.group(1).strip():
        return {"kind": "search", "text": m.group(1).strip()}
    return None


# "go to Amazon and search for headphones", "type hello, then press enter"
_STEP_SPLIT = re.compile(r"(?i)\s*,?\s+(?:and\s+then|then|and)\s+|\s*,\s+")

# Asking to be SHOWN something, never to act: "where is scripts on this page?" circles the word; it must not be
# guessed into a search or a click (2026-11-16: the AI fallback read it as "search for scripts" and clicked Start).
FIND_QUESTION = re.compile(
    r"(?i)^\s*(?:where(?:'s|s|\s+is|\s+are|\s+does|\s+do|\s+can|\s+would)?\b|"
    r"can\s+you\s+(?:see|find|show|spot)\b|show\s+me\b|find\b|locate\b|point\s+(?:to|at|out)\b|"
    r"circle\b|highlight\b|help\s+me\s+find\b|i\s+(?:can'?t|can\s?not)\s+(?:find|see)\b)")


def _step(part: str) -> Optional[Dict[str, str]]:
    """One part of a chain: an action, or a "where is" to circle at that point ("go to Amazon and show me the
    cart")."""
    action = parse_action(part)
    if action is None and FIND_QUESTION.match(part):
        return {"kind": "find", "what": part}
    return action


_LOOK_THERE = re.compile(r"(?i)^(?:find|locate|search(?:\s+for)?|look\s+(?:for|up))\s+(?:me\s+)?(.+)$")
_FILE_PLACES = {"files": "", "downloads": "downloads", "documents": "documents", "pictures": "pictures",
                "music": "music", "videos": "videos", "desktop folder": "desktop"}


def _joined(parts: List[str]) -> List[str]:
    """Parts that only finish what the one before began, put back: "write a story about a cat / a dog", "type my name /
    address / phone number"."""
    out: List[str] = []
    for part in parts:
        before = _step(out[-1]) if out else None
        kind = (before or {}).get("kind")
        if kind in ("type", "type_in") and re.match(r"(?i)^my\b.+\s(?:in|into)\s", part):
            part = f"type {part}"                 # "type my name in the first box and my email in the second box"
        if _step(part) is None and (kind == "write" or kind in ("type", "note")
                                    and details.named(f"{before.get('text', '')} and {part}")):
            out[-1] += f" and {part}"
        else:
            out.append(part)
    return out


def _fresh_page(steps: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """ "open Notepad and write a story": on a new page of its own, not in the note Notepad opens again."""
    out: List[Dict[str, str]] = []
    for step in steps:
        before = out[-1] if out else {}
        app = next((n for n in NOTE_APPS if before.get("kind") == "open" and before["target"].lower() == n.lower()), None)
        if step["kind"] == "write" and app and step.get("app", app) == app:
            out[-1] = {**step, "app": app, "new": "yes"}
        else:
            out.append(step)
    return out


def _look_in_folders(steps: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """ "open my downloads and find the tax pdf" is one search in that folder, not a folder and then a look around the
    screen."""
    out: List[Dict[str, str]] = []
    for step in steps:
        before = out[-1] if out else {}
        if before.get("kind") == "place" and before.get("place") in _FILE_PLACES:
            where = _FILE_PLACES[before["place"]]
            if step["kind"] == "files":
                out[-1] = {**step, **({"in": where} if where and not step.get("in") else {})}
                continue
            m = _LOOK_THERE.match(step["what"]) if step["kind"] == "find" else None
            what = step["text"] if step["kind"] == "search" else m.group(1) if m else ""
            looked = files.looking_for(what, where) if what and not files.on_screen(what) else None
            if looked:
                out[-1] = looked
                continue
        out.append(step)
    return out


def parse_steps(text: str, resolve_part=None) -> Optional[List[Dict[str, str]]]:
    """The steps asked for, in order, or None when it isn't an action at all.

    Split at "and" / "then" / commas only when every part is an action: "type salt and pepper" stays one step.
    `resolve_part(text)` (the AI fallback) is tried for parts the words alone don't settle. A list longer than
    MAX_STEPS comes back whole; run() says it's too many rather than doing part of it."""
    t = (text or "").strip().rstrip(".!?").strip()
    if not t:
        return None
    place = places.parse(t)
    if place is not None:
        return [place]                            # whole first: "open the date and time settings" is one place
    parts = _joined([p.strip() for p in _STEP_SPLIT.split(t) if p and p.strip()])
    if len(parts) > 1 and not any(_step(p) for p in parts[1:]):
        found = _parse_files(t)                   # "find pictures and videos on my computer" is one search
        if found is not None:
            return [found]
    if FIND_QUESTION.match(t) and parse_action(parts[0]) is None:
        return None                               # a "where is": the find, never an action guessed by the AI
    if len(parts) > 1:
        steps = [_step(p) for p in parts]
        if all(steps):
            return _fresh_page(_look_in_folders(steps))
        if steps[0] and steps[0]["kind"] == "files":     # "find mp4 files and play the first one"
            return [steps[0], {"kind": "unknown", "text": re.split(_STEP_SPLIT, t, maxsplit=1)[1]}]
    whole = parse_action(t)
    if whole is not None and whole["kind"] != "goto":
        return [whole]                            # "type salt and pepper", "click save and close"
    if len(parts) > 1 and resolve_part is not None and len(parts) <= MAX_STEPS + 1:
        steps = [_step(p) or resolve_part(p) for p in parts]
        if all(steps):
            return _fresh_page(_look_in_folders(steps))
    if whole is not None:
        # "go to Amazon and <something not understood>": go there, and say what was left
        rest = t[len(parts[0]):].strip(" ,") if len(parts) > 1 else ""
        rest = re.sub(r"(?i)^(?:and\s+then|then|and)\s+", "", rest)
        return [whole, {"kind": "unknown", "text": rest}] if rest else [whole]
    if resolve_part is not None:
        one = resolve_part(t)
        return [one] if one else None
    return None


def _resolve_url(target: str) -> Tuple[Optional[str], str]:
    """A goto target to (its address, the label to show). None for an address nobody has told us: it's looked up in
    the browser instead, and the person picks. (Until 2026-12-29 the AI was asked for it, and a wrong guess for "my
    bank" opens whoever's site that is.)"""
    t = target.strip()
    low = t.lower()
    if re.fullmatch(r"[\w\- ]+\.(?:exe|lnk|msc)", low):       # "start notepad.exe" is a program, not a site
        return None, t
    if low.startswith(("http://", "https://")):
        return t, t
    if "." in t and " " not in t:
        return "https://" + t, t
    name = re.sub(r"^the\s+|(?:\.com|(?:'s)?\s+(?:web\s?site|web\s?page|home\s?page|site))$", "", low).strip()
    return SITES.get(name) or MORE_SITES.get(name), t


PICK_ONE = "Pick the right one from the list"


def _screen_bounds() -> Tuple[int, int, int, int]:
    """All screens together: left, top, right, bottom, the last two inclusive."""
    try:
        u = ctypes.windll.user32
        left, top, w, h = (u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        if w > 0 and h > 0:
            return (left, top, left + w - 1, top + h - 1)
    except Exception:
        pass
    return (0, 0, 1919, 1079)


def _work_area() -> Tuple[int, int, int, int]:
    """The usable screen: the full screen minus the taskbar (and any other app bar).

    _screen_bounds includes the taskbar, so a box only half visible at the
    bottom has its centre on the taskbar and still counts as "on screen"
    there -- clicking its centre then clicks the taskbar, not the box. The
    work area (SPI_GETWORKAREA) ends at the top of the taskbar, so it is
    the area a box must be fully inside to be safely clickable.
    Falls back to the full screen bounds if the call fails.
    """
    try:
        class _WorkRect(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
        r = _WorkRect()
        SPI_GETWORKAREA = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(r), 0):
            if r.right > r.left and r.bottom > r.top:
                return (r.left, r.top, r.right - 1, r.bottom - 1)
    except Exception:
        pass
    return _screen_bounds()


def _clamp_rect(rect: Rect) -> Rect:
    left, top, right, bottom = _screen_bounds()
    l, t, r, b = rect
    l = min(max(l, left), right)
    r = min(max(r, left), right)
    t = min(max(t, top), bottom)
    b = min(max(b, top), bottom)
    return (l, t, max(r, l + 1), max(b, t + 1))


def _center(rect: Rect) -> Tuple[int, int]:
    left, top, right, bottom = _screen_bounds()
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    return min(max(cx, left), right), min(max(cy, top), bottom)


def _is_browser(ctrl) -> bool:
    """True only for a real browser process (Edge/Chrome/Firefox), never an Electron app."""
    try:
        pid = getattr(ctrl, "ProcessId", None)
        if pid is None:
            return False
        return psutil.Process(pid).name().lower() in _BROWSER_PROCS
    except Exception:
        return False


def _find_browser():
    """The browser window: the one in front first, then any open top-level window."""
    try:
        front = auto.GetForegroundControl()
        top = front.GetTopLevelControl() if front is not None else None
        if top is not None and _is_browser(top):
            return top
    except Exception:
        pass
    try:
        root = auto.GetRootControl()
        for ctrl, depth in auto.WalkControl(root, maxDepth=1):
            if depth and _is_browser(ctrl):
                return ctrl
    except Exception:
        pass
    return None


def _address_bar(browser) -> Optional[Rect]:
    """The address bar: the widest Edit near the top of the browser window."""
    best: Optional[Rect] = None
    try:
        seen = 0
        for ctrl, _depth in auto.WalkControl(browser, maxDepth=12):
            seen += 1
            if seen > 400:  # a browser tree is huge; the bar is near the top of it
                break
            try:
                if ctrl.ControlTypeName != "EditControl":
                    continue
                r = ctrl.BoundingRectangle
                w, h = r.right - r.left, r.bottom - r.top
                if w < 200 or h < 15 or h > 60:
                    continue
                rect = (r.left, r.top, r.right, r.bottom)
                if best is None or rect[1] < best[1]:
                    best = rect
                if best and best[1] < 120 and (best[2] - best[0]) > 400:
                    break  # almost certainly it; stop walking
            except Exception:
                continue
    except Exception:
        pass
    return best


def _window_top_rect(browser) -> Rect:
    """Where the address bar ought to be, when the tree won't say: top-centre of the window."""
    try:
        r = browser.BoundingRectangle
        cx = (r.left + r.right) // 2
        return _clamp_rect((cx - 200, r.top + 8, cx + 200, r.top + 38))
    except Exception:
        return (760, 8, 1160, 38)


def _fly_to(overlay, plane_xy: Tuple[int, int], rect: Rect) -> Tuple[int, int]:
    """Plane to the rect, wait for it to arrive, real mouse to its centre. Returns the centre."""
    cx, cy = _center(_clamp_rect(rect))
    overlay.play(plane_xy, [rect])
    _sleep(FLY_S)
    _move_mouse(cx, cy)
    return cx, cy


def _fly_and_click(overlay, plane_xy: Tuple[int, int], rect: Rect) -> Tuple[int, int]:
    cx, cy = _fly_to(overlay, plane_xy, rect)
    auto.Click(cx, cy)
    return cx, cy


def _move_to(overlay, plane_xy: Tuple[int, int], rect: Rect, wait_s: float = FLY_S) -> Tuple[int, int]:
    """Plane to the rect's centre with no ring, wait for it to arrive, real mouse to its centre. Returns the centre."""
    cx, cy = _center(_clamp_rect(rect))
    overlay.move_to(plane_xy, (cx, cy))
    _sleep(wait_s)
    _move_mouse(cx, cy)
    return cx, cy


def _move_and_click(overlay, plane_xy: Tuple[int, int], rect: Rect, wait_s: float = FLY_S) -> Tuple[int, int]:
    cx, cy = _move_to(overlay, plane_xy, rect, wait_s=wait_s)
    auto.Click(cx, cy)
    return cx, cy


def _do_goto(target: str, overlay, bar, plane_xy: Tuple[int, int], look_up: bool = False) -> str:
    url, label = (None, target) if look_up else _resolve_url(target)
    went = f"Went to {label}" if url else f"Looked up {label}" if look_up else f"Looked up {label}. {PICK_ONE}"
    browser = _find_browser()
    if browser is not None:
        try:
            browser.SetFocus()
        except Exception:
            pass
        if bar is not None:
            bar.status(f"Opening {label} in a new tab..." if url else f"Looking up {label}...", "busy")
        rect = _address_bar(browser) or _window_top_rect(browser)
        _fly_to(overlay, plane_xy, rect)
        auto.SendKeys("{Ctrl}t")      # a new tab, so the open page is never clobbered
        _sleep(0.4)
        auto.SendKeys("{Ctrl}l")      # focus the address bar
        _type_literally(url or f"? {label}")            # "? " makes it a search, whatever the words look like
        auto.SendKeys("{Enter}")
        return went
    if bar is not None:
        bar.status(f"Opening your browser to {label}..." if url else f"Looking up {label}...", "busy")
    try:
        if not webbrowser.open(url or "https://www.google.com/search?q=" + quote_plus(label)):
            return "I couldn't open a browser. Is one installed?"
    except Exception:
        return "I couldn't open a browser. Is one installed?"
    for _ in range(16):  # ~8 s for the window to appear
        _sleep(0.5)
        browser = _find_browser()
        if browser is not None:
            break
    if browser is not None:
        rect = _address_bar(browser) or _window_top_rect(browser)
        _fly_to(overlay, plane_xy, rect)
    return went


def _do_click(what: str, snap, llm, overlay, plane_xy: Tuple[int, int]) -> str:
    result = point_me.find(what, snap, llm)
    if not result["found"]:
        return result["message"]
    label = result.get("label") or what
    if RISKY_CLICK.search(label) or RISKY_CLICK.search(what):
        # Buying, sending, deleting: the person makes that click. The plane shows them where.
        overlay.play(plane_xy, [result["rect"]])
        raise _Stop(f"\"{label}\" looks like it sends, buys or deletes something, so I've circled it for you to "
                    "click yourself.")
    _fly_and_click(overlay, plane_xy, result["rect"])
    return f"Clicked {label}"


def _do_type_in(text: str, field: str, snap, llm, overlay, plane_xy: Tuple[int, int]) -> str:
    if profile_questions.is_password_label(field):
        raise _Stop("That's a password box. I never type passwords: that one's yours.")
    # "the search box" on a page isn't the browser's address bar, unless that's the box they named
    wants_address = bool(re.search(r"(?i)address|url", field))
    boxes = _text_boxes(snap, keep_address_bar=wants_address)
    if snap is not None and snap.items and not boxes.items:
        return f"I couldn't find a box called {field} on your screen."
    result = point_me.find(field, boxes, llm, use_picture=False)
    if not result["found"]:
        return result["message"]
    _fly_and_click(overlay, plane_xy, result["rect"])
    if not wants_address:
        _not_the_address_bar(field)
    _ready_to_type(field)
    _type_literally(text)
    _check_typed(text, field)
    return f"Typed it into {field}"


# The browser's own address bar (Edge and Chrome name it "Address and search bar"; Firefox "Search with Google or
# enter address"). It's what "go to" types into; "search for X" means the page's or app's own search box.
BROWSER_ADDRESS_BAR = re.compile(r"(?i)address and search bar|search or enter (?:web )?address|type a url|"
                                 r"search with \w+ or enter address|enter address")


TEXT_BOX_KINDS = ("Edit", "ComboBox")


def _text_boxes(snap, keep_address_bar: bool = False):
    """Only the boxes you can type in, for "search" and "type X in Y": a link or a bookmark can never be picked as
    "the search box" (2026-11-16: a bookmark was clicked), and never the browser's address bar unless asked for
    (it searched the web from there). Numbered 1..n again for the AI."""
    if snap is None or not snap.items:
        return snap                             # nothing read at all: the find says so
    keep = [i for i in snap.items if i.kind in TEXT_BOX_KINDS
            and (keep_address_bar or not BROWSER_ADDRESS_BAR.search(i.name or ""))]
    return replace(snap, items=[replace(i, n=k) for k, i in enumerate(keep, 1)])


def _not_the_address_bar(where: str) -> None:
    """After the click: if the keyboard ended up in the address bar anyway, let go of it and stop."""
    f = _focused()
    if f and BROWSER_ADDRESS_BAR.search(str(f.get("name") or "")):
        auto.SendKeys("{Esc}")
        raise _LookAgain(f"I couldn't find {where} on the page, only the browser's address bar. If the page is still "
                    "loading, ask again in a moment.")


def _do_search(text: str, snap, llm, overlay, plane_xy: Tuple[int, int]) -> str:
    """The page's or app's own search box (never the browser's address bar): click it, replace what's there, type,
    Enter."""
    boxes = _text_boxes(snap)
    named = [i for i in boxes.items if re.search(r"(?i)\bsearch", i.name or "")] if boxes else []
    if len(named) == 1:                         # one box that says it's the search box ("Search Amazon"): that one
        rect = named[0].rect
    else:
        if named:
            boxes = replace(boxes, items=[replace(i, n=k) for k, i in enumerate(named, 1)])
        if snap is not None and snap.items and not boxes.items:
            return "I couldn't find a search box on your screen."
        # No picture fallback: a guess from the screenshot could land on a link, as a list pick of anything did
        result = point_me.find("the search box on the page", boxes, llm, use_picture=False)
        if not result["found"]:
            return "I couldn't find a search box on your screen."
        rect = result["rect"]
    _fly_and_click(overlay, plane_xy, rect)
    _not_the_address_bar("a search box")
    _ready_to_type("the search box")
    auto.SendKeys("{Ctrl}a")                    # replace an earlier search, don't add to it
    _type_literally(text)
    _check_typed(text, "the search box")
    auto.SendKeys("{Enter}")
    return f"Searched for {text}"


def _wait_for_window(matches, seconds: float = 8.0) -> Optional[Dict[str, object]]:
    """Waits for a window that `matches(front_window)` to come to the front. The window, or None."""
    for _ in range(int(seconds / 0.25)):
        front = _front_window()
        if matches(front):
            return front
        _sleep(0.25)
    return None


def _window_handles() -> set:
    """Every top-level window open now (their handles)."""
    handles: set = set()
    try:
        from ctypes import wintypes
        proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(
            lambda hwnd, _l: handles.add(int(hwnd)) or True)
        ctypes.windll.user32.EnumWindows(proc, 0)
    except Exception:
        pass
    return handles


def _is_the_app(app: "apps.App", existing: set):
    """Whether a window in front is the app just opened: its name is in the title ("Untitled - Notepad"), or it's a
    window that didn't exist before the launch. Never a window that was already open and merely came back to the
    front (the bar hiding hands the front back to the app behind it: 2026-11-16 the plane ringed Antigravity's title
    bar for "open notepad"), and never Lite's own."""
    name = app.name.lower()

    def matches(front) -> bool:
        if not front.get("hwnd") or front.get("pid") == os.getpid():
            return False
        return name in str(front["title"]).lower() or front["hwnd"] not in existing
    return matches


def _open_and_wait(app: "apps.App", overlay, plane_xy: Tuple[int, int], matches=None) -> Optional[Dict[str, object]]:
    """Opens the app and waits for its window in front; the plane rings its title bar. The window, or None."""
    existing = _window_handles()
    if not apps.open_app(app):
        return None
    window = _wait_for_window(matches or _is_the_app(app, existing))
    if window is not None and window.get("rect") and overlay is not None:
        l, t, r, _b = window["rect"]
        overlay.play(plane_xy, [_clamp_rect((l, t, r, t + 40))])
    return window


def _do_open(target: str, llm, overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """ "open X": an app from the Start menu, or the website when there's no such app. When X could be either (an
    app that's also a website), or a few apps could be it, the person picks in the bar."""
    found = apps.find(target)
    if not found:
        _hand_back(bar)
        return _do_goto(target, overlay, bar, plane_xy)
    key = re.sub(r"^(?:the|my)\s+", "", target.lower().strip())
    site = SITES.get(key)
    exact = [a for a in found if a.name.lower() == key]
    if site:
        app = (exact or found)[0]
        pick = _choose(bar, f"Open {app.name}: the app, or the website?", [f"The {app.name} app", f"{target} website"])
        if pick is None:
            raise _Stop("Okay, I didn't open anything.")
        if pick == 1:
            _hand_back(bar)
            return _do_goto(target, overlay, bar, plane_xy)
    elif len(found) > 1 and not exact:
        pick = _choose(bar, "Which one did you mean?", [a.name for a in found[:3]])
        if pick is None:
            raise _Stop("Okay, I didn't open anything.")
        app = found[pick]
    else:
        app = (exact or found)[0]
    _hand_back(bar)
    if bar is not None:
        bar.status(f"Opening {app.name}", "busy")
    if _open_and_wait(app, overlay, plane_xy) is None:
        return f"I couldn't see {app.name} come up. It may still be opening."
    return f"Opened {app.name}"


def _on_this_screen(name: str, snap) -> List[Rect]:
    """Where the window in front has something with exactly this name."""
    w = getattr(snap, "window_rect", None)
    return [i.rect for i in (getattr(snap, "items", None) or []) if i.name.strip().lower() == name.lower()
            and (w is None or w[0] <= i.center()[0] <= w[2] and w[1] <= i.center()[1] <= w[3])]


def _do_place(action: Dict[str, str], snap, overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """ "show me the desktop", "open my downloads": a place of the computer's own (core/places.py)."""
    place = places.BY_KEY[action["place"]]
    here = _on_this_screen(action["ask"], snap) if action.get("ask") else []
    if here:
        pick = _choose(bar, "Which settings?", ["Windows settings", "The ones on this screen"])
        if pick is None:
            raise _Stop("Okay, I left it.")
        if pick == 1:
            _hand_back(bar)
            overlay.play(plane_xy, here[:1])
            return f"There's {action['ask']}"
    _hand_back(bar)
    message = places.go(place)
    if message is None:
        return f"I couldn't open that. Try asking \"how do I open {place.key}?\" and I'll show you the way."
    return message


def _window_of(name: str) -> int:
    """An open window of this app, or 0."""
    found = windows.of(name)
    return found[0].hwnd if found else 0


def _bring_to_front(hwnd: int) -> bool:
    """Puts a window in front, opening it up again if it was minimized. False if Windows wouldn't."""
    from ctypes import wintypes
    u32, window = ctypes.windll.user32, wintypes.HWND(hwnd)
    if u32.IsIconic(window):
        u32.ShowWindow(window, 9)                               # SW_RESTORE
    if not u32.SetForegroundWindow(window):
        u32.SwitchToThisWindow(window, True)
    _sleep(0.3)
    return _front_window()["hwnd"] == hwnd


def _do_show_app(action: Dict[str, str], snap, llm, overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """ "show me Chrome": the window they already have open, or the app opened when there's none."""
    name = action["target"]
    if action.get("ask"):
        pick = _choose(bar, f"Open {name}, or point to it on this screen?", [f"Open {name}", "Point to it"])
        if pick is None:
            raise _Stop("Okay, I left it.")
        if pick == 1:
            _hand_back(bar)
            return _point_at(action["ask"], snap, llm, overlay, plane_xy)
    hwnd = _window_of(name)
    if not hwnd and (near := windows.nearly(name)):          # "antigravity", and Antigravity IDE is what's open
        hwnd, name = near[0].hwnd, windows.app_name(near[0])
    if not hwnd and action.get("on") and not apps.find(name):
        _hand_back(bar)
        return _do_click(f"the {name} icon in the taskbar", snap, llm, overlay, plane_xy)
    if not hwnd:
        return _do_open(name, llm, overlay, bar, plane_xy)
    _hand_back(bar)
    if not _bring_to_front(hwnd):
        return f"I couldn't bring {name} to the front. It's open: look for it on the taskbar."
    rect = _front_window().get("rect")
    if rect and overlay is not None:
        overlay.play(plane_xy, [_clamp_rect((rect[0], rect[1], rect[2], rect[1] + 40))])
    return f"Here's {name}"


CLOSES_S = 2.5
_KEEPS_TABS = {"msedge", "chrome", "firefox", "brave", "opera"}


def _short(title: str, most: int = 42) -> str:
    return title if len(title) <= most else title[:most - 3].rstrip() + "..."


def _do_close(target: str, bar) -> str:
    """Closes one window the way its X does. Which one, and a browser with all its tabs, are asked about first."""
    if target == "this window":
        _hand_back(bar)
        front = _front_window()["hwnd"]
        found = [w for w in windows.open_now() if w.hwnd == front]
        if not found:
            raise _Stop("There's no window in front to close.")
        target = "that window"
    else:
        found = windows.of(target)
        if not found:
            near = windows.nearly(target)
            if not near:
                raise _Stop(f"{target} isn't open.")
            name = windows.app_name(near[0])
            if _choose(bar, f"{target} isn't open, but {name} is. Close that?", [f"Close {name}", "Leave it"]) != 0:
                raise _Stop("Okay, I left it open.")
            found, target = near[:1], name
        elif len(found) > 1:
            pick = _choose(bar, f"Which {target} window?", [_short(w.title) for w in found[:4]])
            if pick is None:
                raise _Stop("Okay, I left them open.")
            found = [found[pick]]
        elif found[0].process in _KEEPS_TABS:
            if _choose(bar, f"Close {target} and all its tabs?", ["Close it", "Leave it"]) != 0:
                raise _Stop("Okay, I left it open.")
        _hand_back(bar)
    windows.close(found[0].hwnd)
    for _ in range(int(CLOSES_S / 0.25)):
        _sleep(0.25)
        if not windows.still_there(found[0].hwnd):
            return f"Closed {target}"
    raise _Stop(f"I asked {target} to close and it's still open. It may be asking you something first, like whether to "
                "save.")


def _do_type(action: Dict[str, str], snap, llm, overlay, plane_xy: Tuple[int, int]) -> str:
    """Types where the cursor is. When it isn't in a box and they said "the box", the one on the screen is found."""
    text = action["text"]
    try:
        _ready_to_type()
    except _Stop as e:
        boxes = _text_boxes(snap) if action.get("field") and str(e) == CLICK_FIRST else None
        if not boxes or not boxes.items:
            raise
        return _do_type_in(text, action["field"], snap, llm, overlay, plane_xy)
    _put_text(text)
    _check_typed(text)
    return "Typed it"


def _do_write(action: Dict[str, str], overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """What the AI wrote (_prepare), put where the cursor is. With nowhere to type it, on a new page in Notepad."""
    app, text = action.get("app"), action["text"]
    _hand_back(bar)
    here = app is None or not action.get("new") and _front_window()["process"] in NOTE_APPS[app]["processes"]
    if here:
        try:
            _ready_to_type()
            _put_text(text)
            _check_typed(text)
            return f"Wrote {action['about']}"
        except _Stop as e:
            if str(e) != CLICK_FIRST:
                raise
    return _do_note(text, app or "Notepad", overlay, bar, plane_xy)


def _boxes_for(keys: List[str], snap) -> set:
    """Which of these details the form on the screen has a box of its own for."""
    boxes = _text_boxes(snap)
    labels = [i.name for i in boxes.items] if boxes is not None and boxes.items else []
    return {k for k in map(_match_field, labels) if k and k in _with_parts(keys)}


def _with_parts(keys: List[str]) -> set:
    """A form may ask for a name or an address in parts."""
    more = {"full_name": ("first_name", "last_name"), "address": ("city", "state", "zip")}
    return {k for key in keys for k in (key, *more.get(key, ()))}


def _do_details(action: Dict[str, str], snap, llm, overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """ "type my name, address and phone number": each in its own box when the form has them, else where the cursor is."""
    known: Dict[str, str] = action["values"]                 # type: ignore[assignment]
    boxes = _boxes_for(list(known), snap)
    if len(known) > 1 and len(boxes) > 1:
        return _do_fill_form(snap, overlay, bar, plane_xy, only=_with_parts(list(known)))
    f = _focused()
    page = f is not None and f["kind"] == "Document"
    text = ("\n" if page else ", ").join(known.values())
    said = _do_type({**action, "text": text}, snap, llm, overlay, plane_xy)
    return f"Typed your {', '.join(details.SAYS.get(k, k.replace('_', ' ')) for k in known)}" if said == "Typed it" else said


def _prepare(steps: List[Dict[str, str]], llm, bar) -> List[Dict[str, str]]:
    """What a step needs before anything on the screen is touched, while the bar is still up to say so: the AI's
    writing, and the person's own details. Raises _Stop when it can't be had."""
    out = []
    for step in steps:
        kind, text = step.get("kind"), step.get("text", "")
        if kind == "write" and not text:
            if bar is not None:
                bar.status(f"Writing {_short(step['about'], 60)}", "busy")
            try:
                text = writing.compose(step["about"], llm)
            except LLMUnavailable as e:
                raise _Stop(str(e))
            if bar is not None and getattr(bar, "visible", True) is False:
                raise _Stop("Okay, I left it.")              # closed while it was writing
            if not text:
                raise _Stop("The AI didn't write anything. Try again.")
            step = {**step, "text": text}
        elif kind in ("type", "type_in", "note") and (keys := details.named(text)):
            known, missing = details.values(keys)
            if missing:
                raise _Stop(details.ask_for(missing))
            step = {**step, "text": ("\n" if kind == "note" else ", ").join(known.values())}
            if kind == "type":
                step = {**step, "kind": "details", "values": known}
        out.append(step)
    return out


def _point_at(what: str, snap, llm, overlay, plane_xy: Tuple[int, int]) -> str:
    result = point_me.find(what, snap, llm)
    if not result["found"]:
        return result["message"]
    overlay.play(plane_xy, result["rects"])
    return f"There's {result.get('label') or 'it'}"


def _note_options(choice: Optional[str]) -> List[Tuple[str, Optional["apps.App"]]]:
    """Where a note can go, the one picked last time first: the note apps installed, then Lite's own notes."""
    options: List[Tuple[str, Optional[apps.App]]] = []
    for name in NOTE_APPS:
        found = [a for a in apps.find(name) if a.name.lower() == name.lower()]
        if found:
            options.append((name, found[0]))
    options.append((LITE_NOTES, None))
    last = (load_config().get("point_me") or {}).get("note_app")
    if choice:
        return [o for o in options if o[0] == choice] or options[-1:]
    return sorted(options, key=lambda o: o[0] != last)


def _remember_note_app(name: str) -> None:
    try:
        with editing_config() as cfg:
            pm = dict(cfg.get("point_me") or {})
            pm["note_app"] = name
            cfg["point_me"] = pm
    except Exception as e:
        logger.warning("Couldn't remember the note app: %s", e)


def _do_note(text: str, choice: Optional[str], overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """ "write a note saying …": the person picks where (Notepad, Sticky Notes, Lite's notes) unless they said."""
    options = _note_options(choice)
    if len(options) > 1:
        pick = _choose(bar, "Where should I write it?", [name for name, _ in options])
        if pick is None:
            raise _Stop("Okay, I didn't write it anywhere.")
        name, app = options[pick]
        _remember_note_app(name)
    else:
        name, app = options[0]
    _hand_back(bar)

    if app is None:                                         # Lite's own Notes & Memory: no app, no typing
        if not text:
            raise _Stop("What should the note say? Ask again with the words, like \"write a note saying buy milk\".")
        from core.memory import MemoryDB
        title = " ".join(text.split()[:6])
        MemoryDB().save_note(title + ("…" if len(text.split()) > 6 else ""), text)
        return "Saved it to Lite's notes"

    spec = NOTE_APPS[name]
    procs, title = spec["processes"], str(spec["title"])
    is_it = lambda f: f["process"] in procs or title in str(f["title"]).lower()  # noqa: E731
    if bar is not None:
        bar.status(f"Opening {name}", "busy")
    if _open_and_wait(app, overlay, plane_xy, matches=is_it) is None:
        return f"I couldn't see {name} come up, so I didn't type."
    auto.SendKeys(str(spec["new"]))                        # a fresh note, never on top of an old one
    _sleep(0.8)
    if not is_it(_front_window()):                         # it's not in front any more: don't type somewhere else
        raise _Stop(f"I opened {name}, but it isn't in front any more, so I didn't type.")
    if not text:
        return f"Opened {spec['done']} for you"
    _put_text(text)
    try:
        _check_typed(text, f"the {name} note")
    except _Stop:
        # The note is ours (a fresh one this step made), so clearing it and typing it again, slower, is safe
        logger.warning("The %s note didn't read back right; typing it again, slower", name)
        if not is_it(_front_window()):
            raise _Stop(f"The note in {name} didn't come out right, and {name} isn't in front any more. Have a look.")
        auto.SendKeys("{Ctrl}a{Delete}")
        _sleep(0.3)
        _type_literally(text, SLOW_TYPE_INTERVAL_S)
        _check_typed(text, f"the {name} note")
    return f"Wrote it in {spec['done']}"


# What a form's box asks for -> the profile's own name for it. Most specific first: "first name" before "name".
_FIELD_WORDS = [(re.compile(rf"\b(?:{words})\b"), key) for words, key in (
    (r"first (?:and |& )?last(?: name)?|full (?:legal )?name|fullname", "full_name"),
    (r"first ?name|given name|forename|fname|name first", "first_name"),
    (r"last ?name|surname|family name|lname|name last", "last_name"),
    (r"middle ?name|name middle", "middle_name"), (r"nick ?name", "nickname"),
    (r"(?:company|organi[sz]ation)(?: name)?", "company"),
    (r"date of birth|birth ?date|birth ?day|dob", "dob"),
    (r"e ?mail(?: address)?(?: or (?:mobile |cell )?(?:tele)?phone(?: number)?)?", "email"),
    (r"(?:cell|mobile|home|tele)? ?phone|mobile|cell|tel", "phone"),
    (r"(?:zip|postal|post)(?: ?code)?(?: (?:or )?(?:zip|postal|post)(?: ?code)?)?", "zip"),
    (r"city(?: (?:or )?town)?|town(?: (?:or )?city)?", "city"),
    (r"state(?: (?:or )?(?:province|territory|region))*|province", "state"), (r"country(?: (?:or )?region)?", "country"),
    (r"street(?: address)?|address", "address"), (r"name", "full_name"),
)]
# Words that can stand beside those and change nothing: "Your home address, line 1 (required)"
_BESIDE = frozenset("""a an and add as at best billing by choose complete confirm contact current daytime delivery
    details dd enter evening field fill for hello here home i in input is it legal line mailing main mandatory mm my no
    number of on one optional permanent personal physical please preferred primary provide re reach required
    residential s select shipping t tell the this to us valid verify we what where write you your yy yyyy 1""".split())
_SECOND_LINE = re.compile(r"(?i)\b(?:address|street)\W*(?:line\W*)?2\b|\baddress\b.*\bline\W*2\b|"
                          r"^\W*(?:apt|apartment|suite|unit)\b")
# Boxes Lite leaves alone, as it does passwords: it never keeps these, so it doesn't ask for them either
_PRIVATE_BOX = re.compile(r"(?i)\bcards?\b|\bcvv2?\b|\bcvc\b|\bsecurity\W+(?:code|number|answer|question)|\bexpir|"
                          r"\bssn\b|\bsocial\W+security|\brouting\b|\baccount\W+(?:number|no)\b|\biban\b|\bpassport|"
                          r"\blicen[cs]e\b|\b(?:one[\W_]+time|verification)\W+code\b|\bcaptcha\b")


def _match_field(label: str) -> Optional[str]:
    """What of theirs a box asks for, or None. Every word has to fit: "Emergency contact phone", "Name of school" and
    "Statement date" have a word of theirs in them and ask for something else. A box that isn't understood is left
    empty and asked about, which is easy to put right; the wrong thing in it can go unseen until it's sent."""
    # firstName, billing_city
    low = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label or "").lower().replace("\u2019", "'")
    low = re.sub(r"\S+@\S+|\b(?:e\.g|ex|eg|example|such as)\b.*", " ", low)                      # its example
    low = re.sub(r"^(?:please )?type ", "", " ".join(re.sub(r"[^a-z0-9&]+", " ", low).split()))
    if _SECOND_LINE.search(low):
        return None
    if low in ("first", "last"):
        return f"{low}_name"
    keys = set()
    for words, key in _FIELD_WORDS:
        low, times = words.subn(" ", low)
        if times:
            keys.add(key)
    if len(keys) != 1 or any(w not in _BESIDE and not re.fullmatch(r"\d{3,}", w) for w in low.split()):
        return None
    return keys.pop()


def _profile() -> Dict[str, str]:
    """The user's details for filling forms, from the app config (never a default)."""
    try:
        cfg = load_config()
        profile = cfg.get("profile") or {}
        return {str(k): str(v) for k, v in profile.items() if v}
    except Exception:
        return {}


_SCROLL_ITEM_PATTERN_ID = 10017  # uiautomation PatternId.ScrollItemPattern
_VALUE_PATTERN_ID = 10002  # uiautomation PatternId.ValuePattern
_TEXT_PATTERN_ID = 10014  # uiautomation PatternId.TextPattern
READ_BACK_MAX = 20000      # a document longer than this isn't read back (it would be slow, and the check skips it)
_FILL_FLY_S = 0.3  # plane-fly wait per field while filling (the plane still goes there; it just does not linger)

def _live_rect_of(ctrl):
    """This element's current rect, read live. None if unreadable."""
    if ctrl is None:
        return None
    try:
        r = ctrl.BoundingRectangle
        return (r.left, r.top, r.right, r.bottom)
    except Exception:
        return None


def _live_value_of(ctrl):
    """This element's current text via its Value pattern. None when the pattern is unavailable."""
    if ctrl is None:
        return None
    try:
        pat = ctrl.GetPattern(_VALUE_PATTERN_ID)
    except Exception:
        return None
    if pat is None:
        return None
    try:
        v = pat.Value
    except Exception:
        return None
    if isinstance(v, str):
        return v
    return str(v) if v is not None else None


def _scroll_item_into_view(ctrl):
    """Scroll this element into view through its ScrollItem pattern only.

    No mouse move, no click, no wheel, no typing: a read-only scroll.
    Returns the element's live rect afterwards, or None if it cannot be read.
    """
    if ctrl is None:
        return None
    try:
        pat = ctrl.GetPattern(_SCROLL_ITEM_PATTERN_ID)
    except Exception:
        pat = None
    if pat is not None:
        try:
            pat.ScrollIntoView(waitTime=0.1)
        except Exception:
            pass
    return _live_rect_of(ctrl)


def _do_fill_form(snap, overlay, bar, plane_xy: Tuple[int, int], only: Optional[set] = None) -> str:
    """Fills the form on screen with the profile. Never a password, never submits. only: just these details' boxes.

    One bulk read, then one pass, top to bottom. The fields come from a
    single cached UIA read of the browser window
    (screen_read.read_form_fields): Name, BoundingRectangle and ControlType
    for every Edit/ComboBox, including below-fold fields (they arrive with
    real off-screen rects), in one call. The bulk read is the read phase;
    the click/type loop is the write phase, and no property is read in the
    middle of it except one cheap live rect per field (its position moves
    when it scrolls into view) and one Value check that the value landed.
    A field is scrolled into view through its own element (ScrollIntoView,
    one wheel step if that is unavailable), then clicked at its live rect
    once the whole rect is inside the work area (above the taskbar). A
    field with no profile value becomes a question for the agent chat.
    Between fields the fill yields briefly, so the browser can process
    the scroll and the typing instead of the fill starving it. There is
    no re-snapshot, no discover loop, no focus juggling, no polling.
    """
    profile = _profile()
    work = _work_area()
    bounds = _screen_bounds()

    def _fully_visible(rect: Rect) -> bool:
        # The whole box must be inside the usable screen (above the taskbar),
        # not just its centre: a box only half visible at the bottom has its
        # centre on the taskbar, so clicking its centre clicks the taskbar.
        return (work[0] <= rect[0] and work[1] <= rect[1]
                and rect[2] <= work[2] and rect[3] <= work[3])

    def _bring_into_view(ctrl):
        """Scroll this element into view; return its live rect, or None.

        One ScrollIntoView; if that is unavailable or leaves it out of
        view, one wheel step with the mouse over the page. No retry loop:
        a field still not fully visible after those two tries is reported
        unreached.
        """
        if ctrl is None:
            return None  # no element to scroll: nothing to bring into view
        rect = _scroll_item_into_view(ctrl)
        if rect is not None and _fully_visible(rect):
            return rect
        # ScrollIntoView unavailable or not enough: one wheel step, mouse
        # over the page so the wheel scrolls the form.
        _move_mouse((bounds[0] + bounds[2]) // 2, (bounds[1] + bounds[3]) // 2)
        auto.WheelDown(wheelTimes=3)
        _sleep(0.4)  # let the page settle
        rect = _live_rect_of(ctrl)
        if rect is not None and _fully_visible(rect):
            return rect
        return None

    def _is_chrome(item) -> bool:
        # A box the size of the screen, or the browser's own address bar, is
        # not a form field.
        w = item.rect[2] - item.rect[0]
        h = item.rect[3] - item.rect[1]
        return w > 1200 or h > 120 or "address and search" in (item.name or "").lower()

    def _fields() -> list:
        # Every form field, in top-to-bottom order. The bulk read is primary:
        # it returns the below-fold fields too, so there is no discover pass.
        # The snapshot passed to do() (from the hotkey press, before the bar
        # showed) is the fallback when there is no browser window to read.
        try:
            browser = _find_browser()
        except Exception:
            browser = None
        if browser is not None:
            try:
                items = screen_read.read_form_fields(browser)
            except Exception:
                items = []
            if items:
                items = [i for i in items if i.kind in ("Edit", "ComboBox")]
                items.sort(key=lambda i: (i.rect[1], i.rect[0]))
                return items
        items = (snap.items if snap is not None else []) or []
        items = [i for i in items if i.kind in ("Edit", "ComboBox")]
        items.sort(key=lambda i: (i.rect[1], i.rect[0]))
        return items

    fields = _fields()
    if not fields:
        return "I couldn't find a form to fill in on your screen."

    filled: list = []
    passwords = 0
    private: list = []
    chrome = 0
    unknowns: list = []
    unreached: list = []
    not_landed: list = []
    seen: set = set()
    taken_over = False
    for item in fields:
        label = (item.name or "").strip()
        if not label or label in seen:
            continue
        try:
            _check_still_mine()
        except _Stop:
            taken_over = True
            break
        seen.add(label)
        if _is_chrome(item):
            chrome += 1
            continue
        if profile_questions.is_password_label(label):
            passwords += 1
            continue
        if _PRIVATE_BOX.search(label):
            private.append(label)
            continue
        if _SECOND_LINE.search(label):                       # most people have nothing for it
            continue
        key = _match_field(label)
        if only is not None and (key not in only or not profile.get(key)):
            continue                                         # not one of the details they asked for
        # A box of its own ("Favourite colour") goes by its label, which is what the chat saves the answer under
        pkey = key or re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "field"
        value = (profile.get(pkey) or "").strip()
        if not value:
            if key is None:
                question = f"What should I put in the '{label}' box?"
            else:
                question = f"What is your {key.replace('_', ' ')}?"
            profile_questions.add(label, question, pkey)
            unknowns.append(label)
            continue
        # Only a field we are about to click needs to be fully visible.
        rect = item.rect
        if not _fully_visible(rect):
            rect = _bring_into_view(getattr(item, "ctrl", None))
        if rect is None or not _fully_visible(rect):
            unreached.append(label)
            continue
        plane_xy = _move_and_click(overlay, plane_xy, rect, wait_s=_FILL_FLY_S)
        auto.SendKeys("{Ctrl}a")  # select all, so a half-filled box is replaced, not appended to
        _type_literally(value)
        auto.SendKeys("{Esc}")  # dismiss any autocomplete dropdown, so the next click lands on the next box, not a suggestion
        _sleep(0.2)  # a moment for the dropdown to close, and a yield so the browser processes the typing
        # Count it as filled only when the value landed: the element's Value
        # pattern, when available. When the pattern is unavailable, trust the
        # verified in-box click + type.
        landed = _live_value_of(getattr(item, "ctrl", None))  # None: no Value pattern, the click + type is trusted
        if landed is not None and not landed.strip():
            not_landed.append(label)
            continue
        filled.append(key.replace("_", " ") if key else label)

    sentences = []
    if filled:
        sentences.append(f"Filled in {len(filled)} field{'s' if len(filled) != 1 else ''}: {', '.join(filled)}")
    if not_landed:
        shown = ", ".join(repr(u) for u in not_landed[:3])
        extra = f" and {len(not_landed) - 3} more" if len(not_landed) > 3 else ""
        sentences.append(f"Didn't stick {len(not_landed)}: {shown}{extra}")
    if passwords:
        sentences.append(f"Skipped {passwords} password field{'s' if passwords != 1 else ''}")
    if private:
        shown = ", ".join(repr(p) for p in private[:3])
        extra = f" and {len(private) - 3} more" if len(private) > 3 else ""
        sentences.append(f"Left {shown}{extra} to you")
    if chrome:
        sentences.append(f"Skipped {chrome} box{'es' if chrome != 1 else ''} that {'is' if chrome == 1 else 'are'} not a form field")
    if unreached:
        shown = ", ".join(repr(u) for u in unreached[:3])
        extra = f" and {len(unreached) - 3} more" if len(unreached) > 3 else ""
        sentences.append(f"Couldn't reach {len(unreached)}: {shown}{extra}")
    if unknowns:
        shown = ", ".join(repr(u) for u in unknowns[:3])
        extra = f" and {len(unknowns) - 3} more" if len(unknowns) > 3 else ""
        sentences.append(f"Didn't know {len(unknowns)}: {shown}{extra} (I saved them as questions for the agent chat)")
    if taken_over:
        sentences.append("You moved the mouse, so I stopped there")
    if not sentences:
        return "I couldn't find any boxes I could fill in."
    sentences.append("I didn't submit it")
    return ". ".join(sentences) + "."


def _do_check_form(snap, overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """Reads the form's current values and checks them against the profile.

    One bulk read, then one pass top to bottom, like the fill: the fields
    come from a single cached UIA read of the browser window
    (screen_read.read_form_fields), so below-fold fields arrive too, each
    carrying its live element. Each field is scrolled into view through its
    own element (ScrollIntoView only) and read live via its Value pattern —
    the true text in the box, with no OCR in between. The snapshot's OCR
    value is only the fallback when there is no browser window to read (then
    no scrolling is possible): OCR joins its words with spaces, so it can
    invent a space in an email address, and a box the OCR cannot see reads
    as empty. Reads only: never moves the real mouse, never clicks, never
    types, never submits. The plane follows the check (overlay only).
    """
    profile = _profile()
    fields: list = []
    try:
        browser = _find_browser()
    except Exception:
        browser = None
    if browser is not None:
        try:
            items = screen_read.read_form_fields(browser)
        except Exception:
            items = []
        if items:
            fields = [i for i in items if i.kind in ("Edit", "ComboBox")]
    if not fields:
        items = (snap.items if snap is not None else []) or []
        fields = [i for i in items if i.kind in ("Edit", "ComboBox")]
    if not fields:
        return "I couldn't find a form to check on your screen."
    fields.sort(key=lambda i: (i.rect[1], i.rect[0]))
    right: list = []
    wrong: list = []      # (label, current, expected)
    empty: list = []      # (label, expected)
    unreadable: list = []  # label: the value could not be read at all
    for item in fields:
        label = (item.name or "").strip()
        if not label:
            continue
        w = item.rect[2] - item.rect[0]
        h = item.rect[3] - item.rect[1]
        if w > 1200 or h > 120 or "address and search" in label.lower():
            continue  # not a form field
        if profile_questions.is_password_label(label):
            continue  # never read a password
        key = _match_field(label)
        expected = (profile.get(key) or "").strip() if key else ""
        if not expected:
            continue  # nothing to check it against
        ctrl = getattr(item, "ctrl", None)
        if ctrl is not None:
            rect = _scroll_item_into_view(ctrl)
            if rect is not None and overlay is not None:
                try:
                    cx = (rect[0] + rect[2]) // 2
                    cy = (rect[1] + rect[3]) // 2
                    overlay.move_to(plane_xy, (cx, cy))
                    plane_xy = (cx, cy)
                    _sleep(0.2)  # let the plane arrive; the value is read live below
                except Exception:
                    pass
            live = _live_value_of(ctrl)
            if live is None:
                unreadable.append(label)  # no Value pattern: cannot read this box
                continue
            current = live.strip()
        else:
            value_attr = getattr(item, "value", None)
            if value_attr is None:
                unreadable.append(label)  # no value was captured for this box
                continue
            current = (value_attr or "").strip()
        if not current:
            empty.append((label, expected))
            continue
        if current.lower() == expected.lower():
            right.append(label)
        else:
            wrong.append((label, current, expected))
    if not right and not wrong and not empty and not unreadable:
        return "I couldn't find any boxes I could check."
    if not wrong and not empty and not unreadable:
        total = len(right)
        return f"Checked the form: all {total} {'box' if total == 1 else 'boxes'} are right."
    counts = []
    if right:
        counts.append(f"{len(right)} right")
    if wrong:
        counts.append(f"{len(wrong)} wrong")
    if empty:
        counts.append(f"{len(empty)} empty")
    if unreadable:
        counts.append(f"{len(unreadable)} I couldn't read")
    out = f"Checked the form: {', '.join(counts)}."
    details = []
    for label, current, expected in wrong:
        details.append(f"{label} says '{current}' but should say '{expected}'")
    for label, expected in empty:
        details.append(f"{label} is empty but should say '{expected}'")
    for label in unreadable:
        details.append(f"for {label} I couldn't read the value")
    if details:
        out += " " + "; ".join(details) + "."
    return out


def _do_one(action: Dict[str, str], snap, llm, overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """One step. Raises _Stop to stop on purpose; a message starting "I couldn't" is a step that failed."""
    kind = action.get("kind")
    if kind not in ("open", "note", "place", "show_app", "close", "write"):              # those may ask a question in the bar first; they hand back after
        _hand_back(bar)
    if kind == "goto":
        return _do_goto(action["target"], overlay, bar, plane_xy)
    if kind == "click":
        return _do_click(action["what"], snap, llm, overlay, plane_xy)
    if kind == "type":
        return _do_type(action, snap, llm, overlay, plane_xy)
    if kind == "details":
        return _do_details(action, snap, llm, overlay, bar, plane_xy)
    if kind == "write":
        return _do_write(action, overlay, bar, plane_xy)
    if kind == "close":
        return _do_close(action["target"], bar)
    if kind == "type_in":
        return _do_type_in(action["text"], action["field"], snap, llm, overlay, plane_xy)
    if kind == "search":
        return _do_search(action["text"], snap, llm, overlay, plane_xy)
    if kind == "open":
        return _do_open(action["target"], llm, overlay, bar, plane_xy)
    if kind == "find":                                       # a "where is" inside a chain: circle it, don't touch
        return _point_at(action["what"], snap, llm, overlay, plane_xy)
    if kind == "place":
        return _do_place(action, snap, overlay, bar, plane_xy)
    if kind == "command":
        return commands.run(action["command"], _front_window(), CONSOLE_PROCESSES)
    if kind in ("reminder", "todo"):
        return remind.do(action)
    if kind == "lookup":
        return _do_goto(action["text"], overlay, bar, plane_xy, look_up=True)
    if kind == "make_folder":
        return folders.make(action, _front_window())[0]
    if kind == "files":
        return files.go(action) or "I couldn't open File Explorer to look for that. Try again."
    if kind == "show_app":
        return _do_show_app(action, snap, llm, overlay, bar, plane_xy)
    if kind == "note":
        return _do_note(action.get("text", ""), action.get("app"), overlay, bar, plane_xy)
    if kind == "fill_form":
        return _do_fill_form(snap, overlay, bar, plane_xy)
    if kind == "check_form":
        return _do_check_form(snap, overlay, bar, plane_xy)
    if kind == "press":
        token = KEYS.get(action["key"])
        if token is None:
            return "I couldn't press that key. I know enter, escape, tab, space, backspace, delete, and the arrows."
        _may_press(action["key"])
        auto.SendKeys(token)
        return f"Pressed {action['key']}"
    if kind == "unknown":
        return f"I couldn't tell what \"{action.get('text', '')}\" means, so I stopped there. Ask for it on its own."
    return "I couldn't do that yet."


def do(action: Dict[str, str], snap, llm, overlay, bar, plane_xy: Tuple[int, int]) -> str:
    """Runs one action. Returns short plain words for the bar. Never raises; failures start with "I couldn't"."""
    global _handed_back
    _handed_back = False
    try:
        return _do_one(_prepare([action], llm, bar)[0], snap, llm, overlay, bar, plane_xy)
    except _Stop as e:
        return str(e)
    except Exception as e:
        logger.warning("Do %r failed: %s", action, e)
        return "I couldn't do that. Try again."


def _failed(message: str) -> bool:
    return message.startswith("I couldn't")


class _LookAgain(_Stop):
    """Stopped before touching anything (the address bar was clicked and let go): another look may find it."""


LOOK_AGAIN_S = 2.0


def _step_with_one_more_look(i: int, steps, snap, llm, overlay, bar, plane_xy, read_screen) -> str:
    """Runs step i. Right after "go to" / "open" the page or app may still be loading: when the step couldn't find
    its target (nothing typed or clicked into yet), it waits, reads the screen again and tries once more."""
    step = steps[i]
    after_opening = i > 0 and steps[i - 1].get("kind") in ("goto", "open", "place", "show_app", "files") and read_screen is not None
    try:
        message = _do_one(step, snap, llm, overlay, bar, plane_xy)
        if not (after_opening and _failed(message) and "find" in message):
            return message
    except _LookAgain:
        if not after_opening:
            raise
    _check_still_mine()
    if bar is not None:
        bar.status("It's still loading", "busy")
    _sleep(LOOK_AGAIN_S)
    _check_still_mine()
    return _do_one(step, read_screen(), llm, overlay, bar, _mouse_at or plane_xy)


def run(steps: List[Dict[str, str]], snap, llm, overlay, bar, plane_xy: Tuple[int, int],
        read_screen=None) -> Tuple[str, bool]:
    """Runs one step or a short chain, reading the screen again between steps (`read_screen()` -> a fresh Snapshot).
    Stops at the first step that fails or stops, and says what was done. Returns (what to tell them, all done)."""
    global _mouse_at
    _mouse_at = None
    if len(steps) > MAX_STEPS:
        return (f"That's {len(steps)} steps. I do up to {MAX_STEPS} at a time so you can keep an eye on it: ask for "
                "the first part, then the rest.", False)
    global _handed_back
    _handed_back = False
    done: List[str] = []
    asked = steps                                            # for the log: never with their details filled in
    try:
        steps = _prepare(steps, llm, bar)
    except _Stop as e:
        return str(e), False
    for i, step in enumerate(steps):
        try:
            if i:
                _check_still_mine()
                if bar is not None:
                    bar.status(f"Step {i + 1} of {len(steps)}", "busy")
                _sleep(SETTLE_S.get(steps[i - 1].get("kind", ""), SETTLE_DEFAULT_S))
                _check_still_mine()
                if read_screen is not None:
                    try:
                        snap = read_screen()
                    except Exception as e:
                        logger.warning("Reading the screen between steps failed: %s", e)
                        raise _Stop("I couldn't read your screen for the next step, so I stopped there.")
            if _mouse_at is not None:
                plane_xy = _mouse_at                    # the plane carries on from where it last went
            message = _step_with_one_more_look(i, steps, snap, llm, overlay, bar, plane_xy, read_screen)
            ok = not _failed(message)
        except _Stop as e:
            message, ok = str(e), False
        except Exception as e:
            logger.warning("Do %r failed: %s", asked[i], e)
            message, ok = "I couldn't do that. Try again.", False
        if not ok:
            if not done:
                return message, False
            first = message if re.match(r"I\b|\W", message) else message[0].lower() + message[1:]
            return f"{'. '.join(done)}. Then {first}", False
        done.append(message.rstrip("."))
        if message.endswith(PICK_ONE) and i + 1 < len(steps):        # not on a page of search results
            return f"{'. '.join(done)}, then ask me for the rest.", False
    if len(steps) == 1:
        return message, True
    return ". ".join(done) + ".", True
