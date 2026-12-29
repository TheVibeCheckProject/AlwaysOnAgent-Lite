"""The plane writes on the screen (core/tour.py): the words appear stroke by stroke behind it, as if it held the pen.

The handwriting is a font, so nobody ever drew its strokes. They're worked out here: ink spreads through each letter from
where a hand would start it, never crossing the paper between, and so runs along the strokes and round the bends. Each
line keeps one small picture of when each spot gets its ink; a frame is then only that picture compared with the clock."""
from __future__ import annotations

import bisect
import math
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from core.lesson_frames import monitor_box
from core.overlay import FLY_S, Point, Rect, _bezier, _ease, faded, flight_path, plane_at, ring_for, ring_point
from core.plane_art import CYAN, GOLD, INK, draw_plane, draw_trail, font_for, marker, paste, wrap

MAP_PX = 30                                    # the letters' height while working out their strokes
SPREAD = 9                                     # how far past the ink the timing reaches there: the glow comes with it
SIZES = {"title": 128, "say": 54, "ask": 60, "small": 36}             # on a screen 1080 high
COLORS = {"title": INK, "say": INK, "ask": GOLD}
CHAR_S = {"title": 0.085, "say": 0.034, "ask": 0.045}                 # how long a letter takes to write
HOP_S, FADE_OLD_S, HINT_S = 0.30, 0.35, 0.5
STEP_S = 1 / 120                               # how finely the plane's way is worked out


# ---------------------------------------------------------------- when each spot gets its ink

def _strokes(ch: str, font) -> Tuple[Dict[Tuple[int, int], int], int]:
    """How far along the pen is at each inked spot of a letter, and how far in all. Parts that don't touch (the dot of an
    i) come one after another, the biggest first."""
    w = int(font.getlength(ch)) + 12
    img = Image.new("L", (w, font.size * 2), 0)
    ImageDraw.Draw(img).text((6, font.size // 3), ch, font=font, fill=255)
    px = img.load()
    left = {(x, y) for y in range(img.height) for x in range(w) if px[x, y] > 90}
    parts = []
    while left:
        start = min(left, key=lambda p: p[0] + 0.5 * p[1])                    # the top left, where most letters begin
        left.discard(start)
        far, edge = {start: 0}, [start]
        while edge:
            after = []
            for x, y in edge:
                for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1), (x + 1, y + 1), (x - 1, y - 1), (x + 1, y - 1), (x - 1, y + 1)):
                    if p in left:
                        left.discard(p)
                        far[p] = far[(x, y)] + 1
                        after.append(p)
            edge = after
        parts.append(far)
    out, base = {}, 0
    for far in sorted(parts, key=len, reverse=True):
        for (x, y), d in far.items():
            out[(x - 6, y)] = base + d
        base += max(far.values()) + 2
    return out, base


class Line:
    """One line of handwriting: its picture with its glow, and when each spot of it is inked (1..255)."""

    def __init__(self, text: str, style: str, size: int):
        self.text, self.style = text, style
        font = font_for(text, size)
        self.pad = pad = int(size * 0.34)
        self.width, self.height = int(font.getlength(text)), int(size * 1.12)
        box = (self.width + 2 * pad, self.height + 2 * pad)
        words = Image.new("L", box, 0)
        ImageDraw.Draw(words).text((pad, pad), text, font=font, fill=255)
        # A dark edge first (it reads over any wallpaper), then the neon, then the ink
        color, img = COLORS[style], Image.new("RGBA", box, (0, 0, 0, 0))
        for tint, blur, strength in (((3, 5, 14), size * 0.05, 1.5), (CYAN if style != "ask" else (255, 150, 0), size * 0.10, 0.75)):
            soft = Image.new("RGBA", box, tint + (0,))
            soft.putalpha(words.filter(ImageFilter.GaussianBlur(blur)).point(lambda v, k=strength: min(255, int(v * k))))
            img = Image.alpha_composite(img, soft)
        top = Image.new("RGBA", box, color + (0,))
        top.putalpha(words)
        self.img = Image.alpha_composite(img, top)
        self.alpha = self.img.getchannel("A")
        self.when, self.pen = self._plan(text, size, box, pad)
        self.seconds = max(0.4, CHAR_S[style] * len(text.replace(" ", "")))

    @staticmethod
    def _plan(text: str, size: int, box: Tuple[int, int], pad: int) -> Tuple[Image.Image, List[Point]]:
        font, k = font_for(text, MAP_PX), MAP_PX / size
        w, h = int(box[0] * k) + 2, int(box[1] * k) + 2
        spots: Dict[Tuple[int, int], float] = {}
        now = 0.0
        for i, ch in enumerate(text):
            if ch == " ":
                now += 5
                continue
            far, length = _strokes(ch, font)
            x0, y0 = pad * k + font.getlength(text[:i]), pad * k - font.size // 3
            for (x, y), d in far.items():
                p = (int(x + x0), int(y + y0))
                spots.setdefault(p, now + d)
            now += length
        whole = max(1.0, now)
        level = {p: 1 + int(254 * v / whole) for p, v in spots.items()}
        # The pen: the middle of what's being inked at each moment, evened out so the plane sways rather than shakes
        at: List[List[Tuple[int, int]]] = [[] for _ in range(256)]
        for p, v in level.items():
            at[min(255, v)].append(p)
        pen: List[Point] = []
        for ps in at:
            if ps:
                pen.append((sum(p[0] for p in ps) / len(ps) / k - pad, sum(p[1] for p in ps) / len(ps) / k - pad))
            else:
                pen.append(pen[-1] if pen else (0.0, size * 0.5))
        pen[0] = pen[1] if len(pen) > 1 else pen[0]
        # The time spreads out from the ink, for the glow round it
        edge = list(level)
        for _ in range(SPREAD):
            after = []
            for x, y in edge:
                for p in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if p not in level and 0 <= p[0] < w and 0 <= p[1] < h:
                        level[p] = level[(x, y)]
                        after.append(p)
            edge = after
        when = Image.new("L", (w, h), 255)
        when.putdata([level.get((x, y), 255) for y in range(h) for x in range(w)])
        return when.resize((int(w / k), int(h / k)), Image.BILINEAR).crop((0, 0) + box), pen

    def upto(self, k: float) -> Image.Image:
        """The line as far as the pen has got, k 0..1. The newest ink is still a little faint."""
        if k >= 1:
            return self.img
        now = k * 262
        got = self.when.point([max(0, min(255, int((now - v) * 46))) for v in range(256)])
        out = self.img.copy()
        out.putalpha(ImageChops.multiply(self.alpha, got))
        return out

    def pen_at(self, k: float) -> Point:
        i = min(255.0, max(0.0, k * 255))
        a, b = self.pen[int(i)], self.pen[min(255, int(i) + 1)]
        f = i - int(i)
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f


@lru_cache(maxsize=48)
def written(text: str, style: str, size: int) -> Line:
    return Line(text, style, size)


def balanced(text: str, font, room: float) -> List[str]:
    """Wrapped into lines of about the same length, so no word is left on a line by itself."""
    lines = wrap(text, font, room)
    while len(lines) > 1:
        room *= 0.97
        tighter = wrap(text, font, room)
        if len(tighter) > len(lines) or max(font.getlength(t) for t in tighter) > room:
            break
        lines = tighter
    return lines


# ---------------------------------------------------------------- a page of it

class WriteFrames:
    """The plane flies in and writes `words` [(text, "title" / "say" / "ask")], then flies to `rect` (if there is one),
    draws a circle round it and sits on it. With `leave` it flies there instead and is gone (into the bar). It stays until the
    next scene. hurry() finishes the writing at once."""
    total = math.inf
    fps = 60

    def __init__(self, origin: Point, words: Sequence[Tuple[str, str]], screen: Rect, scale: float = 1.0,
                 rect: Optional[Rect] = None, hint: str = "", old: Optional["WriteFrames"] = None, middle: float = 0.42,
                 home: Optional[Rect] = None, floor: Optional[int] = None, leave: Optional[Point] = None):
        home = home or monitor_box(((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2) if rect else origin) or screen
        self.region = home
        self.size = (home[2] - home[0], home[3] - home[1])
        w, h = self.size
        self.unit = u = min(h / 1080, w / 1500)
        self.scale = max(scale, u) * 1.15
        self.floor = (floor or home[3]) - home[1]                           # above the taskbar
        self.leave = (leave[0] - home[0], leave[1] - home[1]) if leave else None
        self.origin = (origin[0] - home[0], origin[1] - home[1])
        self.old = old.page() if old and old.region == self.region else None
        self.ahead, self._hurried = 0.0, False
        self.ring = None
        if rect:
            self.ring = ring_for((rect[0] - home[0], rect[1] - home[1], rect[2] - home[0], rect[3] - home[1]))
        # The words, wrapped, and where each line goes: beside the thing they're about, or in the middle
        room = w * (0.52 if rect else 0.62)
        self.lines: List[Tuple[Line, float, float]] = []
        rows = []
        for text, style in words:
            size = int(SIZES[style] * u)
            while style == "title" and size > 40 * u and font_for(text, size).getlength(text) > room:
                size = int(size * 0.92)                                     # a long name: smaller, still one line
            rows += [(written(t, style, size), i == 0 and bool(rows)) for i, t in enumerate(balanced(text, font_for(text, size), room))]
        tall = sum(r.height for r, _ in rows) + sum(22 * u for _, gap in rows if gap)
        wide = max(r.width for r, _ in rows)
        if self.ring:
            cx, cy, rx, ry = self.ring
            right = cx > w / 2                                              # the thing is on the right: words on its left
            x0 = cx - rx - 110 * u - wide if right else cx + rx + 110 * u
            y = min(max(cy - tall / 2, 60 * u), self.floor - tall - 130 * u)
        else:
            x0, y = (w - wide) / 2, h * middle - tall / 2
        x0 = min(max(x0, 50 * u), w - wide - 50 * u)
        for row, gap in rows:
            y += 22 * u if gap else 0
            self.lines.append((row, x0 + (wide - row.width) / 2, y))
            y += row.height
        self.base = Image.new("RGBA", self.size, (0, 0, 0, 0))              # the lines that are finished
        self.finished = 0
        self.hint = self._hint(hint) if hint else None
        self._plan_flight()
        self.perch = (self.way[-1][0] + home[0], self.way[-1][1] + home[1])

    # -- the plane's way through it, worked out beforehand
    def _plan_flight(self) -> None:
        u = self.unit
        off = lambda p, line: (p[0] + 0.30 * line.height + 8 * u, p[1] - 0.20 * line.height)     # the plane sits off the pen's tip
        legs: List[Tuple[float, object, Optional[float]]] = []              # how long, where at k, which way it faces
        self.starts: List[float] = []
        t, at = 0.0, self.origin
        for i, (line, x, y) in enumerate(self.lines):
            first = off((x + line.pen_at(0)[0], y + line.pen_at(0)[1]), line)
            far = math.hypot(first[0] - at[0], first[1] - at[1])
            if i == 0:
                fly = min(1.15, 0.55 + far / 1900)
                bend = (at[0] + (first[0] - at[0]) * 0.25, at[1] - 0.22 * self.size[1]), (first[0] - 0.20 * self.size[0], first[1] + 0.02 * self.size[1])
            else:
                fly = min(0.55, HOP_S + far / 4500)
                bend = (at[0] + 50 * u, at[1] - 60 * u), (first[0] - 60 * u, first[1] - 70 * u)
            legs.append((fly, lambda k, a=at, b=bend, c=first: _bezier(a, b[0], b[1], c, _ease(k)), None))
            t += fly
            self.starts.append(t)
            legs.append((line.seconds, lambda k, n=line, x=x, y=y: off((x + n.pen_at(k)[0], y + n.pen_at(k)[1]), n), -20.0))
            t += line.seconds
            at = off((x + line.pen_at(1)[0], y + line.pen_at(1)[1]), line)
        self.wrote = t
        if self.ring:
            fly = min(1.0, 0.5 + math.hypot(self.ring[0] - at[0], self.ring[1] - at[1]) / 1800)
            legs.append((fly, lambda k, a=at: plane_at(a, self.ring, k * FLY_S * 0.9999)[0], None))
            legs.append((0.8, lambda k: ring_point(self.ring, k), None))
            t += fly + 0.8
            self.loop = (t - 0.8, 0.8)
        elif self.leave:
            legs.append((0.6, lambda k, a=at, b=self.leave: _bezier(a, (a[0] + 90 * u, a[1] - 40 * u), (b[0] + 60 * u, b[1] + 90 * u), b, _ease(k)), None))
            t += 0.6
            self.loop = None
        else:
            rest = min(at[0] + 46 * u, self.size[0] - 50 * u), at[1] - 6 * u
            legs.append((0.35, lambda k, a=at, b=rest: (a[0] + (b[0] - a[0]) * _ease(k), a[1] + (b[1] - a[1]) * _ease(k)), -20.0))
            t += 0.35
            self.loop = None
        self.intro = t
        raw, face, ends, sum_ = [], [], [], 0.0
        for seconds, where, way in legs:
            sum_ += seconds
            ends.append(sum_)
        for i in range(int(t / STEP_S) + 2):
            now = min(i * STEP_S, t)
            n = min(bisect.bisect_left(ends, now), len(legs) - 1)
            seconds, where, way = legs[n]
            k = min(1.0, max(0.0, (now - (ends[n] - seconds)) / seconds))
            raw.append(where(k))
            face.append(way)
        smooth = lambda seq, r: [sum(seq[max(0, i - r):i + r + 1]) / len(seq[max(0, i - r):i + r + 1]) for i in range(len(seq))]
        xs, ys = smooth([p[0] for p in raw], 7), smooth([p[1] for p in raw], 7)
        self.way = list(zip(xs, ys))
        turn, last = [], -20.0
        for i, way in enumerate(face):
            if way is None:
                a, b = self.way[max(0, i - 1)], self.way[min(len(self.way) - 1, i + 1)]
                way = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) if math.hypot(b[0] - a[0], b[1] - a[1]) > 0.05 else last
            last += (way - last + 180) % 360 - 180                          # never the long way round
            turn.append(last)
        self.facing = smooth(turn, 8)
        if self.ring:                                                       # it comes to rest level on the circle's top
            level = round(self.facing[-1] / 360) * 360
            self.facing[-20:] = [f + (level - f) * i / 19 for i, f in enumerate(self.facing[-20:])]

    def _at(self, t: float) -> Tuple[Point, float]:
        i = min(max(0, int(t / STEP_S)), len(self.way) - 1)
        return self.way[i], self.facing[i]

    # -- the small words at the bottom
    def _hint(self, text: str) -> Tuple[Image.Image, Point]:
        size = int(SIZES["small"] * self.unit)
        font = font_for(text, size)
        w, h, pad = int(font.getlength(text)), int(size * 1.3), int(size * 0.8)
        img = Image.new("L", (w + 2 * pad, h + 2 * pad), 0)
        ImageDraw.Draw(img).text((pad, pad), text, font=font, fill=255)
        out = Image.new("RGBA", img.size, (3, 5, 14, 0))
        out.putalpha(img.filter(ImageFilter.GaussianBlur(size * 0.12)).point(lambda v: min(255, int(v * 1.6))))
        ink = Image.new("RGBA", img.size, (205, 216, 238, 0))
        ink.putalpha(img)
        return Image.alpha_composite(out, ink), ((self.size[0] - img.width) / 2, self.floor - img.height - 20 * self.unit)

    def hurry(self) -> bool:
        """Finishes the writing at once. False if it was finished already."""
        if self._hurried or self.done:
            return False
        self._hurried = True
        return True

    done = False                                                            # written, and the plane has landed

    def page(self) -> Tuple[Image.Image, Point]:
        """All its words (and its circle), to fade as the next page starts."""
        out = Image.new("RGBA", self.size, (0, 0, 0, 0))
        for line, x, y in self.lines:
            paste(out, line.img, x - line.pad, y - line.pad)
        if self.ring:
            img, (x, y) = marker(self.ring, scale=self.scale)
            paste(out, img, x, y)
        box = out.getbbox() or (0, 0, 1, 1)
        return out.crop(box), box[:2]

    def still(self, t: float) -> bool:
        return False                                                        # it hovers: something alive is waiting for them

    def render(self, t: float) -> Image.Image:
        if self._hurried and t + self.ahead < self.intro:
            self.ahead = self.intro - t
        old_t, t = t, t + self.ahead
        self.done = t >= self.intro
        # Finished lines are drawn once, onto a page that's kept
        while self.finished < len(self.lines) and t >= self.starts[self.finished] + self.lines[self.finished][0].seconds:
            line, x, y = self.lines[self.finished]
            paste(self.base, line.img, x - line.pad, y - line.pad)
            self.finished += 1
        frame = self.base.copy()
        if self.old and old_t < FADE_OLD_S:
            paste(frame, faded(self.old[0], 1 - old_t / FADE_OLD_S), *self.old[1])
        if self.finished < len(self.lines) and t > self.starts[self.finished]:
            line, x, y = self.lines[self.finished]
            paste(frame, line.upto((t - self.starts[self.finished]) / line.seconds), x - line.pad, y - line.pad)
        s = self.scale
        first = self.starts[0]
        if t < first + 0.6:                                                 # the dashes behind it as it flies in
            draw_trail(frame, flight_path(self._at, 0.0, min(t, first), (0, 0)), 1 - max(0.0, t - first) / 0.6, s)
        if self.loop:
            begin, long = self.loop
            if t > self.wrote:                                              # and from the words to the thing: these stay
                draw_trail(frame, flight_path(self._at, self.wrote, min(t, begin), (0, 0)), 0.75, s)
            if t > begin:
                img, (x, y) = self._circle(min(1.0, (t - begin) / long))
                paste(frame, img, x, y)
        if self.hint and t > self.intro + 0.4:
            img, at = self.hint
            paste(frame, faded(img, (t - self.intro - 0.4) / HINT_S), *at)
        if self.leave and t >= self.intro:
            return frame
        (x, y), facing = self._at(t)
        turn = self._at(t + 0.03)[1] - facing
        rest = t - self.intro
        if rest > 0:
            y -= 5 * s * math.sin(rest * 2.1) * min(1.0, rest)
            if self.ring:                                                   # up off the circle: not over what's in it
                y -= 20 * s * _ease(min(1.0, rest / 0.5))
            facing += 3 * math.sin(rest * 1.3) * min(1.0, rest)
        height = 0.25
        if t < first:
            height = max(height, math.sin(math.pi * t / first))
        draw_plane(frame, (x, y), facing, 0.46 * s, turn, height)
        return frame

    _whole = None

    def _circle(self, k: float):
        if k < 1:
            return marker(self.ring, k, scale=self.scale)
        self._whole = self._whole or marker(self.ring, scale=self.scale)
        return self._whole
