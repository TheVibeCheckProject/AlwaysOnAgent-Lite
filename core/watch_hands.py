"""Notices when someone has done what a lesson asked (core/teach.py): a click on the thing, a click somewhere else, or
some typing followed by a pause.

It asks Windows only for where the mouse is, whether its buttons or Esc are down, and when anything was last pressed.
Which keys were typed is never read. Nothing is hooked, so it can't slow down or block their mouse and keyboard."""
from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

Rect = Tuple[int, int, int, int]

LOOK_EVERY_S = 0.03
NEAR_PX = 12                   # a click just outside the button's box still means the button (and it often works)
PAUSE_S = {"type": 2.2}        # typing is over after this long with nothing pressed
PAUSE_DEFAULT_S = 1.3
DRAG_S = 15                    # the longest a button held down is waited for


@dataclass
class Sample:
    """The mouse and keyboard at one moment."""
    at: Tuple[int, int]
    left: bool = False
    right: bool = False
    esc: bool = False
    last_input: int = 0        # Windows' clock at the last key, click or mouse move


def windows_sampler() -> Callable[[], Sample]:
    from core.screen_read import dpi_aware_thread

    class LastInput(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("time", wintypes.DWORD)]

    dpi_aware_thread()                                         # real pixels, like the boxes on the list
    u32 = ctypes.WinDLL("user32")
    u32.GetAsyncKeyState.restype = ctypes.c_short
    # Asked about the buttons themselves, not what they do: a left-hander's swapped mouse clicks with the right one
    left, right = (2, 1) if u32.GetSystemMetrics(23) else (1, 2)               # SM_SWAPBUTTON
    down = lambda key: u32.GetAsyncKeyState(key) != 0          # down now, or pressed since the last look

    def sample() -> Sample:
        pt, info = wintypes.POINT(), LastInput(size=ctypes.sizeof(LastInput))
        u32.GetCursorPos(ctypes.byref(pt))
        u32.GetLastInputInfo(ctypes.byref(info))
        return Sample((pt.x, pt.y), down(left), down(right), down(0x1B), info.time)
    return sample


class Hands:
    def __init__(self, sampler: Callable[[], Callable[[], Sample]] = windows_sampler,
                 clock: Callable[[], float] = time.monotonic):
        self._sampler, self._clock = sampler, clock
        self.over: Callable[[Tuple[int, int]], str] = lambda at: ""       # the button of ours at a spot, by its name

    def begin(self) -> None:
        """Forgets what was pressed before now."""
        self._sampler()()

    def esc(self) -> bool:
        """Whether Esc is down, or was pressed since the last look (while Lite was reading the screen, say)."""
        return self._sampler()().esc

    def _let_go(self, sample: Callable[[], Sample], stop: threading.Event) -> None:
        """Waits for the button to come up: a slider is still being dragged until then."""
        until = self._clock() + DRAG_S
        while not stop.wait(LOOK_EVERY_S) and self._clock() < until:
            now = sample()
            if not (now.left or now.right):
                return

    @staticmethod
    def judge(do: str, rect: Optional[Rect], click: Sample) -> str:
        """What a click was: "done", "elsewhere", or "" for one that settles nothing (into the box they're to type in,
        or with the other button)."""
        on_it = rect is not None and (rect[0] - NEAR_PX <= click.at[0] <= rect[2] + NEAR_PX
                                      and rect[1] - NEAR_PX <= click.at[1] <= rect[3] + NEAR_PX)
        if do in ("note", "choose") or on_it and do != "type" and click.right == (do == "right_click"):
            return "done"
        return "" if on_it else "elsewhere"

    def during(self, work: Callable[[], object]) -> Tuple[object, Optional[Sample]]:
        """Does some work (reading the screen takes a second) while still watching: its result, and the first click
        made meanwhile. Without this, someone quick clicked the right thing, nobody saw, and the lesson sat waiting
        for them (2026-12-28, live)."""
        clicks, over = [], threading.Event()

        def look() -> None:
            sample = self._sampler()
            before = sample()
            while not over.wait(LOOK_EVERY_S) and not clicks:
                now = sample()
                if (now.left and not before.left) or (now.right and not before.right):
                    clicks.append(now)
                before = now
        watcher = threading.Thread(target=look, name="watch-hands", daemon=True)
        watcher.start()
        try:
            result = work()
        finally:
            over.set()
            watcher.join(1)
        return result, clicks[0] if clicks else None

    def wait(self, do: str, rect: Optional[Rect], stop: threading.Event, seconds: float) -> str:
        """Blocks until something happens: "done" (they clicked or dragged it, with the button asked for), "elsewhere" (they
        clicked something else), "keys" (they typed, pressed or scrolled, then paused), "esc", "stopped" or
        "timeout", or the name of a button of Lite's own (core/note_buttons.py). For "note", and for "choose" (theirs to pick), any click is "done"."""
        sample = self._sampler()                               # made here: it belongs to this thread
        before, started = sample(), self._clock()
        if before.esc:
            return "esc"
        keyed: Optional[float] = None                          # when something was last pressed that wasn't the mouse
        pause = PAUSE_S.get(do, PAUSE_DEFAULT_S)
        while not stop.wait(LOOK_EVERY_S):
            now, t = sample(), self._clock()
            if now.esc and not before.esc:
                return "esc"
            clicked = (now.left and not before.left) or (now.right and not before.right)
            if clicked:
                what = self.over(now.at) or self.judge(do, rect, now)
                if what:
                    self._let_go(sample, stop)
                    return what
                started = t                                    # a click into the box they're to type in
            elif now.last_input != before.last_input:
                started = t
                mouse = now.at != before.at or now.left or now.right or before.left or before.right
                if not mouse:
                    keyed = t
            if keyed is not None and t - keyed >= pause and do not in ("note", "choose"):
                return "keys"
            if t - started > seconds:
                return "timeout"
            before = now
        return "stopped"
