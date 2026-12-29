"""A global hotkey (Ctrl+Alt+Space by default) that works from any app.

Windows' own RegisterHotKey, not a keyboard hook: a hook sees every key pressed, which antivirus flags as a keylogger;
RegisterHotKey only ever hears this one combination.
"""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable, Optional, Tuple

logger = logging.getLogger("Hotkey")

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012

_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}
_KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "backspace": 0x08, "insert": 0x2D, "home": 0x24, "end": 0x23,
         "pageup": 0x21, "pagedown": 0x22, "`": 0xC0, "/": 0xBF, ".": 0xBE, ",": 0xBC, ";": 0xBA}


# Tried in this order when another app has the shortcut
SPARE = ("ctrl+alt+l", "ctrl+alt+enter", "ctrl+shift+space", "ctrl+alt+/")


def parse(combo: str) -> Tuple[int, int]:
    """"ctrl+alt+space" -> (modifiers, virtual key). Raises ValueError for anything it can't use."""
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError(f"a hotkey needs a modifier and a key: {combo!r}")
    mods = 0
    for p in parts[:-1]:
        if p not in _MODS:
            raise ValueError(f"unknown modifier {p!r} in {combo!r}")
        mods |= _MODS[p]
    key = parts[-1]
    if key in _KEYS:
        vk = _KEYS[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"unknown key {key!r} in {combo!r}")
    return mods, vk


def pretty(combo: str) -> str:
    """"ctrl+alt+space" -> "Ctrl + Alt + Space", for the screen."""
    return " + ".join(p.strip().capitalize() for p in combo.split("+"))


class GlobalHotkey:
    def __init__(self, combo: str, on_press: Callable[[], None]):
        self.combo = combo
        self.mods, self.vk = parse(combo)
        self.on_press = on_press
        self.registered = threading.Event()
        self.error: Optional[str] = None
        self._thread_id = 0
        self._thread: Optional[threading.Thread] = None

    def start(self, timeout: float = 2.0) -> bool:
        """Registers the hotkey (in its own thread, which Windows sends it to). False if another app has it."""
        self._thread = threading.Thread(target=self._run, name="hotkey", daemon=True)
        self._thread.start()
        self.registered.wait(timeout)
        return self.error is None and self.registered.is_set()

    def stop(self) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, self.mods | MOD_NOREPEAT, self.vk):
            self.error = f"{pretty(self.combo)} is already used by another app"
            logger.warning("Hotkey not registered: %s", self.error)
            self.registered.set()
            return
        self.registered.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    # Never block this loop: the press is handled in its own thread
                    threading.Thread(target=self._fire, daemon=True).start()
        finally:
            user32.UnregisterHotKey(None, 1)

    def _fire(self) -> None:
        try:
            self.on_press()
        except Exception as e:
            logger.error("Hotkey action failed: %s", e)
