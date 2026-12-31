"""The "Where is…?" bar, drawn by Lite itself: a small neon pill that grows as you type.

A native layered window like the plane's overlay (core/overlay.py), so the pill has real soft edges and a glow, with
nothing square around it. (A pywebview window cut to a pill still showed its box: the web view draws outside a window
region, 2026-11-11.) Lite handles the typing itself: letters, Backspace, Ctrl+Backspace, Ctrl+V, Enter, Esc; clicking
anywhere else closes it. Text is the splash's handwriting (static/fonts/gochi_hand.ttf), the paper plane is the send
key, and status lines ("Looking…", "I couldn't find…") float under the pill in the same hand.
"""
from __future__ import annotations

import ctypes
import logging
import math
import queue
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from core.overlay import _BITMAPINFOHEADER, _BLENDFUNCTION, _WNDCLASSEXW, _WNDPROC, _to_bgra_premultiplied
from core.plane_art import plane_sprite

logger = logging.getLogger("NeonBar")

FONT = Path(__file__).resolve().parent.parent / "static" / "fonts" / "gochi_hand.ttf"
INK, NEON, GOLD, PINK, DIM = (234, 246, 255), (0, 240, 255), (255, 194, 26), (255, 79, 163), (154, 163, 189)

# Sizes at 100% scaling (multiplied by the screen's scale)
PILL_H, MIN_W, MAX_W, PAD, PLANE_W, GLOW, BELOW = 60, 300, 760, 26, 46, 22, 46
# Under the empty bar: one a time it's opened, so people find out what else they can ask
HINTS = ("Press Enter to ask  ·  Not sure? Type help", "Try: how do I change my wallpaper?",
         "Try: what's this?  (rest the mouse on it first)", "Try: open Calculator",
         "Try: show me my desktop", "Try: bring my windows back")
DEMO_WAIT_S, DEMO_KEY_S, DEMO_READ_S = 0.7, 0.07, 0.7     # setup's try-out: the bar types the question for them to watch
CHIPS_H, CHIP_PAD, CHIP_GAP = 56, 16, 12      # the choices under the bar (choose())

WM_KEYDOWN, WM_CHAR, WM_LBUTTONDOWN, WM_ACTIVATE, WM_APP = 0x0100, 0x0102, 0x0201, 0x0006, 0x8000
WS_POPUP = 0x80000000
WS_EX = 0x80000 | 0x8 | 0x80          # LAYERED | TOPMOST | TOOLWINDOW (takes focus: it's typed into)


class NeonBar:
    """show() / hide() / status() from any thread; on_submit(text, plane_xy) is called in a worker thread on Enter."""

    def __init__(self, on_submit: Callable[[str, Tuple[int, int]], None], is_agreed: Callable[[], bool],
                 on_agree: Callable[[], None], suggest: Callable[[], List[str]] = lambda: []):
        self.suggest, self.offers = suggest, []       # questions to offer as buttons while nothing is typed
        self.on_submit, self.is_agreed, self.on_agree = on_submit, is_agreed, on_agree
        self.visible = False
        self.said = ""                            # the kind of the last status ("bad": it didn't work)
        self.demo_text = ""                       # what it's typing by itself (demo())
        self.opens = -1                           # how often it's been opened: picks the hint
        # Set here, not only in _reset(): Windows sends the window messages while CreateWindowExW is still running,
        # before _reset() has run, and the window procedure reads these
        self.choices = None
        self._chip_boxes: List[Tuple[float, float, float, float]] = []
        self._cmds: "queue.Queue" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._hwnd = None
        self._ready = threading.Event()

    # -- from any thread
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="neon-bar", daemon=True)
        self._thread.start()
        self._ready.wait(3)

    def show(self, text: str = "") -> None:
        """text: something to start with, to send or to change first."""
        self._send(("show", text))

    def demo(self, text: str) -> None:
        """Opens and types a question by itself, then sends it: the example in "Meet your agent's plane"."""
        self._send(("demo", text))

    def hide(self) -> None:
        self._send(("hide",))

    def status(self, text: str, kind: str = "") -> None:
        self.said = kind
        self._send(("status", text, kind))

    def launch(self) -> None:
        """Found it: the bar's plane lifts off, then the bar hides (the overlay's plane carries on)."""
        self._send(("launch",))

    def choose(self, question: str, options: List[str], timeout: float = 60.0, *, stay_open: bool = False) -> Optional[int]:
        """Asks which one, with the options as neon chips under the bar: a click or the number key picks one.
        Blocks the calling (worker) thread; returns the index, or None for Esc, clicking away, or no answer."""
        done = threading.Event()
        box = {"pick": None, "stay_open": stay_open}
        self._send(("choose", question, list(options)[:4], done, box))
        if not done.wait(timeout):
            self._send(("unchoose", done))            # only this question: a newer one stays up
            return None
        return box["pick"]

    def _send(self, cmd) -> None:
        self._cmds.put(cmd)
        if self._hwnd:
            self._u32.PostMessageW(self._hwnd, WM_APP + 1, 0, 0)

    # -- the bar's own thread
    def _run(self) -> None:
        u32, g32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
        self._u32, self._g32 = u32, g32
        for name, args, res in [
            ("DefWindowProcW", [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], ctypes.c_ssize_t),
            ("CreateWindowExW", [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HANDLE,
                                 wintypes.HINSTANCE, ctypes.c_void_p], wintypes.HWND),
            ("UpdateLayeredWindow", [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                     ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                     wintypes.DWORD, ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD], wintypes.BOOL),
            ("ShowWindow", [wintypes.HWND, ctypes.c_int], wintypes.BOOL),
            ("SetForegroundWindow", [wintypes.HWND], wintypes.BOOL),
            ("PostMessageW", [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL),
            ("PeekMessageW", [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT],
             wintypes.BOOL),
            ("GetMessageW", [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT], wintypes.BOOL),
            ("TranslateMessage", [ctypes.c_void_p], wintypes.BOOL),
            ("DispatchMessageW", [ctypes.c_void_p], ctypes.c_ssize_t),
            ("GetDC", [wintypes.HWND], wintypes.HDC),
            ("ReleaseDC", [wintypes.HWND, wintypes.HDC], ctypes.c_int),
            ("RegisterClassExW", [ctypes.c_void_p], wintypes.ATOM),
            ("SetThreadDpiAwarenessContext", [ctypes.c_void_p], ctypes.c_void_p),
            ("GetKeyState", [ctypes.c_int], ctypes.c_short),
            ("OpenClipboard", [wintypes.HWND], wintypes.BOOL),
            ("GetClipboardData", [wintypes.UINT], wintypes.HANDLE),
            ("CloseClipboard", [], wintypes.BOOL),
        ]:
            fn = getattr(u32, name)
            fn.argtypes, fn.restype = args, res
        g32.CreateCompatibleDC.argtypes, g32.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
        g32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                         wintypes.HANDLE, wintypes.DWORD]
        g32.CreateDIBSection.restype = wintypes.HBITMAP
        g32.SelectObject.argtypes, g32.SelectObject.restype = [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ
        g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g32.DeleteDC.argtypes = [wintypes.HDC]
        k32.GetModuleHandleW.argtypes, k32.GetModuleHandleW.restype = [wintypes.LPCWSTR], wintypes.HMODULE
        k32.GlobalLock.argtypes, k32.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        self._k32 = k32
        try:
            u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        self.scale = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)
        s = self.scale
        self.font = ImageFont.truetype(str(FONT), int(29 * s))
        self.small = ImageFont.truetype(str(FONT), int(19 * s))
        self.sprite = plane_sprite(0.36 * s)
        self.screen_w = u32.GetSystemMetrics(0)
        self.screen_h = u32.GetSystemMetrics(1)

        self._proc = _WNDPROC(self._wndproc)
        hinst = k32.GetModuleHandleW(None)
        wc = _WNDCLASSEXW(cbSize=ctypes.sizeof(_WNDCLASSEXW), lpfnWndProc=self._proc, hInstance=hinst,
                          lpszClassName="LiteNeonBar")
        u32.RegisterClassExW(ctypes.byref(wc))
        self._hwnd = u32.CreateWindowExW(WS_EX, "LiteNeonBar", "Where is", WS_POPUP, 0, 0, 1, 1, None, None, hinst,
                                         None)
        self._reset()
        self._ready.set()
        msg = wintypes.MSG()
        while True:
            if self.visible:
                while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    u32.TranslateMessage(ctypes.byref(msg))
                    u32.DispatchMessageW(ctypes.byref(msg))
                self._commands()
                if self.visible:
                    self._paint()
                time.sleep(1 / 60)
            else:
                if u32.GetMessageW(ctypes.byref(msg), None, 0, 0) <= 0:
                    return
                u32.TranslateMessage(ctypes.byref(msg))
                u32.DispatchMessageW(ctypes.byref(msg))
                self._commands()

    def _reset(self) -> None:
        self.text = self.demo_text = self.given = ""
        self.msg, self.msg_kind = "", ""
        self.busy = False
        self.opened_at = time.perf_counter()
        self.launch_at = None
        self.width = MIN_W * self.scale
        self.choices = None                       # {"question", "options", "done", "box"} while asking
        self._chip_boxes: List[Tuple[float, float, float, float]] = []

    def _commands(self) -> None:
        while not self._cmds.empty():
            cmd = self._cmds.get()
            if cmd[0] in ("show", "demo"):
                self._reset()
                self.demo_text = cmd[1] if cmd[0] == "demo" else ""
                self.text = self.given = cmd[1] if cmd[0] == "show" else ""
                self.offers = [] if self.demo_text else self._offered()
                self.opens += 1
                self.visible = True
                self._paint()
                self._u32.ShowWindow(self._hwnd, 5)                  # SW_SHOW
                self._u32.SetForegroundWindow(self._hwnd)
            elif cmd[0] == "hide":
                self._do_hide()
            elif cmd[0] == "status":
                self.msg, self.msg_kind = cmd[1], cmd[2]
                self.busy = cmd[2] == "busy"
            elif cmd[0] == "launch":
                self.launch_at = time.perf_counter()
            elif cmd[0] == "choose":
                _, question, options, done, box = cmd
                self._pick(None)                          # an older question still up: it's answered "none"
                self.choices = {"question": question, "options": options, "done": done, "box": box}
                self.msg, self.msg_kind = "", ""
                # Enter already started the plane's lift-off, which hides the bar 0.3 s later and took the
                # question with it (2026-11-16): stay up until it's answered
                self.launch_at = None
                if not self.visible:                      # asked while hidden: come back to ask
                    self.visible = True
                    self._u32.ShowWindow(self._hwnd, 5)
                    self._u32.SetForegroundWindow(self._hwnd)
            elif cmd[0] == "unchoose":
                if self.choices is not None and self.choices["done"] is cmd[1]:
                    self._pick(None)

    def _offered(self) -> List[str]:
        try:
            return [q for q in self.suggest() if self.small.getlength(q) < MAX_W * self.scale * 0.8][:3]
        except Exception as e:
            logger.warning("Couldn't look up the lessons: %s", e)
            return []

    def _offering(self) -> bool:
        """Whether the questions asked before show under the bar: only until they type."""
        return bool(self.offers) and self.choices is None and not (self.text or self.busy or self.msg) and self.is_agreed()

    def _pick(self, index: Optional[int]) -> None:
        """Answers a choose(): the index picked, or None. A pick sends the plane off (the bar hides, the work
        carries on); none of them leaves it to Esc / the click elsewhere that chose it."""
        if self.choices is None:
            return
        stay = self.choices["box"].get("stay_open", False)
        self.choices["box"]["pick"] = index
        self.choices["done"].set()
        self.choices = None
        self._chip_boxes = []
        self.msg, self.msg_kind = ("Okay", "busy") if index is not None else ("", "")
        if stay and index is None:
            self.busy = False
        if index is not None and not stay:
            self.launch_at = time.perf_counter()

    def _do_hide(self) -> None:
        self.visible = False
        self._u32.ShowWindow(self._hwnd, 0)

    # -- typing
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if self.choices is not None and self.visible:             # asking which one
                if msg == WM_CHAR:
                    n = wparam - 0x30                                 # "1".."4"
                    if 1 <= n <= len(self.choices["options"]):
                        self._pick(n - 1)
                    return 0
                if msg == WM_KEYDOWN and wparam == 0x1B:              # Esc: none of them
                    self._pick(None)
                    self._do_hide()
                    return 0
                if msg == WM_LBUTTONDOWN:
                    x = ctypes.c_short(lparam & 0xFFFF).value
                    y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                    for i, (l, t, r, b) in enumerate(self._chip_boxes):
                        if l <= x <= r and t <= y <= b:
                            self._pick(i)
                            break
                    return 0
                if msg == WM_ACTIVATE and (wparam & 0xFFFF) == 0:     # clicked elsewhere: none of them
                    self._pick(None)
                    self._do_hide()
                    return 0
            if msg == WM_CHAR and self.visible:
                self._char(wparam)
                return 0
            if msg == WM_KEYDOWN and self.visible:
                if wparam == 0x1B:                                    # Esc
                    self._do_hide()
                    return 0
            if msg == WM_LBUTTONDOWN and self.visible:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                if self._offering():
                    for (l, t, r, b), question in zip(self._chip_boxes, self.offers):
                        if l <= x <= r and t <= y <= b:
                            self.text = question
                            self._submit()
                            return 0
                if y > (GLOW + PILL_H) * self.scale:                  # under the pill: not the plane
                    return 0
                if x > self._plane_x() - PLANE_W * self.scale:        # the plane: send
                    self._submit()
                return 0
            if msg == WM_ACTIVATE and (wparam & 0xFFFF) == 0 and self.visible and not self.busy \
                    and self.launch_at is None and not self.demo_text:
                self._do_hide()                                       # clicked elsewhere
                return 0
        except Exception as e:
            logger.error("Bar input failed: %s", e)
        return self._u32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _type_demo(self, now: float) -> None:
        """The next letter of a question it's typing by itself, and Enter once it's had time to be read."""
        t = now - self.opened_at - DEMO_WAIT_S
        self.text = self.demo_text[:max(0, int(t / DEMO_KEY_S))]
        if t > len(self.demo_text) * DEMO_KEY_S + DEMO_READ_S:
            self.demo_text = ""
            self._submit()

    def _char(self, code: int) -> None:
        if self.busy or self.demo_text:
            return
        if code == 0x0D:                                              # Enter
            self._submit()
        elif code == 0x08:                                            # Backspace
            self.text = self.text[:-1]
        elif code == 0x7F:                                            # Ctrl+Backspace: a word
            self.text = self.text.rstrip()
            self.text = self.text[:self.text.rfind(" ") + 1] if " " in self.text else ""
        elif code == 0x16:                                            # Ctrl+V
            self.text = (self.text + self._clipboard()).replace("\r", " ").replace("\n", " ")[:120]
        elif code >= 0x20 and len(self.text) < 120:
            self.text += chr(code)
        if code != 0x0D and self.msg_kind == "bad":
            self.msg, self.msg_kind = "", ""

    def _clipboard(self) -> str:
        if not self._u32.OpenClipboard(None):
            return ""
        try:
            handle = self._u32.GetClipboardData(13)                   # CF_UNICODETEXT
            if not handle:
                return ""
            ptr = self._k32.GlobalLock(handle)
            try:
                return ctypes.wstring_at(ptr) if ptr else ""
            finally:
                self._k32.GlobalUnlock(handle)
        finally:
            self._u32.CloseClipboard()

    def _submit(self) -> None:
        if not self.is_agreed():
            self.on_agree()
            self.msg, self.msg_kind = "", ""
            return
        text = self.text.strip()
        if not text or self.busy:
            return
        self.busy, self.said = True, ""
        self.msg, self.msg_kind = "Looking", "busy"
        x, y = self._plane_screen()
        threading.Thread(target=self.on_submit, args=(text, (x, y)), daemon=True).start()

    # -- drawing
    def _plane_x(self) -> float:
        return GLOW * self.scale + self.width - PAD * self.scale * 0.6 - PLANE_W * self.scale / 2

    def _plane_screen(self) -> Tuple[int, int]:
        return int(self.left + self._plane_x()), int(self.top + GLOW * self.scale + PILL_H * self.scale / 2)

    def _paint(self) -> None:
        s = self.scale
        now = time.perf_counter()
        if self.demo_text:
            self._type_demo(now)
        # Grows with the words (eased, so it glides)
        shown = self.text or ("press Enter to agree" if not self.is_agreed() else "how can I help?")
        text_w = self.font.getlength(shown)
        want = min(MAX_W * s, max(MIN_W * s, text_w + PAD * s * 2 + PLANE_W * s + 10 * s))
        if not self.busy and not self.msg and self.is_agreed():       # and wide enough for the hint under it
            want = max(want, min(MAX_W * s, self.small.getlength(self._hint())))
        chips = self.choices is not None or self._offering()
        if chips:                                                     # wide enough for the chips under it
            want = max(want, self._chips_width())
            if self.choices:
                want = max(want, self.small.getlength(self.choices["question"]) + 16 * s)
            if self._offering():
                self.width = max(self.width, want)                    # there at once, not growing out to them
        self.width += (want - self.width) * 0.35
        extra = CHIPS_H if chips else 0
        w, h = int(self.width + GLOW * s * 2), int((PILL_H + BELOW + extra) * s + GLOW * s * 2)
        self.left = (self.screen_w - w) // 2
        self.top = int(self.screen_h * 0.28)
        img = self._render(w, h, now, shown)
        self._blit(img, self.left, self.top)
        if self.launch_at is not None and now - self.launch_at > 0.3:
            self._do_hide()

    def _as_given(self) -> bool:
        return bool(self.given) and self.text == self.given

    def _hint(self) -> str:
        return "Press Enter to send it, or change it first" if self._as_given() else HINTS[self.opens % len(HINTS)]

    def _window(self, w: int, h: int, x: float, room: float) -> Image.Image:
        """The part of the bar a long question shows in, fading out at its start."""
        fade = 26 * self.scale
        row = Image.new("L", (w, 1), 0)
        row.putdata([int(255 * min(1.0, max(0.0, (i - x + 4 * self.scale) / fade))) if i < x + room else 0 for i in range(w)])
        return row.resize((w, h))

    def _render(self, w: int, h: int, now: float, shown: str) -> Image.Image:
        s = self.scale
        g = int(GLOW * s)
        ph = int(PILL_H * s)
        pill = (g, g, w - g, g + ph)
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        # Outer neon glow, then the dark pill with a faint rim
        glow = Image.new("RGBA", (w, h), NEON + (0,))
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle(pill, radius=ph // 2, fill=110)
        glow.putalpha(mask.filter(ImageFilter.GaussianBlur(10 * s)))
        img = Image.alpha_composite(img, glow)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(pill, radius=ph // 2, fill=(7, 6, 12, 238), outline=NEON + (90,), width=max(1, int(s)))
        # The words, in neon handwriting
        tx, ty = g + PAD * s, g + ph / 2 - self.font.size * 0.62
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        typed = bool(self.text)
        # A question longer than the bar slides along under the plane's edge, so what's being typed is always in sight
        # (judged by the bar at its widest: while it's still growing out to a shorter one, nothing slides)
        room = (MAX_W - PAD * 1.6 - PLANE_W * 1.12) * s
        slid = max(0.0, self.font.getlength(shown) + 6 * s - room)
        ImageDraw.Draw(layer).text((tx - slid, ty), shown, font=self.font,
                                   fill=INK + (255,) if typed else INK + (95,))
        if slid:
            layer.putalpha(ImageChops.multiply(layer.getchannel("A"), self._window(w, h, tx, room)))
        if typed:
            halo = Image.new("RGBA", (w, h), NEON + (0,))
            halo.putalpha(layer.getchannel("A").filter(ImageFilter.GaussianBlur(4 * s)))
            img = Image.alpha_composite(img, halo)
        img = Image.alpha_composite(img, layer)
        d = ImageDraw.Draw(img)
        # The caret, blinking gold
        end = tx - slid + (self.font.getlength(self.text) if typed else 0)
        if not self.busy and int((now - self.opened_at) * 1.9) % 2 == 0:
            d.line([(end + 2 * s, ty + 6 * s), (end + 2 * s, ty + self.font.size * 1.05)], fill=GOLD + (255,),
                   width=max(2, int(2 * s)))
        # The gold line, drawn in when the bar opens
        k = min(1.0, (now - self.opened_at) / 0.6)
        k = 1 - (1 - k) ** 3
        x0, x1 = tx - 4 * s, w - g - (PLANE_W + PAD * 0.6 + 8) * s
        uy = g + ph - 13 * s
        if k > 0:
            line = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            pts = [(x0 + (x1 - x0) * i / 24, uy + math.sin(i / 24 * math.pi * 2.2) * 1.6 * s) for i in range(25)]
            pts = pts[:max(2, int(25 * k))]
            ImageDraw.Draw(line).line(pts, fill=GOLD + (255,), width=max(3, int(3.2 * s)), joint="curve")
            lg = Image.new("RGBA", (w, h), (255, 150, 0, 0))
            lg.putalpha(line.getchannel("A").filter(ImageFilter.GaussianBlur(4 * s)))
            img = Image.alpha_composite(Image.alpha_composite(img, lg), line)
        # The plane: the send key (bobs; lifts off when found)
        px, py = self._plane_x(), g + ph / 2 + math.sin(now * 2.4) * 2 * s
        angle = -14
        if self.launch_at is not None:
            t = min(1.0, (now - self.launch_at) / 0.3)
            px, py, angle = px + 40 * s * t, py - 26 * s * t, -14 - 20 * t
        sprite = self.sprite.rotate(-angle, resample=Image.BICUBIC, expand=True)
        if self.launch_at is not None:
            sprite.putalpha(sprite.getchannel("A").point(lambda v: int(v * (1 - min(1.0, (now - self.launch_at) / 0.3)))))
        img.alpha_composite(sprite, (int(px - sprite.width / 2), int(py - sprite.height / 2)))
        # Under the pill: the hint, a status, or the first-use note, in the same hand
        d = ImageDraw.Draw(img)
        if not self.is_agreed():
            note = "I'll read what's on your screen, and may send a picture of it to Google."
            color = DIM
        elif self.choices is not None:
            note, color = self.choices["question"], NEON
        elif self.msg:
            note = self.msg + ("." * (int(now * 3) % 4) if self.busy else "")
            color = {"busy": NEON, "bad": PINK}.get(self.msg_kind, DIM)
        else:
            note, color = self._hint(), GOLD if self._as_given() else DIM
        nw = self.small.getlength(note)
        at = ((w - nw) / 2, g + ph + 10 * s)
        # A soft dark backing, so the words read over any app behind them
        back = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(back).text(at, note, font=self.small, fill=(4, 4, 8, 255), stroke_width=int(5 * s),
                                  stroke_fill=(4, 4, 8, 255))
        back.putalpha(back.getchannel("A").filter(ImageFilter.GaussianBlur(5 * s)).point(lambda v: int(v * 0.85)))
        img = Image.alpha_composite(img, back)
        ImageDraw.Draw(img).text(at, note, font=self.small, fill=color + (245,))
        if self.choices is not None or self._offering():
            img = self._render_chips(img, w, g + ph + 10 * s + self.small.size * 1.6)
        return img

    def _chip_labels(self) -> List[str]:
        return [f"{i + 1}  {o}" for i, o in enumerate(self.choices["options"])] if self.choices else list(self.offers)

    def _chips_width(self) -> float:
        s = self.scale
        labels = self._chip_labels()
        return sum(self.small.getlength(t) + CHIP_PAD * s * 2 for t in labels) + CHIP_GAP * s * (len(labels) - 1)

    def _render_chips(self, img: Image.Image, w: int, top: float) -> Image.Image:
        """The choices: dark neon-edged pills in the same hand, numbered for the keys. The first (the one picked
        last time) is edged in gold. Their boxes are kept for clicks."""
        s = self.scale
        labels = self._chip_labels()
        ch = self.small.size * 1.7
        x = (w - self._chips_width()) / 2
        boxes = []
        glow = Image.new("RGBA", img.size, NEON + (0,))
        mask = Image.new("L", img.size, 0)
        md = ImageDraw.Draw(mask)
        for t in labels:
            cw = self.small.getlength(t) + CHIP_PAD * s * 2
            boxes.append((x, top, x + cw, top + ch))
            md.rounded_rectangle((x, top, x + cw, top + ch), radius=ch / 2, fill=70)
            x += cw + CHIP_GAP * s
        glow.putalpha(mask.filter(ImageFilter.GaussianBlur(6 * s)))
        img = Image.alpha_composite(img, glow)
        d = ImageDraw.Draw(img)
        for i, (box, t) in enumerate(zip(boxes, labels)):
            edge = GOLD if i == 0 else NEON
            d.rounded_rectangle(box, radius=ch / 2, fill=(7, 6, 12, 240), outline=edge + (200,),
                                width=max(1, int(1.5 * s)))
            d.text((box[0] + CHIP_PAD * s, box[1] + ch / 2 - self.small.size * 0.62), t, font=self.small,
                   fill=INK + (250,))
        self._chip_boxes = boxes
        return img

    def _blit(self, img: Image.Image, x: int, y: int) -> None:
        u32, g32 = self._u32, self._g32
        w, h = img.size
        bmi = _BITMAPINFOHEADER(biSize=ctypes.sizeof(_BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1,
                                biBitCount=32, biCompression=0)
        screen_dc = u32.GetDC(None)
        mem_dc = g32.CreateCompatibleDC(screen_dc)
        bits = ctypes.c_void_p()
        dib = g32.CreateDIBSection(screen_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        old = g32.SelectObject(mem_dc, dib)
        try:
            data = _to_bgra_premultiplied(img)
            ctypes.memmove(bits, data, len(data))
            blend = _BLENDFUNCTION(0, 0, 255, 1)
            u32.UpdateLayeredWindow(self._hwnd, screen_dc, ctypes.byref(wintypes.POINT(x, y)),
                                    ctypes.byref(wintypes.SIZE(w, h)), mem_dc, ctypes.byref(wintypes.POINT(0, 0)),
                                    0, ctypes.byref(blend), 2)
        finally:
            g32.SelectObject(mem_dc, old)
            g32.DeleteObject(dib)
            g32.DeleteDC(mem_dc)
            u32.ReleaseDC(None, screen_dc)
