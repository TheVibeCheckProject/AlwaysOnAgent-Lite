"""Quick looks at the screen for a lesson (core/teach.py): has it stopped changing, is the thing still there, and is it
somewhere the plane can't fly. No names are read and nothing leaves the computer: these only compare pixels and ask
Windows about its own windows."""
from __future__ import annotations

import ctypes
import logging
import time
from ctypes import wintypes
from typing import Callable, Optional, Tuple

from PIL import Image, ImageChops, ImageGrab, ImageStat

from core.screen_read import Item, Rect, Snapshot, dpi_aware_thread
from core.setup_guide import _on_top

logger = logging.getLogger("Eyes")

GLANCE = (320, 180)            # the whole screen, small: enough to see a window opening
MOVING = 0.012                 # this much of the screen different from the last glance: still changing
GONE = 26                      # how different (of 255) the target's spot may look before it's something else


def _share_changed(a: Image.Image, b: Image.Image) -> float:
    if a.size != b.size:
        return 1.0
    changed = ImageChops.difference(a, b).point(lambda v: 255 if v > 18 else 0)
    return ImageStat.Stat(changed).mean[0] / 255


class Eyes:
    def _grab(self) -> Image.Image:
        dpi_aware_thread()
        return ImageGrab.grab()

    def _glance(self) -> Image.Image:
        return self._grab().convert("L").resize(GLANCE, Image.BILINEAR)

    def settle(self, least: float, most: float = 4.0, stop=None) -> None:
        """Waits at least `least` seconds, then until the screen has stopped changing: a page opening, a menu sliding
        away. Reading it sooner put the plane on a button that was already gone (2026-12-27, Settings opening)."""
        start = time.monotonic()
        time.sleep(least)
        try:
            before = self._glance()
            while time.monotonic() - start < most and not (stop is not None and stop.is_set()):
                time.sleep(0.25)
                now = self._glance()
                if _share_changed(before, now) < MOVING:
                    return
                before = now
        except Exception as e:                                   # a locked screen can't be looked at
            logger.info("Couldn't watch the screen settle: %s", e)

    def still_there(self, snap: Snapshot, rect: Rect) -> bool:
        """Whether that spot looks as it did when the screen was read: the AI's answer took a second or more."""
        if snap.image is None:
            return True
        x, y = snap.origin
        box = (max(0, rect[0] - x), max(0, rect[1] - y), min(snap.image.width, rect[2] - x),
               min(snap.image.height, rect[3] - y))
        if box[2] - box[0] < 3 or box[3] - box[1] < 3:
            return True                                          # on another monitor: not in the picture
        try:
            now = self._grab()
            if now.size != snap.image.size:
                return False
            diff = ImageChops.difference(snap.image.crop(box).convert("L"), now.crop(box).convert("L"))
            return ImageStat.Stat(diff).mean[0] < GONE
        except Exception:
            return True

    def showing(self, item: Item) -> bool:
        """Whether a listed button is what's really at that spot, not one in a hidden tab."""
        return _on_top(item)

    def make_big(self, hwnd: int) -> bool:
        """Maximizes a window. True if it was small and is big now. A little Settings window hides most of its buttons
        behind a menu; message boxes, which can't be maximized, are left alone."""
        if not hwnd:
            return False
        try:
            u32 = ctypes.WinDLL("user32")
            handle = wintypes.HWND(hwnd)
            if u32.IsZoomed(handle) or not u32.GetWindowLongW(handle, -16) & 0x00010000:   # GWL_STYLE, WS_MAXIMIZEBOX
                return False
            u32.ShowWindowAsync(handle, 3)                        # SW_MAXIMIZE; not waiting, in case it's busy
            for _ in range(20):
                if u32.IsZoomed(handle):
                    return True
                time.sleep(0.1)
        except Exception as e:
            logger.info("Couldn't make the window big: %s", e)
        return False

    def panel_over(self, rect: Optional[Rect]) -> Optional[Tuple[Rect, str]]:
        """When the Start menu, Search or Quick Settings is in front (and rect is in it): the box where nothing can be
        drawn, and where in the menu to look. Windows keeps these on layers above every ordinary window,
        always-on-top ones too."""
        try:
            dpi_aware_thread()
            u32 = ctypes.WinDLL("user32")
            u32.GetForegroundWindow.restype = wintypes.HWND
            u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
            hwnd = u32.GetForegroundWindow()
            if not hwnd or _layer(u32, hwnd) <= 1:
                return None
            r = wintypes.RECT()
            u32.GetWindowRect(hwnd, ctypes.byref(r))
            menu = (r.left, r.top, r.right, r.bottom)
            if rect is not None and not _holds(menu, rect):
                return None
            y = (rect[1] + rect[3]) // 2 if rect else (menu[1] + menu[3]) // 2
            return _widened(menu, y, _covered(u32)), f"Look {whereabouts(rect, menu)}." if rect else ""
        except Exception as e:
            logger.info("Couldn't ask Windows about its layers: %s", e)
            return None


CLEAR = 48                     # a gap this wide beside a menu is really the end of it


def _covered(u32) -> Callable[[int, int], bool]:
    """(x, y) -> whether what's on screen there is on a layer above ours."""
    u32.WindowFromPoint.argtypes, u32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
    u32.GetAncestor.argtypes, u32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND

    def covered(x: int, y: int) -> bool:
        hwnd = u32.WindowFromPoint(wintypes.POINT(x, y))
        return bool(hwnd) and _layer(u32, u32.GetAncestor(hwnd, 2)) > 1              # GA_ROOT
    return covered


def _widened(menu: Rect, y: int, covered: Callable[[int, int], bool], step: int = 8) -> Rect:
    """The menu's box, stretched sideways over anything else up there beside it at that height: Start opens a phone
    panel next to itself, and its own box doesn't count it."""
    rows = [min(max(v, menu[1] + 4), menu[3] - 4) for v in (y - 60, y, y + 60)]

    def edge(x: int, way: int) -> int:
        end, clear = x, 0
        while clear < CLEAR:
            x += way * step
            if any(covered(x, row) for row in rows):
                end, clear = x, 0
            else:
                clear += step
        return end
    return edge(menu[0], -1), menu[1], edge(menu[2], 1), menu[3]


def _holds(panel: Rect, rect: Rect) -> bool:
    x, y = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    return panel[0] <= x <= panel[2] and panel[1] <= y <= panel[3]


def _layer(u32, hwnd) -> int:
    """The window's layer ("band"): 1 is where every app lives. Not in Microsoft's documentation, so if a future
    Windows drops it, the plane simply flies as before."""
    band = wintypes.DWORD()
    u32.GetWindowBand.argtypes = [wintypes.HWND, ctypes.c_void_p]
    return band.value if u32.GetWindowBand(hwnd, ctypes.byref(band)) else 1


def whereabouts(rect: Rect, panel: Rect) -> str:
    """Where in a menu to look, with the plane parked beside it at the same height: "level with the plane, on the left"."""
    x = ((rect[0] + rect[2]) / 2 - panel[0]) / max(1, panel[2] - panel[0])
    across = "on the left" if x < 0.36 else "on the right" if x > 0.64 else "in the middle"
    return f"level with the plane, {across}"
