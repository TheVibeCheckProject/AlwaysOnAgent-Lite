"""The computer's own places: "show me the desktop", "open my downloads", "take me to the printer settings".

Asking how is a lesson ("how do I see my desktop?": core/teach.py). Asking where circles the thing on the screen
("where's the print button?": core/point_me.py). Telling Lite to show a place just goes there, and that's this file.
Before it (2026-12-29), "show me the desktop" looked for the word "desktop" on the screen, and "go to my desktop"
searched the web for it.

"Show me" can also be about something on the screen ("show me the pictures" on a web page), so a place whose name could
be one is only taken when it's plain: "my pictures", "the pictures folder", "open pictures".
Nothing here changes a setting, closes a window or deletes anything. Windows-only.
"""
from __future__ import annotations

import ctypes
import difflib
import logging
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("Places")


@dataclass(frozen=True)
class Place:
    key: str
    said: str                          # what the bar says once there
    how: str                           # "shell:…" folder, "ms-settings:…" page, "keys:…", "run:…", or "desktop"/"back"
    names: Tuple[str, ...]             # what people call it, without "the" or "my"
    plain: Tuple[str, ...] = ()        # names that could also be something on the screen (see above)


def _folder(key: str, how: str, *more: str) -> Place:
    one = key[:-1] if key.endswith("s") else key
    return Place(key, f"Here's your {key.capitalize()} folder", how,
                 (f"{key} folder", f"{one} folder", f"{key} directory") + more, (key,))


def _page(key: str, title: str, page: str, names: Tuple[str, ...] = (), plain: Tuple[str, ...] = ()) -> Place:
    """A page of Windows' Settings. Each name also works with "settings" or "options" after it."""
    both = names + plain
    return Place(key, f"Here are the {title} settings", f"ms-settings:{page}",
                 names + tuple(f"{n} {w}" for n in both for w in ("settings", "setting", "options")), plain)


PLACES: Tuple[Place, ...] = (
    Place("desktop", "Here's your desktop", "desktop",
          ("desktop", "desktop screen", "home screen", "desktop icons", "desktop background")),
    Place("windows back", "Your windows are back", "back", ()),
    Place("desktop folder", "Here's your Desktop folder", "shell:Desktop", ("desktop folder", "desktop files")),
    _folder("downloads", "shell:Downloads", "downloads", "downloaded files", "files i downloaded", "things i downloaded",
            "stuff i downloaded"),
    _folder("documents", "shell:Personal"),
    _folder("pictures", "shell:My Pictures", "photos folder", "photo folder", "my photos"),
    _folder("music", "shell:My Music"),
    _folder("videos", "shell:My Video"),
    Place("files", "Here are your files", "shell:MyComputerFolder",
          ("file explorer", "this pc", "file manager", "computer files"), ("files", "folders", "computer", "drives")),
    Place("recycle bin", "Here's the Recycle Bin", "shell:RecycleBinFolder",
          ("recycle bin", "recycling bin", "trash bin", "trash can", "rubbish bin", "deleted files"),
          ("trash", "bin", "recycling")),
    Place("open windows", "Here's everything you have open", "keys:{Win}{Tab}",
          ("open windows", "open apps", "open programs", "all open windows", "all windows", "task view", "running apps",
           "running programs", "everything i have open", "everything open", "everything that is open")),
    Place("start menu", "Here's the Start menu", "keys:{Win}", ("start menu", "windows menu")),
    Place("quick settings", "Here are the quick settings", "keys:{Win}a", ("quick settings", "action center")),
    Place("notifications", "Here are your notifications", "keys:{Win}n", ("notification center", "notification centre"),
          ("notifications",)),
    Place("task manager", "Here's Task Manager", "run:taskmgr.exe", ("task manager",)),
    Place("control panel", "Here's the Control Panel", "run:control.exe", ("control panel",)),
    Place("settings", "Here are the settings", "ms-settings:",
          ("windows settings", "computer settings", "pc settings", "laptop settings", "system settings"), ("settings",)),
    _page("wifi", "Wi-Fi", "network-wifi", ("wifi networks", "wi fi networks"), ("wifi", "wi fi")),
    _page("internet", "internet", "network", (), ("network", "internet", "network and internet")),
    _page("vpn", "VPN", "network-vpn", (), ("vpn",)),
    _page("bluetooth", "Bluetooth", "bluetooth", ("bluetooth devices",), ("bluetooth",)),
    _page("printers", "printer", "printers", ("printers and scanners",), ("printer", "printers", "scanner", "scanners")),
    _page("sound", "sound", "sound", (), ("sound", "sounds", "volume", "audio", "microphone", "speaker", "speakers")),
    _page("display", "display", "display", ("screen resolution", "screen brightness"),
          ("display", "screen", "brightness", "monitor", "resolution")),
    _page("night light", "night light", "nightlight", ("night light",)),
    _page("wallpaper", "wallpaper", "personalization-background", (), ("wallpaper", "background")),
    _page("personalization", "personalization", "personalization", ("personalisation", "customization"), ("personalization",)),
    _page("themes", "theme", "themes", (), ("theme", "themes")),
    _page("colours", "colour", "colors", (), ("color", "colors", "colour", "colours", "dark mode")),
    _page("lock screen", "lock screen", "lockscreen", ("lock screen",)),
    _page("taskbar", "taskbar", "taskbar", (), ("taskbar", "task bar")),
    _page("mouse", "mouse", "mousetouchpad", (), ("mouse",)),
    _page("touchpad", "touchpad", "devices-touchpad", (), ("touchpad", "trackpad")),
    _page("keyboard", "keyboard", "typing", (), ("keyboard", "typing")),
    _page("updates", "Windows Update", "windowsupdate", ("windows update", "windows updates"), ("update", "updates")),
    _page("storage", "storage", "storagesense", ("storage space", "disk space"), ("storage",)),
    _page("battery", "power and battery", "powersleep", ("battery saver",),
          ("battery", "power", "power and battery", "power and sleep", "sleep")),
    _page("apps", "installed apps", "appsfeatures", ("installed apps", "installed programs", "app list"), ("app", "apps")),
    _page("default apps", "default apps", "defaultapps", ("default apps", "default programs")),
    _page("startup apps", "startup apps", "startupapps", ("startup apps", "start up apps", "startup programs")),
    _page("accounts", "account", "yourinfo", (), ("account", "accounts")),
    _page("time", "date and time", "dateandtime", ("date and time", "time and date", "time zone", "clock settings")),
    _page("language", "language", "regionlanguage", ("language and region",), ("language",)),
    _page("accessibility", "accessibility", "easeofaccess", ("ease of access",), ("accessibility",)),
    _page("text size", "text size", "easeofaccess-display", ("text size", "font size")),
    _page("privacy", "privacy", "privacy", ("privacy and security",), ("privacy",)),
    _page("about", "PC", "about", ("about my computer", "about this computer", "about my pc", "computer details")),
)
BY_KEY: Dict[str, Place] = {p.key: p for p in PLACES}
_NAMES: Dict[str, Tuple[Place, bool]] = {}
for _p in PLACES:
    for _n in _p.plain:
        _NAMES.setdefault(_n, (_p, True))
    for _n in _p.names:
        _NAMES[_n] = (_p, False)

# "please", "can you", "I want to", and how a request starts when someone's in a hurry
_POLITE = re.compile(r"^(?:(?:hey|hi|ok|okay|so|just|now|please|lite)\s+)*"
                     r"(?:(?:can|could|will|would)\s+you\s+(?:please\s+|just\s+)*)?"
                     r"(?:(?:i\s+(?:just\s+)?(?:want|need|would\s+like|wanna)(?:\s+to)?|i'd\s+like\s+to|"
                     r"let(?:\s+me|'s)|can\s+i|could\s+i|may\s+i)\s+(?:please\s+|just\s+)*)?(?:please\s+|just\s+)*")
# Telling, never asking how or where. "shown" verbs can also mean "point at it"; the others can't
_SHOW = r"(?:show(?:\s+me|\s+us)?|see|view|look\s+at|have\s+a\s+look\s+at|display)"
_GO = (r"(?:open(?:\s+up)?|go(?:\s+back)?\s+to|get(?:\s+me)?(?:\s+back)?\s+to|take\s+me(?:\s+back)?\s+to|"
       r"bring\s+me(?:\s+back)?\s+to|bring\s+up|pull\s+up|jump\s+to|switch\s+to|launch)")
_ASK = re.compile(rf"^(?:(?P<show>{_SHOW})|(?P<go>{_GO}))\s+(?P<name>\S.*)$")
_OF_IT = re.compile(r"^(?:what\s+is\s+on|what's\s+on|everything\s+on|all\s+the\s+(?:stuff|icons|things)\s+on|"
                    r"the\s+(?:stuff|icons|things)\s+on|what\s+is\s+in|what's\s+in|everything\s+in)\s+")
_TAIL = re.compile(r"\s+(?:please|for\s+me|now|again|real\s+quick|quickly|"
                   r"(?:on|of|for|in)\s+(?:my|the|this)\s+(?:computer|pc|laptop|machine)|in\s+(?:my\s+|the\s+)?(?:windows\s+)?settings)$")
_ARTICLE = re.compile(r"^(my|our|the|this|a|all\s+my|all\s+the|windows)\s+")

_THINGS = r"(?:windows|apps|programs|tabs\s+and\s+windows|stuff)"
_ALL = rf"(?:everything|it\s+all|all(?:\s+of)?(?:\s+(?:my|the|these|this))?(?:\s+open)?\s+{_THINGS}|" \
       rf"(?:every|each)\s+(?:open\s+)?(?:window|app|program)|(?:my|the|these)\s+(?:open\s+)?(?:windows|apps|programs))"
_HIDE = re.compile(rf"^(?:minimi[sz]e|hide|put\s+away|clear\s+away)\s+{_ALL}$|"
                   rf"^(?:get|move|put)\s+{_ALL}\s+(?:out\s+of\s+(?:the|my)\s+way|away|off\s+(?:the|my)\s+screen)$|"
                   r"^clear\s+(?:my|the)\s+screen$")
_BACK = re.compile(rf"^(?:bring|put|get|open|show)(?:\s+me)?\s+(?:back\s+{_ALL}|{_ALL}\s+(?:back|again))"
                   r"(?:\s+(?:up|where\s+(?:they|it)\s+(?:were|was)))?$|^(?:un\s?hide|un\s?minimi[sz]e|restore)\s+"
                   rf"{_ALL}$|^go\s+back\s+to\s+(?:what\s+i\s+was\s+doing|my\s+(?:windows|apps))$")

# Typed in a hurry, or on a key that sticks ("how do ii see teh desktop"). Only words nobody means as written
_SLIPS = {"teh": "the", "hte": "the", "tge": "the", "shwo": "show", "hsow": "show", "sohw": "show", "shw": "show",
          "hwo": "how", "hiw": "how", "howw": "how", "opne": "open", "oepn": "open", "opem": "open", "em": "me",
          "mw": "me", "mt": "my", "ym": "my", "whre": "where", "wher": "where", "wheres": "where's", "taek": "take",
          "od": "do", "howdo": "how do", "showme": "show me", "goto": "go to", "whats": "what's"}


def tidy(text: str) -> str:
    """The request with slips of the finger put right, in its first words only: what comes later may be something they
    want typed or searched for, exactly as they wrote it."""
    words = (text or "").strip().split()
    if words and re.fullmatch(r"(?i)type|write|note|jot|search|put|enter|press", words[0]):
        return " ".join(words)
    for i, w in enumerate(words[:5]):
        low = w.lower()
        if re.fullmatch(r"i{2,}", low):
            words[i] = "i"
        elif low in _SLIPS:
            words[i] = _SLIPS[low]
    return " ".join(words)


def _clean(text: str, whole: bool = False) -> str:
    """Small letters, no punctuation, and (unless whole) without the "please" and "on my computer" at the end."""
    t = tidy(text).lower().replace("\u2019", "'")
    t = re.sub(r"[^\w'\s]+", " ", t.replace("wi-fi", "wifi").replace("&", " and "))
    t = re.sub(r"i{2,}", "i", re.sub(r"\s+", " ", t)).strip()       # "settiings": a key that sticks
    while not whole and (shorter := _TAIL.sub("", t)) != t:
        t = shorter
    return t


def named(name: str) -> Optional[Tuple[Place, bool]]:
    """The place someone means, and whether the name could also be something on the screen. Forgives a slip in a long
    name ("dekstop"), but never takes a word that's only missing its "s": "the picture" isn't the Pictures folder."""
    if name in _NAMES:
        return _NAMES[name]
    if len(name) < 6:
        return None
    for near in difflib.get_close_matches(name, _NAMES, n=1, cutoff=0.84):
        # As many words as they said: "delete old file" is no slip for "deleted files" (2026-12-30)
        if name + "s" != near and near + "s" != name and name[0] == near[0] and len(name.split()) == len(near.split()):
            return _NAMES[near]
    return None


def split(text: str) -> Tuple[str, str, bool]:
    """("show" | "go" | "", what they named, whether they said "my"), from a request in the bar."""
    t = _POLITE.sub("", _clean(text), count=1)
    m = _ASK.match(t)
    verb, name = ("", t) if m is None else ("show" if m.group("show") else "go", m.group("name"))
    name = _OF_IT.sub("", name, count=1)
    mine = False
    while (a := _ARTICLE.match(name)) and name not in _NAMES:
        mine = mine or a.group(1) in ("my", "our", "all my")
        name = name[a.end():]
    return verb, name, mine


def parse(text: str, bare: bool = True) -> Optional[Dict[str, str]]:
    """ "show me the desktop" -> {"kind": "place", "place": "desktop"}, or None when it isn't about one of these.
    "ask" is in it when they may mean something on the screen instead. bare: whether just the name will do
    ("desktop"), as it does when it's all they typed."""
    t = _POLITE.sub("", _clean(text), count=1)
    if not t:
        return None
    if _HIDE.match(t):
        return {"kind": "place", "place": "desktop"}
    if _BACK.match(t) or _BACK.match(_POLITE.sub("", _clean(text, whole=True), count=1)):
        return {"kind": "place", "place": "windows back"}
    verb, name, mine = split(text)
    if verb == "show" and re.match(r"where\b|how\b|when\b|why\b|who\b", name):
        return None                                          # "show me where …", "show me how …"
    found = named(name)
    if found is None or not (verb or bare):
        return None
    place, shy = found
    if not shy or mine or verb == "go":
        return {"kind": "place", "place": place.key}
    # "show me the settings": Windows', or the ones in what they're looking at? run() asks if it's on the screen
    if verb == "show" and place.key == "settings":
        return {"kind": "place", "place": place.key, "ask": "settings"}
    return None


# ---------------- going there ----------------

_DESKTOP_WINDOWS = {"Progman", "WorkerW"}


def _shell():
    import comtypes
    import comtypes.client
    comtypes.CoInitialize()                                  # this may be any thread
    return comtypes.client.CreateObject("Shell.Application", dynamic=True)


def on_desktop() -> bool:
    """Whether the desktop is what they're looking at: it's in front, and no window is open over it."""
    u32 = ctypes.windll.user32
    name = ctypes.create_unicode_buffer(64)
    u32.GetClassNameW(u32.GetForegroundWindow(), name, 64)
    return name.value in _DESKTOP_WINDOWS


def _press(keys: str) -> None:
    import uiautomation as auto
    auto.SendKeys(keys)


def go(place: Place) -> Optional[str]:
    """Goes there. What to tell them, or None when Windows wouldn't."""
    try:
        if place.how == "desktop":
            if on_desktop():
                return "You're looking at your desktop"
            _shell().ToggleDesktop()                         # what Windows + D does: every window comes back as it was
            return place.said
        if place.how == "back":
            _shell().ToggleDesktop() if on_desktop() else _shell().UndoMinimizeALL()
            return place.said
        way, _, to = place.how.partition(":")
        if way == "keys":
            _press(to)
        elif way == "run":
            os.startfile(to)
        elif way == "shell":
            subprocess.Popen(["explorer.exe", place.how])
        else:
            os.startfile(place.how)
        return place.said
    except Exception as e:
        logger.warning("Couldn't go to %s: %s", place.key, e)
        return None


def for_ai() -> List[str]:
    """The names the AI may choose from (core/understand.py)."""
    return list(BY_KEY)
