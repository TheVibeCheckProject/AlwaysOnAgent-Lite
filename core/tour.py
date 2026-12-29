""""Meet your agent's plane": the windows step aside, the screen dims, and the plane introduces itself by writing on it.

Five short pages, at the reader's own pace (a click anywhere goes on, Esc stops): hello, where it waits, asking where
something is (the real bar types the question, and the plane circles the real clock), telling it to do something, and then
their turn: they click the plane and ask for something themselves. Afterwards every window is back as it was.

Nothing is sent anywhere, and only the taskbar's list is read, to know where the clock is. Windows-only."""
from __future__ import annotations

import ctypes
import logging
import queue
import re
import threading
import time
from ctypes import wintypes
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from core.config import load_config

logger = logging.getLogger("Tour")

Rect = Tuple[int, int, int, int]
DARK, FADE_S = 158, 0.45                       # how dark the screen gets (of 255), and how fast
TWICE_S = 0.6                                  # a double-click is one click: the second would skip a page unread
LEFT_ALONE_S = 240.0                           # nobody there: the windows come back by themselves
SHOWN_S = 6.0                                  # how long the plane's own circle stays up after they've asked
QUESTION = "Where's the clock?"
ON, OUT = "Click anywhere to go on      Esc stops", "Or press Esc to go back"


# ---------------------------------------------------------------- the windows, out of the way and back

def _user32():
    u32 = ctypes.WinDLL("user32")
    H, I = wintypes.HWND, ctypes.c_int
    for name, args, res in [
        ("IsWindowVisible", [H], wintypes.BOOL), ("IsIconic", [H], wintypes.BOOL), ("IsWindow", [H], wintypes.BOOL),
        ("IsHungAppWindow", [H], wintypes.BOOL), ("GetWindow", [H, wintypes.UINT], H), ("GetForegroundWindow", [], H),
        ("GetWindowLongW", [H, I], ctypes.c_long), ("GetClassNameW", [H, wintypes.LPWSTR, I], I),
        ("GetWindowPlacement", [H, ctypes.c_void_p], wintypes.BOOL), ("SetWindowPlacement", [H, ctypes.c_void_p], wintypes.BOOL),
        ("ShowWindowAsync", [H, I], wintypes.BOOL), ("GetWindowThreadProcessId", [H, ctypes.c_void_p], wintypes.DWORD),
        ("SetThreadDpiAwarenessContext", [ctypes.c_void_p], ctypes.c_void_p),
        ("SetForegroundWindow", [H], wintypes.BOOL), ("BringWindowToTop", [H], wintypes.BOOL),
        ("AttachThreadInput", [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL], wintypes.BOOL),
        ("SetWindowPos", [H, H, I, I, I, I, wintypes.UINT], wintypes.BOOL),
    ]:
        fn = getattr(u32, name)
        fn.argtypes, fn.restype = args, res
    return u32


class _Placement(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("show", wintypes.UINT), ("min", wintypes.POINT),
                ("max", wintypes.POINT), ("normal", wintypes.RECT)]


def _kind(u32, hwnd) -> str:
    name = ctypes.create_unicode_buffer(128)
    u32.GetClassNameW(hwnd, name, 128)
    return name.value


class Tucked:
    """The windows that were open, minimized, and how each one was. Lite's own window goes with them."""

    def __init__(self):
        from core.windows import _SHELL
        u32 = _user32()
        u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        self.windows: List[Tuple[int, _Placement]] = []                     # front one first

        def look(hwnd, _l):
            hidden = wintypes.DWORD()
            if (not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd) or u32.GetWindow(hwnd, 4)       # another one's box
                    or u32.GetWindowLongW(hwnd, -20) & 0x80                                         # a tool window
                    or _kind(u32, hwnd) in _SHELL or u32.IsHungAppWindow(hwnd)):
                return True
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(hidden), 4)
            place = _Placement(length=ctypes.sizeof(_Placement))
            if not hidden.value and u32.GetWindowPlacement(hwnd, ctypes.byref(place)):
                self.windows.append((int(hwnd), place))
            return True
        u32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(look), 0)
        for hwnd, _ in self.windows:
            u32.ShowWindowAsync(hwnd, 7)                                    # minimized, and nothing else comes to the front

    def back(self) -> None:
        """Every window as it was, the front one last. One they've opened up themselves, or closed, is left alone, and so
        is what they've got in front now (the calculator they just asked for)."""
        windows, self.windows = self.windows, []
        if not windows:
            return
        u32 = _user32()
        u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        mine = theirs_in_front(u32)
        for hwnd, place in reversed(windows):
            if u32.IsWindow(hwnd) and u32.IsIconic(hwnd):
                place.flags |= 4                                            # don't wait for a slow one
                u32.SetWindowPlacement(hwnd, ctypes.byref(place))
        # A slow one comes back a moment later and puts itself in front: looked at again until they're all in their places
        for _ in range(5):
            time.sleep(0.35)
            order = ([mine] if mine else []) + [h for h, _ in windows if h != mine and u32.IsWindow(h) and not u32.IsIconic(h)]
            if len(order) == len(windows) + bool(mine) and stacked(u32, order):
                return
            if order:
                take_front(u32, order[0])
            for above, hwnd in zip(order, order[1:]):
                u32.SetWindowPos(hwnd, above, 0, 0, 0, 0, 0x4013)           # NOSIZE | NOMOVE | NOACTIVATE, not waiting


def take_front(u32, hwnd: int) -> None:
    """Puts a window in front and gives it the keyboard. Windows only lets the app in front hand that over, and by now
    that's one of those that just came back: joined to its thread for a moment, this counts as that app asking."""
    here, there = ctypes.windll.kernel32.GetCurrentThreadId(), u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), None)
    joined = bool(there and there != here and u32.AttachThreadInput(here, there, True))
    try:
        u32.BringWindowToTop(hwnd)
        u32.SetForegroundWindow(hwnd)
    finally:
        if joined:
            u32.AttachThreadInput(here, there, False)


def stacked(u32, order: List[int]) -> bool:
    """Whether these windows lie on each other in this order, the first one in front."""
    seen: List[int] = []

    def look(hwnd, _l):
        if hwnd in order:
            seen.append(int(hwnd))
        return True
    u32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(look), 0)
    return seen == order and u32.GetForegroundWindow() == order[0]


def theirs_in_front(u32=None) -> int:
    """The window in front, if it's another app's (not Lite's, not the desktop or the taskbar)."""
    import os
    from core.windows import _SHELL
    u32 = u32 or _user32()
    hwnd, pid = u32.GetForegroundWindow(), wintypes.DWORD()
    if not hwnd or _kind(u32, hwnd) in _SHELL:
        return 0
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return 0 if pid.value == os.getpid() else int(hwnd)


def find_clock() -> Optional[Rect]:
    """Where the taskbar's clock is: the last thing on it with a time in its name ("Clock 6:34 AM", "18.34")."""
    from core import screen_read
    try:
        import uiautomation as auto
        screen_read.dpi_aware_thread()
        with auto.UIAutomationInitializerInThread():
            bar = auto.PaneControl(searchDepth=1, ClassName="Shell_TrayWnd")
            items = screen_read._walk(bar, budget=400, seconds=1.5) if bar.Exists(0, 0) else []
        return clock_in(items)
    except Exception as e:
        logger.info("Couldn't find the clock: %s", e)
        return None


def clock_in(items: Sequence) -> Optional[Rect]:
    timed = [i for i in items if re.search(r"\d{1,2}\s?[:.]\s?\d{2}", i.name)]
    return max(timed, key=lambda i: (i.rect[2], i.rect[2] - i.rect[0])).rect if timed else None


# ---------------------------------------------------------------- the dark behind the words

WM_DESTROY, WM_CLOSE, WM_KEYDOWN, WM_TIMER, WM_LDOWN, WM_APP = 0x2, 0x10, 0x100, 0x113, 0x201, 0x8000


KEYS = {0x1B: "end", 0x0D: "next", 0x20: "next", 0x27: "next", 0x28: "next", 0x22: "next"}


class Veil:
    """A dark sheet over every screen, under the plane. It takes the clicks, so none lands on what's below, and the keys:
    on_do("next") for a click, Enter, Space or an arrow, on_do("end") for Esc."""

    def __init__(self, on_do: Callable[[str], None], dark: int = DARK, keys: Dict[int, str] = KEYS):
        self.on_do, self._hwnd, self._level, self._goal, self._dark, self._keys = on_do, None, 0, dark, dark, keys
        self._ready = threading.Event()

    def show(self) -> None:
        threading.Thread(target=self._run, name="tour-veil", daemon=True).start()
        self._ready.wait(3)

    def say(self, words: str) -> None:
        """The window's name is what the plane has written, for a screen reader."""
        if self._hwnd:
            self._u32.SetWindowTextW(self._hwnd, words)

    def take_keys(self) -> None:
        if self._hwnd:
            self._u32.PostMessageW(self._hwnd, WM_APP + 1, 0, 0)

    def lift(self, at_once: bool = False) -> None:
        if self._hwnd:
            self._u32.PostMessageW(self._hwnd, WM_CLOSE if at_once else WM_APP + 2, 0, 0)

    def _run(self) -> None:
        try:
            self._make()
        except Exception as e:
            logger.error("The dark sheet couldn't be shown: %s", e)
            return
        finally:
            self._ready.set()
        msg = wintypes.MSG()
        while self._u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            self._u32.DispatchMessageW(ctypes.byref(msg))

    def _make(self) -> None:
        from core.overlay import _WNDCLASSEXW, _WNDPROC
        u32, g32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
        H, I, P, U = wintypes.HWND, ctypes.c_int, ctypes.c_void_p, wintypes.UINT
        for dll, name, args, res in [
            (u32, "DefWindowProcW", [H, U, wintypes.WPARAM, wintypes.LPARAM], ctypes.c_ssize_t),
            (u32, "CreateWindowExW", [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, I, I, I, I, H,
                                      wintypes.HANDLE, wintypes.HINSTANCE, P], H),
            (u32, "SetLayeredWindowAttributes", [H, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD], wintypes.BOOL),
            (u32, "ShowWindow", [H, I], wintypes.BOOL), (u32, "DestroyWindow", [H], wintypes.BOOL),
            (u32, "SetForegroundWindow", [H], wintypes.BOOL), (u32, "SetWindowTextW", [H, wintypes.LPCWSTR], wintypes.BOOL),
            (u32, "SetTimer", [H, P, U, P], P), (u32, "KillTimer", [H, P], wintypes.BOOL),
            (u32, "PostMessageW", [H, U, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL),
            (u32, "GetMessageW", [P, H, U, U], wintypes.BOOL), (u32, "DispatchMessageW", [P], ctypes.c_ssize_t),
            (u32, "RegisterClassExW", [P], wintypes.ATOM), (u32, "SetThreadDpiAwarenessContext", [P], P),
            (u32, "LoadCursorW", [wintypes.HINSTANCE, P], wintypes.HANDLE),
            (g32, "CreateSolidBrush", [wintypes.DWORD], wintypes.HANDLE),
            (k32, "GetModuleHandleW", [wintypes.LPCWSTR], wintypes.HMODULE),
        ]:
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, res
        self._u32 = u32
        u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        self._proc = _WNDPROC(self._wndproc)                                # kept alive on self
        hinst, kind = k32.GetModuleHandleW(None), f"LiteTourVeil{id(self)}"
        wc = _WNDCLASSEXW(cbSize=ctypes.sizeof(_WNDCLASSEXW), lpfnWndProc=self._proc, hInstance=hinst, lpszClassName=kind,
                          hCursor=u32.LoadCursorW(None, ctypes.c_void_p(32649)), hbrBackground=g32.CreateSolidBrush(0x140805))
        u32.RegisterClassExW(ctypes.byref(wc))
        self._hwnd = u32.CreateWindowExW(0x80000 | 0x8 | 0x80, kind, "Lite's tour", 0x80000000,     # LAYERED, TOPMOST, TOOLWINDOW
                                         *(u32.GetSystemMetrics(n) for n in (76, 77, 78, 79)), None, None, hinst, None)
        if not self._hwnd:
            raise OSError("no window")
        u32.SetLayeredWindowAttributes(self._hwnd, 0, 0, 2)
        u32.ShowWindow(self._hwnd, 5)
        u32.SetForegroundWindow(self._hwnd)
        u32.SetTimer(self._hwnd, 1, 15, None)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TIMER:
                step = max(1, int(self._dark * 0.015 / FADE_S))
                self._level = min(self._goal, self._level + step) if self._level < self._goal else max(self._goal, self._level - step)
                self._u32.SetLayeredWindowAttributes(hwnd, 0, self._level, 2)
                if self._level == self._goal:
                    self._u32.KillTimer(hwnd, 1)
                    if not self._goal:
                        self._u32.DestroyWindow(hwnd)
                return 0
            if msg == WM_LDOWN:
                self.on_do("next")
                return 0
            if msg == WM_KEYDOWN:
                what = self._keys.get(wparam, "")
                if what and not lparam & 0x40000000:                        # held down is once
                    self.on_do(what)
                return 0
            if msg == WM_APP + 1:
                self._u32.SetForegroundWindow(hwnd)
                return 0
            if msg == WM_APP + 2:
                self._goal = 0
                self._u32.SetTimer(hwnd, 1, 15, None)
                return 0
            if msg == WM_CLOSE:
                self._u32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self._hwnd = None
                self._u32.PostQuitMessage(0)
                return 0
        except Exception as e:
            logger.error("The dark sheet tripped: %s", e)
        return self._u32.DefWindowProcW(hwnd, msg, wparam, lparam)


# ---------------------------------------------------------------- the tour

def keys_said(hotkey: str) -> str:
    """ "ctrl+alt+space" -> "Ctrl + Alt + Space"."""
    return " + ".join(k.strip().capitalize() for k in (hotkey or "ctrl+alt+space").split("+"))


class Tour:
    """start() once from anywhere; `ui` is the PointMeUI (its overlay, bar and plane button)."""

    def __init__(self, ui, veil=Veil, tuck=Tucked, clock=find_clock):
        self.ui, self._veil, self._tuck, self._clock = ui, veil, tuck, clock
        self.running = False
        self.hide_button: Optional[bool] = None                             # None: as always
        self.showing = False                                                # the bar is typing its example
        self.their_turn = False                                             # waiting for them to click the plane
        self._did: "queue.Queue[str]" = queue.Queue()
        self._over = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._scene, self._at = None, (0, 0)
        self._asked: "queue.Queue[Tuple[int, int]]" = queue.Queue()
        self._real: Tuple[str, float] = ("", 0.0)                           # how their own first question went, and when

    # -- from anywhere
    def start(self) -> bool:
        with self._lock:
            if self.running:
                return False
            self.running = True
        self._over.clear()
        self._thread = threading.Thread(target=self._run, name="tour", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        """Lite is closing: their windows must be back before it's gone."""
        self._over.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(4)

    def clicked(self) -> bool:
        """The plane was clicked, or its keys pressed. True if that was for the tour."""
        if not self.running:
            return False
        if self.their_turn:
            self._did.put("plane")
            return True
        return self.hide_button is not None                                 # in the middle of it: not yet

    def asked(self, plane_xy: Tuple[int, int]) -> None:
        self._asked.put(plane_xy)

    def went(self, how: str) -> None:
        self._real = (how, time.monotonic())

    # -- its own thread
    def _run(self) -> None:
        self._did, self._asked, self._real, self._scene = queue.Queue(), queue.Queue(), ("", 0.0), None
        veil, tucked = self._veil(self._did.put), None
        self.hide_button = True
        try:
            self.ui.teacher.stop()
            if self.ui.bar.visible:
                self.ui.bar.hide()
            veil.show()
            tucked = self._tuck()
            if self._pages(veil) == "plane":
                self.their_turn, self.hide_button = False, None
                self.ui.overlay.clear()
                veil.lift(at_once=True)                                     # before the screen is read
                self.ui.open_bar()
                self._practice()
        except Exception as e:
            logger.exception("The tour stopped: %s", e)
        finally:
            self.their_turn = self.showing = False
            self.hide_button = None
            veil.lift(at_once=self._over.is_set())
            if not self._real[0]:                                           # else its goodbye is still on the screen
                self.ui.overlay.clear()
            if tucked:
                tucked.back()
            self.running = False

    def _pages(self, veil) -> str:
        from core.lesson_frames import monitor_all, monitor_box
        cfg, u32 = load_config(), ctypes.windll.user32
        you, agent = cfg.get("user_name") or "", cfg.get("assistant_name") or "Lite"
        main = monitor_all((u32.GetSystemMetrics(0) // 2, u32.GetSystemMetrics(1) // 2)) or (0, 0, 1920, 1080)
        box = self.ui.button.box() if self.ui.button and self.ui.button_wanted() else None
        keys = self.ui.keys()
        clock: List[Optional[Rect]] = []
        finder = threading.Thread(target=lambda: clock.append(self._clock()), daemon=True)
        finder.start()
        self._at = ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2) if box else (main[2] - 40, (main[1] + main[3]) // 2)

        def page(words, rect=None, hint=ON, **more) -> str:
            veil.say(". ".join(t for t, _ in words))
            spot = ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2) if rect else ((main[0] + main[2]) / 2, (main[1] + main[3]) / 2)
            self._show(words, rect, hint, monitor_all(spot) or main, monitor_box(spot), **more)
            return self._wait(hint)

        if self._over.wait(0.35):
            return "end"
        hello = f"Hi {you}!" if you and you != "Friend" else "Hi there!"
        how = page([(hello, "title"), (f"I'm {agent}. I can help right here on your screen.", "say")])
        if how != "next":
            return how
        if box:
            self.hide_button = False
            how = page([("This is my button", "title"), ("Click it whenever you need a hand.", "say"),
                        ("In your way? Drag it anywhere.", "say")], box)
            self.hide_button = True
        else:
            how = page([("Ask any time", "title"), (f"Press {keys} together." if keys else
                        "Switch on my button in Settings, under On-screen help.", "say")])
        if how != "next":
            return how

        # The real bar types a real question
        finder.join(2)
        found = clock[0] if clock else None
        if found:
            width, height = main[2] - main[0], main[3] - main[1]
            how = page([("Ask me where things are", "title")], hint="", middle=0.56,
                       leave=(main[0] + width * 0.56, main[1] + height * 0.32))
            if how != "next":
                return how
            how = self._example()
            if how != "next":
                return how
            veil.take_keys()
            how = page([("There it is!", "title"), ("I can find anything on your screen.", "say")], found)
            if how != "next":
                return how
        how = page([("Or tell me what to do", "title"), ("“Open the calculator”", "ask"), ("“Open my pictures”", "ask"),
                    ("“How do I change my wallpaper?”", "ask"), ("I'll do it, or show you how, one step at a time.", "say")])
        if how != "next":
            return how
        self.hide_button, self.their_turn = (False if box else True), True
        way = "Click the button, then type what you need." if box else f"Press {keys}, then type what you need." if keys else \
            "Switch on my button in Settings, then type what you need."
        return page([("Your turn!", "title"), (way, "say"), ("Stuck? Type help.", "say")], box, OUT)

    def _show(self, words, rect, hint, home, floor, **more) -> None:
        from core.tour_frames import WriteFrames
        old, at = self._scene, self._scene.perch if self._scene else self._at
        if not self._asked.empty():                                         # it takes off from the bar this time
            at = self._asked.get()
        ready = threading.Event()

        def make(screen, scale):
            try:
                self._scene = WriteFrames(at, words, screen, scale, rect=rect, hint=hint, old=old, home=home,
                                          floor=floor[3] if floor else None, **more)
            finally:
                ready.set()
            return self._scene
        self.ui.overlay.scene(make)
        ready.wait(5)

    def _wait(self, hint: str) -> str:
        """"next", "plane" or "end". The first click finishes the writing, the next turns the page. A page with nothing
        to click for goes on by itself once it's written."""
        while not self._did.empty():
            self._did.get()
        last = started = here = time.monotonic()
        while not self._over.is_set():
            if not hint and self._scene and self._scene.done:
                return "next"
            here = here if theirs_in_front() else time.monotonic()
            if time.monotonic() - here > 1.2:                               # they've gone to another app
                return "end"
            try:
                did = self._did.get(timeout=0.05)
            except queue.Empty:
                if time.monotonic() - started > LEFT_ALONE_S:
                    return "end"
                continue
            now = time.monotonic()
            if did in ("plane", "end"):
                return did
            if now - last < TWICE_S:
                last = now
                continue
            last = now
            if self._scene and self._scene.hurry():
                continue
            if hint == ON:
                return "next"
        return "end"

    def _example(self) -> str:
        """The bar opens, types the question itself and "sends" it here, so it takes no AI and always works."""
        self.showing = True
        try:
            self.ui.bar.demo(QUESTION)
            until = time.monotonic() + 12
            while time.monotonic() < until and not self._over.is_set():
                try:
                    at = self._asked.get(timeout=0.05)
                except queue.Empty:
                    if not self._did.empty() and self._did.get() == "end":
                        self.ui.bar.hide()
                        return "end"
                    continue
                self.ui.bar.launch()
                self._asked.put(at)                                         # where the next page takes off
                return "next"
            self.ui.bar.hide()
            return "end" if self._over.is_set() else "next"
        finally:
            self.showing = False

    def _practice(self) -> None:
        """Their own question, for real. Once it's been answered and they've had time to look: well done."""
        ui, opened = self.ui, time.monotonic()
        while not self._over.wait(0.1) and time.monotonic() - opened < LEFT_ALONE_S * 2:
            how, when = self._real
            if ui.asking or ui.teacher.busy() or ui.help.open:
                continue
            if how == "help":                                               # not their question yet
                self._real, opened = ("", 0.0), time.monotonic()
                continue
            if how == "done" and time.monotonic() - when > SHOWN_S:
                break
            if how != "done" and not ui.bar.visible and time.monotonic() - max(opened, when) > 1.5:
                self._real = ("", 0.0)
                return                                                      # they put the bar away
        else:
            return
        if ui.bar.visible:
            ui.bar.hide()
        u32 = ctypes.windll.user32
        ui.overlay.finish((u32.GetSystemMetrics(0) // 2, u32.GetSystemMetrics(1) // 2), "You've got it! I'm here whenever you need me.")
        self._over.wait(2.6)
