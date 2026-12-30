""" "help" typed in the bar: the screen dims and Lite writes out what it can do, with examples to click.

A click on one (or the arrow keys and Enter) puts it in the bar, ready to send or change: nothing happens until they press
Enter there. "Show me around" starts the tour (core/tour.py). Nothing is read or sent to show this. Windows-only."""
from __future__ import annotations

import ctypes
import logging
import math
import re
import threading
import time
from ctypes import wintypes
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter

from core.lesson_frames import monitor_all, monitor_box
from core.overlay import Point, Rect, _ease, faded
from core.plane_art import CYAN, GOLD, _rounded, draw_plane, font_for, paste
from core.tour import Veil
from core.tour_frames import written

logger = logging.getLogger("Help")

GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("Find things", ("Where's the clock?", "Find my resume", "Find the biggest videos on my computer")),
    ("Do things for you", ("Open the calculator", "Go to the desktop", "Make a folder called Recipes")),
    ("Show you how", ("How do I change my wallpaper?", "How do I print this?", "How do I make the text bigger?")),
    ("Write for you", ("Write a thank you email to my boss", "Write a 200 word story", "Type my name and address")),
)
AROUND = "Show me around"
TIP = "Wondering what something is? Rest the mouse on it, press {keys}, and ask: what's this?"
DARK = 212                                     # darker than the tour's: there may be a page full of words underneath
LINE_S, NEXT_S = 0.35, 0.06                    # how fast a line is written, and how soon after the last one starts
MOVE_S = 0.16                                  # the plane's hop to another example

_ASKING = re.compile(
    r"(?:please )?(?:help|hlep|hepl|halp|helpp|h)(?: me| please| page| menu)*|(?:i )?need (?:some )?help|can you help(?: me)?|"
    r"(?:show|open|get)(?: me)?(?: the)? help(?: page| menu)?|commands|examples|(?:show me )?(?:some )?examples|"
    r"what (?:else )?can (?:you|i|it|this) (?:do|say|ask|type|help(?: me)? with)(?: here| for me| you)?|what do (?:you|i) do(?: here| now)?|"
    r"how can you help(?: me)?|what should i (?:type|say|ask)|i(?:'m| am|m) (?:stuck|lost|confused)|"
    r"how (?:do|can) i use (?:this|it|you|lite)|how do(?:es)? (?:this|it|you) work")


def wanted(text: str) -> bool:
    """Whether that's asking what Lite can do. Only all of it: "help me print this" is something to do, and "where's the
    help button?" is on their screen."""
    said = re.sub(r"\s+", " ", re.sub(r"[^\w'\s?]", " ", (text or "").lower().replace("\u2019", "'"))).strip()
    if re.fullmatch(r"\?+", said.replace(" ", "")) and said:
        return True
    return bool(_ASKING.fullmatch(said.replace("?", "").strip()))


class HelpFrames:
    """The page. `at` is the example picked out, by number, or None; the last one is "Show me around"."""
    total = math.inf
    fps = 60

    def __init__(self, origin: Point, screen: Rect, home: Rect, floor: int, keys: str, mouse: Callable[[], Point]):
        self.region, self.size = home, (home[2] - home[0], home[3] - home[1])
        w, h = self.size[0], floor - home[1]
        self.unit = u = min(h / 1032, w / 1700)
        self.mouse, self.at, self._mouse_was = mouse, None, None
        title = written("Here's what I can do", "title", int(92 * u))
        self.lines: List[Tuple[object, float, float]] = [(title, (w - title.width) / 2, 46 * u)]
        under = written("Click one to try it.", "say", int(38 * u))
        self.lines.append((under, (w - under.width) / 2, 164 * u))
        self.boxes: List[Tuple[Rect, str]] = []
        head, item, row = int(54 * u), int(42 * u), 62 * u
        wide = [max(written(t, "say", item).width for _, ts in GROUPS[c::2] for t in ts) for c in (0, 1)]
        gap = 190 * u
        x0 = (w - sum(wide) - gap) / 2 + 20 * u
        for n, (name, examples) in enumerate(GROUPS):
            x, y = x0 + (n % 2) * (wide[0] + gap), (262 + (n // 2) * 300) * u
            self.lines.append((written(name, "ask", head), x, y))
            for i, text in enumerate(examples):
                line, top = written(text, "say", item), y + 70 * u + i * row
                self.lines.append((line, x, top))
                self._box(line, x, top, text)
        around = written(AROUND, "ask", int(46 * u))
        x, y = (w - around.width) / 2, 862 * u
        self.lines.append((around, x, y))
        self._box(around, x, y, AROUND)
        self.small = self._foot((TIP.format(keys=keys) + "      " if keys else "") + "Esc closes", w, 950 * u)
        self.intro = len(self.lines) * NEXT_S + LINE_S
        self.start = (origin[0] - home[0], origin[1] - home[1])
        self.rest = ((w + title.width) / 2 + 74 * u, 92 * u)                  # beside the title while nothing's picked out
        self._from, self._since, self._to = self.start, 0.0, self.rest
        self._page, self._moved = None, True

    def _box(self, line, x: float, y: float, text: str) -> None:
        px, py = (20 if text != AROUND else 34) * self.unit, 4 * self.unit
        self.boxes.append(((int(x - px), int(y - py), int(x + line.width + px), int(y + line.height + py)), text))

    def _foot(self, text: str, w: int, y: float) -> Tuple[Image.Image, Point]:
        size = int(29 * self.unit)
        font = font_for(text, size)
        img = Image.new("RGBA", (int(font.getlength(text)) + 8, int(size * 1.5)), (0, 0, 0, 0))
        ImageDraw.Draw(img).text((4, 0), text, font=font, fill=(190, 202, 226, 255))
        return img, ((w - img.width) / 2, y)

    def pick_at(self, point: Point) -> Optional[int]:
        """Which example is under a point of the screen."""
        x, y = point[0] - self.region[0], point[1] - self.region[1]
        return next((i for i, ((l, t, r, b), _) in enumerate(self.boxes) if l <= x <= r and t <= y <= b), None)

    def step(self, key: str) -> str:
        """The arrow keys: down and up the list, and across to the other side. Returns the example picked out."""
        last = len(self.boxes) - 1
        if self.at is None:
            self.at = 0
        elif key == "side":
            self.at = self.at if self.at == last else self.at + 3 if self.at % 6 < 3 else self.at - 3
        else:                                                               # down one side of the page, then the other
            order = [0, 1, 2, 6, 7, 8, 3, 4, 5, 9, 10, 11, last]
            self.at = order[(order.index(self.at) + (1 if key == "down" else -1)) % len(order)]
        return self.boxes[self.at][1]

    def _look(self, t: float) -> None:
        """Follows the mouse, when it's the mouse that moved, and sends the plane to what's picked out."""
        mouse = self.mouse()
        if mouse != self._mouse_was:
            if self._mouse_was is not None:
                self.at = self.pick_at(mouse)
            self._mouse_was = mouse
        l, tp, _, b = self.boxes[self.at][0] if self.at is not None else (0, 0, 0, 0)
        to = (l - 34 * self.unit, (tp + b) / 2) if self.at is not None else self.rest
        if to != self._to:
            self._from, self._since, self._to = self._plane(t), t, to

    def _plane(self, t: float) -> Point:
        long = 0.7 if self._from == self.start else MOVE_S
        k = _ease(min(1.0, (t - self._since) / long))
        (x0, y0), (x1, y1) = self._from, self._to
        lift = min(90 * self.unit, 0.18 * math.hypot(x1 - x0, y1 - y0)) * math.sin(math.pi * k)
        return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k - lift

    def still(self, t: float) -> bool:
        """Nothing is redrawn once it's all there, until something else is picked out."""
        was = (self.at, self._to)
        self._look(t)
        return was == (self.at, self._to) and t > self.intro + 0.1 and t - self._since > 0.8

    def render(self, t: float) -> Image.Image:
        self._look(t)
        if t >= self.intro and self._page is None:
            self._page = self._written(self.intro)
        frame = (self._page or self._written(t)).copy()
        if self.at is not None:
            (l, top, r, b), _ = self.boxes[self.at]
            glow = self._pill(r - l, b - top, GOLD if self.at == len(self.boxes) - 1 else CYAN)
            paste(frame, glow, l - (glow.width - (r - l)) / 2, top - (glow.height - (b - top)) / 2)
            line, x, y = next(n for n in self.lines if n[0].text == self.boxes[self.at][1])
            if t >= self.intro:                                             # the words again, over the light
                paste(frame, line.img, x - line.pad, y - line.pad)
        draw_plane(frame, self._plane(t), 0.0 if self.at is not None else -14, 0.36 * max(1.0, self.unit), height=0.2)
        return frame

    def _written(self, t: float) -> Image.Image:
        frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
        for i, (line, x, y) in enumerate(self.lines):
            k = (t - i * NEXT_S) / LINE_S
            if k > 0:
                paste(frame, line.upto(k), x - line.pad, y - line.pad)
        (l, top, r, b), _ = self.boxes[-1]                                   # a button, and it looks like one
        k, pill = (t - self.intro + LINE_S) / LINE_S, self._pill(r - l, b - top, GOLD, 0.45)
        if k > 0:
            under = Image.new("RGBA", self.size, (0, 0, 0, 0))
            paste(under, faded(pill, k), l - (pill.width - (r - l)) / 2, top - (pill.height - (b - top)) / 2)
            frame = Image.alpha_composite(under, frame)
        img, at = self.small
        paste(frame, faded(img, (t - self.intro + 0.3) / 0.3), *at)
        return frame

    def _pill(self, w: int, h: int, edge, lit: float = 1.0) -> Image.Image:
        """The lit pill round the example picked out; round "Show me around" always, fainter."""
        room = int(18 * self.unit)
        size = (w + 2 * room, h + 2 * room)
        box = (room, room, room + w, room + h)
        shape = _rounded(size, box, h / 2)
        out = Image.new("RGBA", size, edge + (0,))
        out.putalpha(shape.filter(ImageFilter.GaussianBlur(room / 2.4)).point(lambda v: int(v * 0.5 * lit)))
        fill = Image.new("RGBA", size, (10, 30, 46, 0))
        fill.putalpha(shape.point(lambda v: int(v * 0.92)))
        out = Image.alpha_composite(out, fill)
        ImageDraw.Draw(out).rounded_rectangle(box, radius=h / 2, outline=edge + (int(230 * lit),), width=max(2, int(2 * self.unit)))
        return out


def _mouse() -> Point:
    p = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


KEYS = {0x1B: "end", 0x0D: "pick", 0x20: "pick", 0x26: "up", 0x28: "down", 0x09: "down", 0x25: "side", 0x27: "side"}


class Help:
    """show() from anywhere; `ui` is the PointMeUI (its overlay and bar, and the tour)."""

    def __init__(self, ui, veil=Veil, mouse: Callable[[], Point] = _mouse):
        self.ui, self._veil_kind, self._mouse = ui, veil, mouse
        self.open = False
        self._veil = self._page = None
        self._lock = threading.Lock()

    def show(self, plane_xy: Point, keys: str = "") -> None:
        with self._lock:
            if self.open:
                return
            self.open = True
        try:
            u32 = ctypes.windll.user32
            middle = (u32.GetSystemMetrics(0) // 2, u32.GetSystemMetrics(1) // 2)
            home = monitor_all(middle) or (0, 0, 1920, 1080)
            floor = (monitor_box(middle) or home)[3]
            self.ui.bar.launch()
            self._veil = self._veil_kind(self._did, dark=DARK, keys=KEYS)
            self._veil.show()

            def make(screen, scale):
                self._page = HelpFrames(plane_xy, screen, home, floor, keys, self._mouse)
                return self._page
            self.ui.overlay.scene(make)
            self._veil.say("Here's what I can do. Arrow keys choose, Enter tries one, Esc closes. "
                           + ". ".join(f"{name}: {', '.join(examples)}" for name, examples in GROUPS))
        except Exception as e:
            logger.exception("The help page couldn't be shown: %s", e)
            self.close()

    def close(self) -> None:
        with self._lock:
            if not self.open:
                return
            self.open = False
        if self._veil:
            self._veil.lift(at_once=True)
        self.ui.overlay.clear()
        self._veil = self._page = None

    def _did(self, what: str) -> None:
        """Called by the dark sheet, in its own thread: it mustn't be kept waiting."""
        page = self._page
        if what == "end":
            return self._leave("")
        if page is None:                                                    # still being drawn
            return
        if what in ("up", "down", "side"):
            return self._veil.say(page.step(what))
        n = page.pick_at(self._mouse()) if what == "next" else page.at
        if n is not None:
            self._leave(page.boxes[n][1])
        elif what == "next":                                                # a click beside it all puts it away
            self._leave("")

    def _leave(self, text: str) -> None:
        self.close()
        threading.Thread(target=self._after, args=(text,), name="help-after", daemon=True).start()

    def _after(self, text: str) -> None:
        time.sleep(0.12)                                                    # the sheet is gone before the screen is read
        self.ui.back_in_front()
        if text == AROUND:
            self.ui.tour.start()
        elif text:
            self.ui.open_bar(text)
