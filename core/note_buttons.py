"""The buttons under a lesson's note: hear it again, "I don't see it", "Go back" and "That's not right". For when a step
goes wrong and the person doesn't know another way to ask.

The note itself is only a picture that clicks go through (core/overlay.py), so the buttons are a small window of their
own, laid just under it. What a click means is up to the lesson (core/teach.py), which asks hit() about every click it
sees; the window is here to be seen, light up, and keep the click from landing on what's behind it."""
from __future__ import annotations

import logging
import threading
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw

from core.plane_art import CYAN, GOLD, INK, NIGHT, _rounded, font_for
from core.plane_button import WM_CLOSE, WM_DESTROY, WM_MOUSEACTIVATE, WM_MOUSELEAVE, WM_MOUSEMOVE, WM_SETCURSOR, SmallWindow

logger = logging.getLogger("NoteButtons")

SAYS = {"again": "", "lost": "I don't see it", "back": "Go back", "wrong": "That's not right", "retry": "Try another way",
        "tell": "Tell the maker"}
HIGH, LETTERS, SIDE, GAP = 44, 23, 17, 9       # at 100% scaling: tall enough for an unsteady hand
WM_SHOW = 0x8001                               # our own message: show what was asked for last, or nothing


def _speaker(img: Image.Image, box: Tuple[float, float, float, float], color, s: float) -> None:
    """A loudspeaker with two waves, drawn big and shrunk so its lines are smooth."""
    k, side = 4, int(26 * s)
    big = Image.new("RGBA", (side * k, side * k), (0, 0, 0, 0))
    d, u = ImageDraw.Draw(big), side * k / 26
    d.polygon([(x * u, y * u) for x, y in ((2, 9), (7, 9), (13, 3.5), (13, 22.5), (7, 17), (2, 17))], fill=color + (255,))
    for r in (5, 9):
        d.arc([(13 - r) * u, (13 - r) * u, (13 + r) * u, (13 + r) * u], -48, 48, fill=color + (255,), width=round(2.2 * u))
    small = big.resize((side, side), Image.LANCZOS)
    img.alpha_composite(small, (int((box[0] + box[2] - side) / 2), int((box[1] + box[3] - side) / 2)))


def layout(which: Sequence[str], scale: float) -> Tuple[Dict[str, Tuple[int, int, int, int]], Tuple[int, int]]:
    """Where each button is in the row, and the row's size."""
    font, x, boxes = font_for("abc", int(LETTERS * scale)), 1, {}
    high = int(HIGH * scale)
    for name in which:
        wide = high if name == "again" else int(font.getlength(SAYS[name]) + 2 * SIDE * scale)
        boxes[name] = (x, 1, x + wide, 1 + high)
        x += wide + int(GAP * scale)
    return boxes, (int(x - GAP * scale) + 1 if boxes else 0, high + 2)


def draw(which: Sequence[str], scale: float, lit: str = "") -> Image.Image:
    """The row of buttons, with the one under the mouse in gold."""
    boxes, size = layout(which, scale)
    img, font = Image.new("RGBA", size, (0, 0, 0, 0)), font_for("abc", int(LETTERS * scale))
    for name, box in boxes.items():
        color, rim = (GOLD, 2.4 * scale) if name == lit else (CYAN, 1.5 * scale)
        radius = (box[3] - box[1]) / 2
        inner = (box[0] + rim, box[1] + rim, box[2] - rim, box[3] - rim)
        for fill, mask, strength in ((color, _rounded(size, box, radius), 1.0 if name == lit else 0.6),
                                     (NIGHT, _rounded(size, inner, radius - rim), 0.97)):
            layer = Image.new("RGBA", size, fill + (0,))
            layer.putalpha(mask.point(lambda v, a=strength: int(v * a)))
            img = Image.alpha_composite(img, layer)
        ink = GOLD if name == lit else INK
        if name == "again":
            _speaker(img, box, ink, scale)
        else:
            ImageDraw.Draw(img).text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2), SAYS[name], font=font, fill=ink + (255,),
                                     anchor="mm")
    return img


class NoteButtons(SmallWindow):
    def __init__(self):
        self._want: Optional[Tuple[Tuple[int, int], Tuple[str, ...], float]] = None       # where, which, at what size
        self._lit, self._shown, self._made = "", None, threading.Event()
        self._lock = threading.Lock()

    # -- from any thread
    def show(self, at: Tuple[float, float], which: Sequence[str], scale: float) -> None:
        with self._lock:
            if self._hwnd is None:
                self._made.clear()
                threading.Thread(target=self._run, name="note-buttons", daemon=True).start()
                self._made.wait(3)
        self._ask((int(at[0]), int(at[1])), tuple(which), scale)

    def hide(self) -> None:
        self._want = None
        if self._hwnd:
            self._u32.PostMessageW(self._hwnd, WM_SHOW, 0, 0)

    def _ask(self, at, which, scale) -> None:
        self._want = (at, which, scale) if self._hwnd else None   # no window, no buttons: a click there is just a click
        if self._hwnd:
            self._u32.PostMessageW(self._hwnd, WM_SHOW, 0, 0)

    def hit(self, point: Tuple[int, int]) -> str:
        """The button at a spot on the screen, or "". The gaps between them count as the nearest: a click there would
        otherwise be "not that one"."""
        want = self._want
        if want is None:
            return ""
        (l, t), which, scale = want
        boxes, (w, h) = layout(which, scale)
        x, y = point[0] - l, point[1] - t
        if not (0 <= x < w and 0 <= y < h):
            return ""
        return min(boxes, key=lambda n: max(boxes[n][0] - x, x - boxes[n][2], 0))

    @property
    def window(self):
        """Its window while it shows: the overlay keeps itself just below it."""
        return self._hwnd if self._want is not None else None

    # -- the window's own thread
    def _run(self) -> None:
        try:
            self._dlls()
            self._open("LiteNoteButtons", "")
        except Exception as e:
            logger.error("The note's buttons couldn't start: %s", e)
            return
        finally:
            self._made.set()
        self._pump()

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_MOUSEACTIVATE:
                return 3                                          # MA_NOACTIVATE
            if msg == WM_SHOW:
                want, self._lit = self._want, ""
                if want is None:
                    self._u32.ShowWindow(hwnd, 0)
                else:
                    self.at = want[0]
                    self._draw(draw(want[1], want[2]))
                    self._u32.ShowWindow(hwnd, 4)                 # SW_SHOWNOACTIVATE
                    self._u32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x13)
                self._shown = want
                return 0
            if msg == WM_SETCURSOR:
                self._u32.SetCursor(self._hand)
                return 1
            if msg in (WM_MOUSEMOVE, WM_MOUSELEAVE) and self._shown:
                lit = self.hit(self._mouse()) if msg == WM_MOUSEMOVE else ""
                if lit != self._lit:
                    self._lit = lit
                    self._draw(draw(self._shown[1], self._shown[2], lit))
                    if lit:
                        self._track()
                return 0
            if msg == WM_CLOSE:
                self._u32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self._hwnd = None
                self._u32.PostQuitMessage(0)
                return 0
        except Exception as e:
            logger.error("The note's buttons tripped: %s", e)
        return self._u32.DefWindowProcW(hwnd, msg, wparam, lparam)


def for_step(first: bool, voice: bool) -> List[str]:
    """The buttons a step has: nothing to go back to on the first one, and no loudspeaker without a voice."""
    return (["again"] if voice else []) + ["lost"] + ([] if first else ["back"]) + ["wrong"]
