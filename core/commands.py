"""Small things to do in the window someone's in, when they say so: "copy", "turn it up", "scroll down", "new tab".

Each is what a keyboard shortcut or one click would do, for people who don't know the shortcut. Asked how ("how do I copy
this?"), Lite teaches it instead (core/teach.py). Before it (2026-12-30), "copy" and "turn it down" started a lesson, and
"mute" looked for that word on the screen.

What Lite says afterwards is what happened: a copy that copied nothing says so. Nothing here sends, buys, or can't be
undone; printing stops at the print window, where the Print button is theirs. Windows-only.
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("Commands")
_sleep = time.sleep                                          # tests patch this

TABS = {"msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
VOLUME_STEP = 0.10


@dataclass(frozen=True)
class Command:
    key: str
    about: str                         # for the AI, when the words alone don't say (core/understand.py)
    said: str                          # what the bar says once it's done
    keys: str = ""                     # what's pressed; without it, it has a function of its own below
    names: Tuple[str, ...] = ()        # the plain ways to say it, after "please", "can you" and "for me" are gone
    browser: bool = False              # only means something in a web browser


_IT = ("", " this", " that", " it")


def _it(*verbs: str) -> Tuple[str, ...]:
    return tuple(v + i for v in verbs for i in _IT)


COMMANDS: Tuple[Command, ...] = (
    Command("copy", "copy what they've highlighted", "Copied. Click where you want it, then say paste", "{Ctrl}c",
            _it("copy") + ("copy the text", "copy this text", "copy the selected text")),
    Command("cut", "cut what they've highlighted, to move it", "Cut. Click where you want it, then say paste", "{Ctrl}x", _it("cut")),
    Command("paste", "paste what they copied, where the cursor is", "Pasted", "{Ctrl}v", _it("paste") + ("paste here", "paste it here")),
    Command("select all", "highlight everything on the page or in the document", "Everything's highlighted", "{Ctrl}a",
            ("select all", "select everything", "highlight everything", "highlight all")),
    Command("undo", "undo the last thing they did, put it back how it was", "Undone. Say undo again to go back further", "{Ctrl}z",
            _it("undo") + ("undo the last thing", "undo what i just did")),
    Command("redo", "put back what was just undone", "Put back", "{Ctrl}y", _it("redo")),
    Command("save", "save the document or file they're working on", "I pressed Save. If a window asks, choose where to keep it",
            "{Ctrl}s", _it("save") + ("save the file", "save my work", "save the document", "save this file", "save this document")),
    Command("print", "print what's on the screen", "Here's the print window. Check it, then click Print", "{Ctrl}p",
            _it("print") + ("print the page", "print this page", "print this out", "print it out", "print this document")),
    Command("find on page", "open the box for finding a word on this page", "Type the word you're looking for", "{Ctrl}f",
            ("find on page", "search this page", "find a word on this page")),
    Command("scroll down", "move down the page, to see what's lower", "Scrolled down", "{PageDown}",
            ("scroll down", "go down", "page down", "scroll", "scroll down a bit", "move down")),
    Command("scroll up", "move up the page, to see what's higher", "Scrolled up", "{PageUp}",
            ("scroll up", "go up", "page up", "scroll up a bit", "move up")),
    Command("top", "go to the very top of the page", "That's the top", "{Ctrl}{Home}",
            ("go to the top", "scroll to the top", "back to the top", "top of the page")),
    Command("bottom", "go to the very bottom of the page", "That's the bottom", "{Ctrl}{End}",
            ("go to the bottom", "scroll to the bottom", "bottom of the page")),
    Command("zoom in", "make this web page or document bigger", "Bigger. Say it again for bigger still", "{Ctrl}{+}",
            ("zoom in", "zoom in a bit", "make this page bigger", "make the page bigger")),
    Command("zoom out", "make this web page or document smaller", "Smaller. Say it again for smaller still", "{Ctrl}-",
            ("zoom out", "zoom out a bit", "make this page smaller", "make the page smaller")),
    Command("zoom normal", "put the page back to its normal size", "Back to normal size", "{Ctrl}0",
            ("normal size", "reset the zoom", "zoom back to normal")),
    Command("refresh", "load the web page again: refresh, reload, get the newest version", "Loading it again", "{F5}",
            _it("refresh", "reload") + ("refresh the page", "reload the page", "refresh this page", "reload this page"), True),
    Command("new tab", "open a new, empty tab in the web browser", "Here's a new tab", "{Ctrl}t",
            ("new tab", "open a new tab", "open new tab", "another tab", "open another tab"), True),
    Command("close tab", "close only the browser tab they're looking at", "Closed that tab. Say \"reopen tab\" to get it back",
            "{Ctrl}w", ("close tab", "close this tab", "close the tab", "close that tab"), True),
    Command("reopen tab", "bring back the browser tab they closed last", "There it is", "{Ctrl}{Shift}t",
            ("reopen tab", "reopen the tab", "reopen last tab", "reopen closed tab", "reopen the last tab"), True),
    Command("next tab", "go to the next browser tab", "Next tab", "{Ctrl}{Tab}", ("next tab", "switch tabs", "switch tab"), True),
    Command("back", "go back to the page before, in the web browser", "Went back", "{Alt}{Left}",
            ("go back", "back", "go back a page", "previous page"), True),
    Command("forward", "go forward a page, in the web browser", "Went forward", "{Alt}{Right}", ("go forward", "forward"), True),
    Command("minimize", "put away only the window in front: minimize or hide it, make it go down to the taskbar",
            "Put away. It's still open, on the taskbar",
            names=_it("minimize", "minimise") + ("minimize this window", "minimise this window", "minimize the window", "hide this window",
                                                 "minimize window")),
    Command("maximize", "make the window in front fill the whole screen", "It fills the screen now",
            names=_it("maximize", "maximise") + ("maximize this window", "maximise this window", "maximize the window", "full screen",
                                                 "fullscreen", "make this full screen", "make it full screen", "maximize window")),
    Command("volume up", "turn the sound up, make it louder", "Louder",
            names=("volume up", "louder", "turn it up", "turn up the volume", "turn the volume up", "turn up the sound",
                   "turn the sound up", "make it louder", "sound up", "raise the volume", "increase the volume")),
    Command("volume down", "turn the sound down, make it quieter or softer", "Quieter",
            names=("volume down", "quieter", "turn it down", "turn down the volume", "turn the volume down", "turn down the sound",
                   "turn the sound down", "make it quieter", "sound down", "lower the volume", "decrease the volume")),
    Command("mute", "turn the sound off altogether: mute it, silence it", "The sound's off",
            names=_it("mute") + ("mute the sound", "mute the volume", "turn off the sound", "turn the sound off", "sound off",
                                 "mute my computer", "mute the computer")),
    Command("unmute", "turn the sound back on after it was muted", "The sound's on",
            names=_it("unmute") + ("unmute the sound", "turn the sound on", "turn on the sound", "turn the sound back on", "sound on")),
    Command("play pause", "play or pause the music or video", "Done", "{MEDIA_PLAY_PAUSE}",
            ("pause", "play", "pause the music", "play the music", "pause the video", "pause it", "resume the music", "pause this")),
    Command("next song", "skip to the next song", "Next one", "{MEDIA_NEXT_TRACK}", ("next song", "skip this song", "skip song")),
    Command("screenshot", "take a picture of the whole screen and keep it (a screenshot)", "Took a picture of your screen",
            names=("screenshot", "take a screenshot", "take screenshot", "screen shot", "take a picture of the screen",
                   "take a picture of my screen", "print screen", "capture the screen", "take a screen shot")),
)
BY_KEY: Dict[str, Command] = {c.key: c for c in COMMANDS}
_NAMES: Dict[str, str] = {}
for _c in COMMANDS:
    for _n in _c.names:
        assert _n not in _NAMES, _n
        _NAMES[_n] = _c.key


def parse(plain: str) -> Optional[Dict[str, str]]:
    """The command these words are, all of them ("turn it up"), or None. plain: small letters, without "please"."""
    key = _NAMES.get(re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", plain)).strip())
    return {"kind": "command", "command": key} if key else None


# ---------------- doing them ----------------

def _user32():
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32")
    u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    return u


def _press(keys: str) -> None:
    import uiautomation as auto
    auto.SendKeys(keys)


def clipboard_count() -> int:
    """Goes up each time anything is copied. Says nothing about what."""
    return ctypes.windll.user32.GetClipboardSequenceNumber()


def _speakers():
    """Windows' own volume control for the speakers in use."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from ctypes import POINTER, c_float, c_int, c_void_p
    from ctypes.wintypes import BOOL, DWORD

    class Volume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [COMMETHOD([], HRESULT, n) for n in ("RegisterNotify", "UnregisterNotify", "GetChannelCount", "SetLevel")] + [
            COMMETHOD([], HRESULT, "SetScalar", (["in"], c_float), (["in"], c_void_p)), COMMETHOD([], HRESULT, "GetLevel"),
            COMMETHOD([], HRESULT, "GetScalar", (["out"], POINTER(c_float)))] + [
            COMMETHOD([], HRESULT, n) for n in ("SetChannelLevel", "SetChannelScalar", "GetChannelLevel", "GetChannelScalar")] + [
            COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL), (["in"], c_void_p)), COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL)))]

    class Device(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], DWORD), (["in"], c_void_p),
                               (["out"], POINTER(POINTER(IUnknown))))]

    class Devices(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints"),
                     COMMETHOD([], HRESULT, "GetDefault", (["in"], c_int), (["in"], c_int), (["out"], POINTER(POINTER(Device))))]
    comtypes.CoInitialize()                                  # this may be any thread
    devices = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), interface=Devices)
    return devices.GetDefault(0, 1).Activate(ctypes.byref(Volume._iid_), 23, None).QueryInterface(Volume)


def _volume(key: str) -> str:
    v = _speakers()
    if key in ("mute", "unmute"):
        v.SetMute(key == "mute", None)
        return BY_KEY[key].said
    now = v.GetScalar()
    level = min(1.0, max(0.0, round(now + (VOLUME_STEP if key == "volume up" else -VOLUME_STEP), 2)))
    v.SetScalar(level, None)
    if key == "volume up" and v.GetMute():
        v.SetMute(False, None)                               # louder means they want to hear it
    if level == round(now, 2):
        return "That's as loud as it goes" if key == "volume up" else "That's as quiet as it goes"
    return f"{BY_KEY[key].said}. The volume's at {round(level * 100)}%"


def _shots() -> List[str]:
    from core import files
    where = os.path.join(files._folder_path("pictures"), "Screenshots")
    return [e.path for e in os.scandir(where)] if os.path.isdir(where) else []


def _screenshot() -> str:
    """Windows' own: Windows + Print Screen keeps the picture in Pictures, in Screenshots."""
    before = set(_shots())
    _press("{Win}{PRINTSCREEN}")
    for _ in range(30):
        _sleep(0.1)
        if set(_shots()) - before:
            return "Took a picture of your screen. It's in Pictures, in the Screenshots folder"
    return "I couldn't see the picture get saved. It may have gone somewhere else: say \"find my screenshots\"."


def run(key: str, front: Dict[str, object], consoles) -> str:
    """Does it, in the window in front. What to say; starts with "I couldn't" when it didn't work."""
    command, process = BY_KEY[key], str(front.get("process") or "")
    if key in ("volume up", "volume down", "mute", "unmute"):
        return _volume(key)
    if key == "screenshot":
        return _screenshot()
    if key in ("minimize", "maximize"):
        if not front.get("hwnd"):
            return "I couldn't see a window in front to do that with."
        _user32().ShowWindow(front["hwnd"], 6 if key == "minimize" else 3)
        return command.said
    if command.browser and process not in TABS:
        return "I couldn't do that here: it's for a web browser. Open your browser first, then ask me again."
    if process in consoles and "{Ctrl}" in command.keys:
        return "I couldn't do that here: in a command window those keys do something else."
    before = clipboard_count() if key in ("copy", "cut") else None
    _press(command.keys)
    if before is not None:
        for _ in range(12):
            _sleep(0.05)
            if clipboard_count() != before:
                return command.said
        return f"I couldn't {key} anything: nothing's highlighted. Drag across the words first, then ask me again."
    return command.said


def for_ai() -> str:
    return "\n".join(f'  "{c.key}": {c.about}' for c in COMMANDS)
