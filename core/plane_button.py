"""The plane at the edge of the screen: click it to ask, drag it anywhere. For everyone who won't remember a keyboard
shortcut, and for when another app has taken it (Claude Desktop uses Ctrl + Alt + Space too).

A small always-on-top window that never takes the focus, so "the window in front" stays the one they're asking about.
It draws only when it changes, and gets out of the way: during a lesson, while the bar is open, and when something
fills the whole screen (a film, a game, a slide show). Lite's own reading of the screen doesn't see it."""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes
from typing import Callable, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter

from core.overlay import _BLENDFUNCTION, _BITMAPINFOHEADER, _WNDCLASSEXW, _WNDPROC, _to_bgra_premultiplied
from core.plane_art import CYAN, GOLD, NIGHT

logger = logging.getLogger("PlaneButton")

SIZE, GLOW = 58, 14                            # the round button and the room for its glow, at 100% scaling
FROM_RIGHT, DOWN = 34, 0.62                    # where it starts: clear of the scroll bar, below the middle
DRAG_PX = 6                                    # moved less than this: a click with an unsteady hand
LOOK_MS = 400
WM_DESTROY, WM_TIMER, WM_MOUSEMOVE, WM_LDOWN, WM_LUP, WM_MOUSELEAVE = 0x0002, 0x0113, 0x0200, 0x0201, 0x0202, 0x02A3
WM_MOUSEACTIVATE, WM_CLOSE, WM_SETCURSOR, WM_CAPTURECHANGED = 0x0021, 0x0010, 0x0020, 0x0215
WS_EX = 0x80000 | 0x8 | 0x80 | 0x08000000      # LAYERED | TOPMOST | TOOLWINDOW | NOACTIVATE
FULL_SCREEN = {2, 3, 4}                        # Windows' answers for: a full-screen app, a full-screen game, presenting


def draw(scale: float, lit: bool = False) -> Image.Image:
    """Lite's logo on a dark disc; brighter with the mouse on it."""
    from core.tray_icon import create_tray_image
    s, big = scale, 3
    side = int((SIZE + 2 * GLOW) * s)
    c, r = side * big / 2, SIZE * s * big / 2
    disc = Image.new("L", (side * big,) * 2, 0)
    ImageDraw.Draw(disc).ellipse((c - r, c - r, c + r, c + r), fill=255)
    disc = disc.resize((side, side), Image.LANCZOS)
    img = Image.new("RGBA", (side, side), CYAN + (0,))
    img.putalpha(disc.filter(ImageFilter.GaussianBlur(5 * s)).point(lambda v: int(v * (0.75 if lit else 0.35))))
    dark = Image.new("RGBA", (side, side), NIGHT + (0,))
    dark.putalpha(disc.point(lambda v: int(v * 0.94)))
    img = Image.alpha_composite(img, dark)
    rim = Image.new("RGBA", (side * big,) * 2, (0, 0, 0, 0))
    ImageDraw.Draw(rim).ellipse((c - r, c - r, c + r, c + r), outline=(GOLD if lit else CYAN) + (255 if lit else 170,),
                                width=int((2.4 if lit else 1.6) * s * big))
    img = Image.alpha_composite(img, rim.resize((side, side), Image.LANCZOS))
    w = int(SIZE * s * (0.94 if lit else 0.86))
    logo = create_tray_image(w, w)
    img.alpha_composite(logo, ((side - w) // 2, (side - w) // 2))
    return img


def inside(at: Tuple[float, float], area: Tuple[int, int, int, int], side: int) -> Tuple[int, int]:
    """That spot, moved onto the screen if it's off it: a monitor may have been unplugged since."""
    return (int(min(max(at[0], area[0]), area[2] - side)), int(min(max(at[1], area[1]), area[3] - side)))


class SmallWindow:
    """A picture that can be clicked: always on top, never takes the focus, and isn't in Lite's own screenshots. Its
    _wndproc() and everything starting with _ run in the window's own thread."""
    at: Optional[Tuple[int, int]] = None
    _hwnd = None

    def _dlls(self) -> float:
        """Private copies of the DLLs, for this window's own thread: the types set here can't change how other code
        calls them. Returns the screen's scaling."""
        u32, g32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
        self._u32, self._g32 = u32, g32
        H, I, P = wintypes.HWND, ctypes.c_int, ctypes.c_void_p
        for dll, name, args, res in [
            (u32, "DefWindowProcW", [H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], ctypes.c_ssize_t),
            (u32, "CreateWindowExW", [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, I, I, I, I, H,
                                      wintypes.HANDLE, wintypes.HINSTANCE, P], H),
            (u32, "UpdateLayeredWindow", [H, wintypes.HDC, P, P, wintypes.HDC, P, wintypes.DWORD, P, wintypes.DWORD],
             wintypes.BOOL),
            (u32, "SetWindowPos", [H, H, I, I, I, I, wintypes.UINT], wintypes.BOOL),
            (u32, "ShowWindow", [H, I], wintypes.BOOL), (u32, "DestroyWindow", [H], wintypes.BOOL),
            (u32, "SetTimer", [H, P, wintypes.UINT, P], P), (u32, "SetCapture", [H], H),
            (u32, "PostMessageW", [H, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL),
            (u32, "GetMessageW", [P, H, wintypes.UINT, wintypes.UINT], wintypes.BOOL),
            (u32, "DispatchMessageW", [P], ctypes.c_ssize_t), (u32, "GetDC", [H], wintypes.HDC),
            (u32, "ReleaseDC", [H, wintypes.HDC], I), (u32, "RegisterClassExW", [P], wintypes.ATOM),
            (u32, "SetThreadDpiAwarenessContext", [P], P), (u32, "LoadCursorW", [wintypes.HINSTANCE, P], wintypes.HANDLE),
            (u32, "SetCursor", [wintypes.HANDLE], wintypes.HANDLE), (u32, "SetWindowDisplayAffinity", [H, wintypes.DWORD], wintypes.BOOL),
            (g32, "CreateCompatibleDC", [wintypes.HDC], wintypes.HDC), (g32, "DeleteDC", [wintypes.HDC], wintypes.BOOL),
            (g32, "CreateDIBSection", [wintypes.HDC, P, wintypes.UINT, P, wintypes.HANDLE, wintypes.DWORD], wintypes.HBITMAP),
            (g32, "SelectObject", [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ),
            (g32, "DeleteObject", [wintypes.HGDIOBJ], wintypes.BOOL),
            (k32, "GetModuleHandleW", [wintypes.LPCWSTR], wintypes.HMODULE),
        ]:
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, res
        u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        return max(1.0, u32.GetDpiForSystem() / 96)

    def _open(self, name: str, title: str) -> None:
        u32 = self._u32
        self._hand = u32.LoadCursorW(None, ctypes.c_void_p(32649))
        self._proc = _WNDPROC(self._wndproc)                                          # kept alive on self
        hinst = ctypes.WinDLL("kernel32").GetModuleHandleW(None)
        wc = _WNDCLASSEXW(cbSize=ctypes.sizeof(_WNDCLASSEXW), lpfnWndProc=self._proc, hInstance=hinst, lpszClassName=name)
        u32.RegisterClassExW(ctypes.byref(wc))
        self._hwnd = u32.CreateWindowExW(WS_EX, name, title, 0x80000000, *(self.at or (0, 0)), 1, 1, None, None, hinst, None)
        if not self._hwnd:
            raise OSError("no window")
        u32.SetWindowDisplayAffinity(self._hwnd, 0x11)                                # not in Lite's own screenshots

    def _pump(self) -> None:
        msg = wintypes.MSG()
        while self._u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            self._u32.TranslateMessage(ctypes.byref(msg))
            self._u32.DispatchMessageW(ctypes.byref(msg))

    def _mouse(self) -> Tuple[int, int]:
        p = wintypes.POINT()
        self._u32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y

    def _track(self) -> None:
        """Asks to be told when the mouse leaves."""
        class Track(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwnd", wintypes.HWND), ("time", wintypes.DWORD)]
        self._u32.TrackMouseEvent(ctypes.byref(Track(ctypes.sizeof(Track), 2, self._hwnd, 0)))

    def _draw(self, img: Image.Image) -> None:
        u32, g32 = self._u32, self._g32
        w, h = img.size
        info = _BITMAPINFOHEADER(biSize=ctypes.sizeof(_BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1,
                                 biBitCount=32, biCompression=0)
        screen, mem, bits = u32.GetDC(None), None, ctypes.c_void_p()
        mem = g32.CreateCompatibleDC(screen)
        dib = g32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        old = g32.SelectObject(mem, dib)
        try:
            data = _to_bgra_premultiplied(img)
            ctypes.memmove(bits, data, len(data))
            u32.UpdateLayeredWindow(self._hwnd, screen, ctypes.byref(wintypes.POINT(*self.at)),
                                    ctypes.byref(wintypes.SIZE(w, h)), mem, ctypes.byref(wintypes.POINT(0, 0)), 0,
                                    ctypes.byref(_BLENDFUNCTION(0, 0, 255, 1)), 2)
        finally:
            g32.SelectObject(mem, old)
            g32.DeleteObject(dib)
            g32.DeleteDC(mem)
            u32.ReleaseDC(None, screen)


class PlaneButton(SmallWindow):
    """on_click() runs in its own thread. away() -> True while it should be out of sight; moved((x, y)) when it's been
    dragged somewhere, to be there next time."""

    def __init__(self, on_click: Callable[[], None], away: Callable[[], bool],
                 moved: Callable[[Tuple[int, int]], None] = lambda at: None, at: Optional[Tuple[int, int]] = None):
        self.on_click, self.away, self.moved, self.at = on_click, away, moved, at
        self._hwnd = None
        self._press: Optional[Tuple[int, int, int, int]] = None    # the mouse and the button when it went down
        self._dragged = self._lit = self.visible = False
        self.over_all = False             # shown even over something that fills the screen: the tour's own dark sheet does
        self._ready = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="plane-button", daemon=True).start()
        self._ready.wait(3)

    def stop(self) -> None:
        if self._hwnd:
            self._u32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)

    def box(self) -> Optional[Tuple[int, int, int, int]]:
        """Where it is on screen (or will be, once it's back in sight), without its glow."""
        if not self.at:
            return None
        rim = GLOW * self._side / self._looks[False].width if self._looks else 0
        l, t = self.at
        return int(l + rim), int(t + rim), int(l + self._side - rim), int(t + self._side - rim)

    # -- the button's own thread
    def _run(self) -> None:
        try:
            self._make()
        except Exception as e:
            logger.error("The plane button couldn't start: %s", e)
            return
        finally:
            self._ready.set()
        self._pump()

    def _make(self) -> None:
        scale, u32 = self._dlls(), self._u32
        self._looks = {lit: draw(scale, lit) for lit in (False, True)}
        self._side = self._looks[False].width
        self._drag_px = DRAG_PX * scale
        area = wintypes.RECT()
        u32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)                    # the main screen, minus the taskbar
        every = (u32.GetSystemMetrics(76), u32.GetSystemMetrics(77),
                 u32.GetSystemMetrics(76) + u32.GetSystemMetrics(78), u32.GetSystemMetrics(77) + u32.GetSystemMetrics(79))
        first = (area.right - self._side - (FROM_RIGHT - GLOW) * scale, area.top + (area.bottom - area.top) * DOWN)
        self.at = inside(self.at, every, self._side) if self.at else inside(first, every, self._side)
        self._open("LitePlaneButton", "Ask Lite")
        self._paint()
        self._look()
        u32.SetTimer(self._hwnd, 1, LOOK_MS, None)

    def _full_screen(self) -> bool:
        state = ctypes.c_int(0)
        try:
            ctypes.WinDLL("shell32").SHQueryUserNotificationState(ctypes.byref(state))
        except Exception:
            return False
        return state.value in FULL_SCREEN

    def _look(self) -> None:
        """Shows or hides it, as things are now."""
        want = not self.away() and (self.over_all or not self._full_screen())
        if want != self.visible:
            self.visible = want
            self._press = None
            self._u32.ShowWindow(self._hwnd, 4 if want else 0)                       # SW_SHOWNOACTIVATE, SW_HIDE
            if want:                                                                 # over what opened meanwhile
                self._u32.SetWindowPos(self._hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x13)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_MOUSEACTIVATE:
                return 3                                                             # MA_NOACTIVATE
            if msg == WM_TIMER:
                self._look()
                return 0
            if msg == WM_SETCURSOR:
                self._u32.SetCursor(self._hand)
                return 1
            if msg == WM_LDOWN:
                self._press, self._dragged = self._mouse() + tuple(self.at), False
                self._u32.SetCapture(hwnd)
                return 0
            if msg == WM_MOUSEMOVE:
                self._light(True)
                if self._press:
                    self._drag(self._mouse())
                return 0
            if msg == WM_MOUSELEAVE:
                self._light(False)
                return 0
            if msg == WM_LUP:
                pressed, self._press = self._press, None
                self._u32.ReleaseCapture()
                if pressed and self._dragged:
                    threading.Thread(target=self.moved, args=(tuple(self.at),), daemon=True).start()
                elif pressed:
                    self._light(False)
                    threading.Thread(target=self.on_click, daemon=True).start()
                return 0
            if msg == WM_CAPTURECHANGED:
                self._press = None
                return 0
            if msg == WM_CLOSE:
                self._u32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self._hwnd = None
                self._u32.PostQuitMessage(0)
                return 0
        except Exception as e:
            logger.error("The plane button tripped: %s", e)
        return self._u32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _drag(self, now: Tuple[int, int]) -> None:
        x0, y0, left, top = self._press
        dx, dy = now[0] - x0, now[1] - y0
        if not self._dragged and max(abs(dx), abs(dy)) < self._drag_px:
            return
        self._dragged = True
        self.at = (left + dx, top + dy)
        self._u32.SetWindowPos(self._hwnd, None, *self.at, 0, 0, 0x15)               # NOSIZE | NOZORDER | NOACTIVATE

    def _light(self, on: bool) -> None:
        if on == self._lit:
            return
        self._lit = on
        self._paint()
        if on:
            self._track()

    def _paint(self) -> None:
        self._draw(self._looks[self._lit])
