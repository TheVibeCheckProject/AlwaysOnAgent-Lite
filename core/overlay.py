"""The plane flies out of the chat bar and circles something on the real screen ("Where is…?").

A native Windows layered window: Lite paints each frame as a picture with transparency (Pillow) and Windows shows it
over everything. Clicks pass straight through to the app below, and it never takes focus. (pywebview's transparent
window came out solid grey on Windows in the 2026-11-11 spike, so this doesn't use the web page.)

The animation: the plane flies from the bar to the target, loops once around it drawing a glowing gold ring, rests
on the ring, then everything fades. Asked about several things, it circles each in turn (in the order asked) and
every ring stays lit until they fade together. About 5 seconds for one; a new ask cancels the one showing.
"""
from __future__ import annotations

import ctypes
import logging
import math
import queue
import threading
import time
from ctypes import wintypes
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from core import plane_art
from core.plane_art import CYAN, GOLD, draw_plane, draw_trail, marker, paste

logger = logging.getLogger("Overlay")

Point = Tuple[float, float]
Rect = Tuple[int, int, int, int]

FLY_S, LOOP_S, HOLD_S, FADE_S = 0.9, 1.1, 3.2, 0.6
TOTAL_S = FLY_S + LOOP_S + HOLD_S + FADE_S          # for one target
MAX_TARGETS = 4
MARGIN = 90                               # room around the path for the glow and the plane

# The magnifying lens (setup's guide, core/setup_guide.py): a close-up of the button beside it
LENS_R = 92                               # radius, in pixels, at the smallest
LENS_R_MAX = 150                          # and the largest (a wide button gets a bigger lens, not a smaller close-up)
LENS_ZOOM = 2.2                           # how much closer it shows the button, at most
LENS_ZOOM_MIN = 1.4                       # and at least: a very wide button shows its middle, still enlarged
LENS_GAP = 40                             # between the ring and the lens
LENS_APPEAR_S = 0.45
HANDLE_LEN = 58


# ---------------------------------------------------------------- geometry (pure: tested in tests/test_point_me.py)

def ring_for(rect: Rect) -> Tuple[float, float, float, float]:
    """The ellipse around a target: centre and radii, a little bigger than it, never tiny."""
    l, t, r, b = rect
    cx, cy = (l + r) / 2, (t + b) / 2
    rx = max((r - l) / 2 * 1.25 + 14, 30)
    ry = max((b - t) / 2 * 1.35 + 12, 24)
    return cx, cy, rx, ry


def ring_point(ring, turn: float) -> Point:
    """A point on the ring; turn 0 = the top, going clockwise."""
    cx, cy, rx, ry = ring
    a = -math.pi / 2 + turn * 2 * math.pi
    return cx + rx * math.cos(a), cy + ry * math.sin(a)


def beside(panel: Rect, rect: Optional[Rect], screen: Optional[Rect] = None) -> Tuple[Point, float]:
    """Just outside a panel, level with rect, and the heading that points in at it: on the side with more room."""
    y = (rect[1] + rect[3]) / 2 if rect else (panel[1] + panel[3]) / 2
    left, right = (screen[0], screen[2]) if screen else (0, _screen_width())
    if right - panel[2] >= panel[0] - left:
        return (panel[2] + 34, y), 180.0
    return (panel[0] - 34, y), 0.0


def _screen_width() -> int:
    return ctypes.windll.user32.GetSystemMetrics(0)


def _bezier(p0, p1, p2, p3, t):
    u = 1 - t
    return (u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1])


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def plane_at(origin: Point, ring, t: float, lift: Point = (170, -50)) -> Tuple[Point, float]:
    """Where the plane is at time t (seconds) on one leg (fly to the ring, loop it, rest) and its heading (degrees,
    0 = right). `lift` is the first pull of the flight: forward off the send key, or up off the last ring."""
    entry = ring_point(ring, 0.0)
    if t < FLY_S:
        k = _ease(t / FLY_S)
        c1 = (origin[0] + lift[0], origin[1] + lift[1])
        c2 = (entry[0] - ring[2] - 140, entry[1] - 40)
        p = _bezier(origin, c1, c2, entry, k)
        q = _bezier(origin, c1, c2, entry, min(1, k + 0.02))
    elif t < FLY_S + LOOP_S:
        k = (t - FLY_S) / LOOP_S
        p, q = ring_point(ring, k), ring_point(ring, k + 0.01)
    else:                                                     # resting on the top of the ring
        p, q = entry, ring_point(ring, 0.01)
    heading = math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))
    return p, heading


def tour_at(origin: Point, rings, t: float) -> Tuple[Point, float]:
    """The plane on a tour of several rings: leg i flies from the last ring's top (or the send key) to ring i."""
    leg = FLY_S + LOOP_S
    i = min(int(t // leg), len(rings) - 1)
    start = origin if i == 0 else ring_point(rings[i - 1], 0.0)
    return plane_at(start, rings[i], t - i * leg, (170, -50) if i == 0 else (0, -150))


def tour_length(n: int) -> float:
    return n * (FLY_S + LOOP_S) + HOLD_S + FADE_S


def region_for(origin: Point, ring, screen: Rect) -> Rect:
    """The part of the screen the animation needs (smaller window = faster frames), inside the screen."""
    cx, cy, rx, ry = ring
    xs = [origin[0], origin[0] + 170, cx - rx - 140, cx + rx]
    ys = [origin[1], origin[1] - 50, cy - ry - 40, cy + ry]
    l = max(screen[0], int(min(xs)) - MARGIN)
    t = max(screen[1], int(min(ys)) - MARGIN)
    r = min(screen[2], int(max(xs)) + MARGIN)
    b = min(screen[3], int(max(ys)) + MARGIN)
    return l, t, max(r, l + 1), max(b, t + 1)


def lens_size(rect: Rect, pad: int = 26) -> Tuple[int, float]:
    """The lens's radius and how much it enlarges, for this button: big enough to show the whole button about twice
    its size, up to LENS_R_MAX; past that, the middle of the button, still at least LENS_ZOOM_MIN times."""
    side = max(rect[2] - rect[0], rect[3] - rect[1]) + pad
    r = max(LENS_R, int(side * LENS_ZOOM / (2 * 0.9)))
    if r <= LENS_R_MAX:
        return r, LENS_ZOOM
    return LENS_R_MAX, max(LENS_ZOOM_MIN, 2 * LENS_R_MAX * 0.9 / side)


def lens_place(rect: Rect, screen: Rect, r: Optional[int] = None, gap: int = LENS_GAP,
               bottom_room: int = 70) -> Point:
    """Where the lens goes: beside the target and clear of its ring, inside the screen (above the taskbar). Below
    and to the right first, as a reader's eye moves; then the other corners; then straight below or above."""
    r = r or lens_size(rect)[0]
    cx, cy, rx, ry = ring_for(rect)
    d = r * 0.72                                              # the diagonal offset that keeps the lens off the ring
    cands = [(cx + rx + gap + d, cy + ry + gap + d), (cx - rx - gap - d, cy + ry + gap + d),
             (cx + rx + gap + d, cy - ry - gap - d), (cx - rx - gap - d, cy - ry - gap - d),
             (cx, cy + ry + gap + r), (cx, cy - ry - gap - r)]
    lo_x, hi_x = screen[0] + r + 10, screen[2] - r - 10
    lo_y, hi_y = screen[1] + r + 10, screen[3] - r - bottom_room
    for x, y in cands:
        if lo_x <= x <= hi_x and lo_y <= y <= hi_y:
            return x, y
    x, y = cands[0]
    return min(max(x, lo_x), hi_x), min(max(y, lo_y), hi_y)


def lens_crop(rect: Rect) -> Tuple[Rect, float]:
    """The part of the screen the lens shows (a square centred on the target) and how much it's enlarged."""
    l, t, rr, b = rect
    r, zoom = lens_size(rect)
    side = 2 * r / zoom
    cx, cy = (l + rr) / 2, (t + b) / 2
    return (int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2)), zoom


# ---------------------------------------------------------------- drawing

def _turn(a: float, b: float) -> float:
    """How far a heading swings from a to b, the short way round (degrees)."""
    return (b - a + 180) % 360 - 180


def flight_path(at: Callable[[float], Tuple[Point, float]], since: float, now: float, offset: Point) -> List[Point]:
    """Where the plane has been between two moments, for its trail: worked out from the flight itself, so the dashes
    are the same however fast this computer draws."""
    n = max(1, int((now - since) * 60))
    pts = (at(since + (now - since) * i / n)[0] for i in range(n + 1))
    return [(x - offset[0], y - offset[1]) for x, y in pts]


def faded(img: Image.Image, k: float) -> Image.Image:
    if k < 1:
        img = img.copy()
        img.putalpha(img.getchannel("A").point(lambda v: int(v * max(0.0, k))))
    return img


class Frames:
    """Renders the animation frame by frame for one ask: one target, or a tour of several."""

    def __init__(self, origin: Point, targets, screen: Rect, scale: float = 1.0):
        if targets and isinstance(targets[0], (int, float)):
            targets = [targets]                               # one rect
        targets = list(targets)[:MAX_TARGETS]
        self.origin, self.scale = origin, scale
        self.rings = [ring_for(t) for t in targets]
        self.intro = len(self.rings) * (FLY_S + LOOP_S)       # until the plane comes to rest
        self.total = tour_length(len(self.rings))
        boxes = [region_for(origin if i == 0 else ring_point(self.rings[i - 1], 0.0), r, screen)
                 for i, r in enumerate(self.rings)]
        self.region = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                       max(b[2] for b in boxes), max(b[3] for b in boxes))
        l, t, r, b = self.region
        self.size = (r - l, b - t)
        self.drawn: dict = {}                                 # rings the marker has finished, by number

    def _at(self, t: float) -> Tuple[Point, float]:
        return tour_at(self.origin, self.rings, t)

    def _ring(self, i: int, k: float):
        if k < 1:
            return marker(self.rings[i], k, scale=self.scale)
        if i not in self.drawn:
            self.drawn[i] = marker(self.rings[i], scale=self.scale)
        return self.drawn[i]

    def render(self, t: float) -> Image.Image:
        l, top, _, _ = self.region
        frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
        leg = FLY_S + LOOP_S
        (px, py), heading = self._at(t)
        turn = height = 0.0
        if t < self.intro:
            start = int(t // leg) * leg
            flown = min(1.0, (t - start) / FLY_S)
            looped = max(0.0, (t - start - FLY_S) / LOOP_S)
            # The trail stays while the plane flies in, then fades while it draws the circle
            draw_trail(frame, flight_path(self._at, start, min(t, start + FLY_S), (l, top)), 1 - looped, self.scale)
            turn = _turn(heading, self._at(min(t + 0.03, start + leg - 0.001))[1])
            height = math.sin(math.pi * flown)
        # Each ring: drawn as the plane loops it, then it stays
        for i in range(len(self.rings)):
            if t >= i * leg + FLY_S:
                img, (x, y) = self._ring(i, min(1.0, (t - i * leg - FLY_S) / LOOP_S))
                paste(frame, img, x - l, y - top)
        draw_plane(frame, (px - l, py - top), heading, 0.3 * self.scale, turn, height)
        end = self.total - FADE_S                             # the fade at the end: every ring together
        return faded(frame, 1 - (t - end) / FADE_S) if t > end else frame


def _lens_sprite(close_up: Image.Image, r: int, away: Point, label: str) -> Tuple[Image.Image, Point]:
    """The magnifying glass, drawn once: the close-up in a round gold rim with a cyan inner line and a glint, a
    handle pointing away from the target, and a word under it in the bar's handwriting. Returns the picture and where
    the lens's centre is in it."""
    size = 2 * r + 2 * HANDLE_LEN + 120
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    c = size / 2
    # The handle, behind the rim
    ax, ay = away
    n = math.hypot(ax, ay) or 1
    ux, uy = ax / n, ay / n
    hs = (c + ux * (r - 2), c + uy * (r - 2))
    he = (c + ux * (r + HANDLE_LEN), c + uy * (r + HANDLE_LEN))
    hd = ImageDraw.Draw(img)
    hd.line([hs, he], fill=(120, 80, 0, 255), width=18)
    hd.line([hs, he], fill=GOLD + (255,), width=12)
    hd.ellipse((he[0] - 9, he[1] - 9, he[0] + 9, he[1] + 9), fill=GOLD + (255,))
    # The close-up, round
    shot = close_up.convert("RGBA").resize((2 * r, 2 * r), Image.LANCZOS)
    mask = Image.new("L", (2 * r, 2 * r), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 2 * r - 1, 2 * r - 1), fill=255)
    img.paste(shot, (int(c - r), int(c - r)), mask)
    # The rim with its glow, the inner cyan line, and a glint of glass
    rim = Image.new("RGBA", img.size, (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    rd.ellipse((c - r - 3, c - r - 3, c + r + 3, c + r + 3), outline=GOLD + (255,), width=7)
    glow = Image.new("RGBA", img.size, (255, 170, 0, 0))
    glow.putalpha(rim.getchannel("A").filter(ImageFilter.GaussianBlur(10)))
    img = Image.alpha_composite(Image.alpha_composite(img, glow), rim)
    d = ImageDraw.Draw(img)
    d.ellipse((c - r + 4, c - r + 4, c + r - 4, c + r - 4), outline=CYAN + (170,), width=2)
    d.arc((c - r + 16, c - r + 16, c + r - 16, c + r - 16), 200, 250, fill=(255, 255, 255, 120), width=5)
    # The word, under the lens unless the handle is there
    if label:
        font = plane_art.font_for(label, 30)
        tw = d.textlength(label, font=font)
        ty = c + r + 14 if uy < 0.5 else c - r - 50
        d.text((c - tw / 2 + 2, ty + 2), label, font=font, fill=(10, 12, 24, 200))
        d.text((c - tw / 2, ty), label, font=font, fill=GOLD + (255,))
    return img, (c, c)


class GuideFrames:
    """Setup's guide (core/setup_guide.py): the plane flies to a button and loops it like a "where is", then a
    magnifying lens grows beside it, showing the button up close with a word under it. It stays (the ring breathing
    softly) until the guide moves on: a newer job replaces it."""

    def __init__(self, origin: Point, rect: Rect, close_up: Image.Image, screen: Rect, label: str = "Click here",
                 scale: float = 1.0):
        self.origin = origin
        self.ring = ring_for(rect)
        self.total = math.inf                                 # until the guide moves on
        self.r = lens_size(rect)[0]
        self.lens_at = lens_place(rect, screen, self.r)
        lx, ly = self.lens_at
        cx, cy = self.ring[0], self.ring[1]
        self.sprite_full, self.anchor = _lens_sprite(close_up, self.r, (lx - cx, ly - cy), label)
        half = self.sprite_full.width / 2
        box = region_for(origin, self.ring, screen)
        self.region = (max(screen[0], min(box[0], int(lx - half))), max(screen[1], min(box[1], int(ly - half))),
                       min(screen[2], max(box[2], int(lx + half))), min(screen[3], max(box[3], int(ly + half))))
        l, t, r, b = self.region
        self.size = (r - l, b - t)
        self.scale = scale
        self.ring_img, self.ring_at = marker(self.ring, scale=scale)
        self.intro = FLY_S + LOOP_S
        self._still: Optional[Image.Image] = None            # the cone and the lens once they've finished growing

    @property
    def fps(self) -> int:
        return 60 if self._still is None else 30

    def _cone(self, alpha: float) -> Image.Image:
        """A soft beam from the ring to the lens, so the lens reads as this button, up close."""
        l, top, _, _ = self.region
        cx, cy, rx, ry = self.ring
        lx, ly = self.lens_at
        dx, dy = lx - cx, ly - cy
        n = math.hypot(dx, dy) or 1
        px, py = -dy / n, dx / n                              # across the beam
        w0 = min(rx, ry) * 0.9
        r = self.r * 0.95
        pts = [(cx + px * w0 - l, cy + py * w0 - top), (lx + px * r - l, ly + py * r - top),
               (lx - px * r - l, ly - py * r - top), (cx - px * w0 - l, cy - py * w0 - top)]
        layer = Image.new("RGBA", self.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.polygon(pts, fill=CYAN + (int(38 * alpha),))
        d.line([pts[0], pts[1]], fill=CYAN + (int(110 * alpha),), width=2)
        d.line([pts[3], pts[2]], fill=CYAN + (int(110 * alpha),), width=2)
        return layer

    def _lens(self, k: float) -> Tuple[Image.Image, Tuple[int, int]]:
        """The lens at growth k (0..1): smaller and fainter at first."""
        s = 0.6 + 0.4 * k
        sp = self.sprite_full
        if s < 0.999:
            sp = sp.resize((max(1, int(sp.width * s)), max(1, int(sp.height * s))), Image.BICUBIC)
        if k < 0.999:
            sp = sp.copy()
            sp.putalpha(sp.getchannel("A").point(lambda v: int(v * k)))
        l, top, _, _ = self.region
        return sp, (int(self.lens_at[0] - l - sp.width / 2), int(self.lens_at[1] - top - sp.height / 2))

    def render(self, t: float) -> Image.Image:
        l, top, _, _ = self.region
        grow = min(1.0, max(0.0, (t - self.intro) / LENS_APPEAR_S))
        if self._still is not None:
            frame = self._still.copy()
        else:
            frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
            if grow > 0:
                k = _ease(grow)
                frame.alpha_composite(self._cone(k))
                sp, at = self._lens(k)
                frame.alpha_composite(sp, at)
                if grow >= 1:
                    self._still = frame.copy()
        # The ring: drawn along the loop, then lit, breathing softly while it waits
        turn = height = 0.0
        if t < self.intro:
            at = lambda moment: plane_at(self.origin, self.ring, moment)
            (px, py), heading = at(t)
            looped = max(0.0, (t - FLY_S) / LOOP_S)
            draw_trail(frame, flight_path(at, 0.0, min(t, FLY_S), (l, top)), 1 - looped, self.scale)
            if looped:
                img, (x, y) = marker(self.ring, looped, scale=self.scale)
                paste(frame, img, x - l, y - top)
            turn = _turn(heading, at(min(t + 0.03, self.intro - 0.001))[1])
            height = math.sin(math.pi * min(1.0, t / FLY_S))
        else:                                                 # resting on top of the ring, bobbing a little
            breath = 0.72 + 0.28 * (0.5 + 0.5 * math.cos((t - self.intro) * 2.4))
            paste(frame, faded(self.ring_img, breath), self.ring_at[0] - l, self.ring_at[1] - top)
            px, py = ring_point(self.ring, 0.0)
            py -= 4 + 3 * math.sin((t - self.intro) * 2.0)
            heading = 0.0
        draw_plane(frame, (px - l, py - top), heading, 0.3 * self.scale, turn, height)
        return frame


class MoveFrames:
    """The plane flies to a point and rests there, with no ring. For fill_form: the user sees where the mouse is going, but no circle is drawn around each box."""

    def __init__(self, origin: Point, point: Point, screen: Rect, scale: float = 1.0):
        self.origin = origin
        self.point = point
        self.scale = scale
        self.intro = FLY_S
        self.total = FLY_S + HOLD_S
        xs = [origin[0], origin[0] + 170, point[0]]
        ys = [origin[1], origin[1] - 50, point[1]]
        l = max(screen[0], int(min(xs)) - MARGIN)
        t = max(screen[1], int(min(ys)) - MARGIN)
        r = min(screen[2], int(max(xs)) + MARGIN)
        b = min(screen[3], int(max(ys)) + MARGIN)
        self.region = (l, t, max(r, l + 1), max(b, t + 1))
        l2, t2, r2, b2 = self.region
        self.size = (r2 - l2, b2 - t2)

    def render(self, t: float) -> Image.Image:
        l, top, _, _ = self.region
        frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
        if t < FLY_S:
            k = _ease(t / FLY_S)
            c1 = (self.origin[0] + 170, self.origin[1] - 50)
            c2 = (self.point[0] - 140, self.point[1] - 40)
            p = _bezier(self.origin, c1, c2, self.point, k)
            q = _bezier(self.origin, c1, c2, self.point, min(1, k + 0.02))
        else:
            p = self.point
            q = (self.point[0] + 1, self.point[1])
        heading = math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))
        draw_plane(frame, (p[0] - l, p[1] - top), heading, 0.3 * self.scale,
                   height=math.sin(math.pi * min(1.0, t / FLY_S)))
        end = self.total - FADE_S
        return faded(frame, 1 - (t - end) / FADE_S) if t > end else frame


# ---------------------------------------------------------------- the window (Win32)

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte), ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte)]


_WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", _WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HANDLE), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HANDLE)]


WS_POPUP = 0x80000000
WS_EX = 0x80000 | 0x20 | 0x8 | 0x80 | 0x08000000   # LAYERED | TRANSPARENT (clicks pass) | TOPMOST | TOOLWINDOW | NOACTIVATE
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4


def _to_bgra_premultiplied(img: Image.Image) -> bytes:
    """Windows' layered windows want blue-green-red-alpha with the colour already multiplied by the alpha."""
    r, g, b, a = img.split()
    return Image.merge("RGBA", (ImageChops.multiply(b, a), ImageChops.multiply(g, a),
                                ImageChops.multiply(r, a), a)).tobytes()


TILE = 128


def _copy_changed(img: Image.Image, bits: int, painted: set) -> set:
    """Copies a frame into the window's picture a tile at a time: only tiles with something in them now, or last time.
    A flight across a big screen is mostly empty, and converting all of it held the plane to 9 frames a second on a 4K
    screen. Returns the tiles with something in them."""
    now = set()
    for t in range(0, img.height, TILE):
        band = img.crop((0, t, img.width, min(t + TILE, img.height)))
        used = band.getbbox()
        for l in range(0, img.width, TILE):
            r = min(l + TILE, img.width)
            busy = used is not None and l < used[2] and r > used[0]
            if not busy and (l, t) not in painted:
                continue
            tile = band.crop((l, 0, r, band.height))
            if busy and tile.getbbox():
                now.add((l, t))
            elif (l, t) not in painted:
                continue
            data = _to_bgra_premultiplied(tile)
            source = ctypes.cast(ctypes.c_char_p(data), ctypes.c_void_p).value
            row = tile.width * 4
            for y in range(tile.height):
                ctypes.memmove(bits + ((t + y) * img.width + l) * 4, source + y * row, row)
    return now


def animations_on() -> bool:
    """Windows' Settings > Accessibility > Visual effects > Animation effects."""
    on = wintypes.BOOL(True)
    try:
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)     # SPI_GETCLIENTAREAANIMATION
    except Exception:
        return True
    return bool(on.value)


class Overlay:
    """One overlay thread for the app's lifetime; play() hands it an animation, a newer one cancels the last."""

    def __init__(self):
        self._jobs: "queue.Queue" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._hwnd = None
        self.buttons = None                                       # core/note_buttons.py: the ones under a lesson's note

    def _put(self, build, private: bool = False) -> None:
        """build(screen, scale) -> the scenes to show, one after another. It's called in the overlay's own thread, so
        asking for something never waits for its pictures. private: left out of screenshots while it shows."""
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="overlay", daemon=True)
            self._thread.start()
        self._jobs.put((build, private))

    def play(self, origin: Point, target) -> None:
        """target: one rect, or a list of them to visit in order."""
        self._put(lambda screen, scale: [Frames(origin, target, screen, scale)])

    def move_to(self, origin: Point, point: Point) -> None:
        """Fly the plane to a point and leave it there, with no ring. A newer move or play cancels it."""
        self._put(lambda screen, scale: [MoveFrames(origin, point, screen, scale)])

    def guide(self, origin: Point, rect: Rect, close_up: Image.Image, label: str = "Click here") -> None:
        """Setup's guide: fly to rect, loop it, and show close_up (the button, from a screenshot) in a lens beside it.
        Stays until the next guide(), play(), move_to() or clear()."""
        # Setup's guide keeps reading the screen while the lens is up, and the lens shows the button's words and can
        # sit over the next one: left out of screenshots (Windows 10 2004 and later), the reading sees the page itself.
        # Only while the guide shows, so recordings of "Where is…?" still have the plane in them.
        self._put(lambda screen, scale: [GuideFrames(origin, rect, close_up, screen, label, scale)], private=True)

    # The scenes of a lesson (core/teach.py) and an explanation (core/explain.py), drawn in core/lesson_frames.py. The
    # screen is read between steps, so they're left out of screenshots too.
    def lesson(self, origin: Point, rect: Optional[Rect], say: str, step: str = "", warn: str = "",
               close: str = "Esc stops", panel: Optional[Rect] = None,
               hint: str = "", keys=(), dim: bool = True, buttons=()) -> None:
        """Fly to rect, circle it, and leave a note beside it saying what to do. With no rect (press a key, scroll),
        just the note. panel: the Start menu or the like that rect is in, where nothing can be drawn: the plane stops
        at its edge and points in, and hint says where to look. keys: keyboard
        keys to draw on the note. dim: darken everything else. buttons: which of core/note_buttons.py's go under the
        note. Stays until the next thing."""
        from core import lesson_frames
        self._put(lambda screen, scale: lesson_frames.step_scenes(origin, rect, say, step, warn, close, screen, scale,
                                                                    panel, hint, keys, dim,
                                                                    buttons if self.buttons is not None else ()),
                  private=True)

    def waiting(self, at: Point, say: str = "") -> None:
        """The plane circles a spot while Lite reads the screen and thinks. say: why it's taking a while."""
        from core import lesson_frames
        self._put(lambda screen, scale: [lesson_frames.WaitFrames(at, screen, scale, say)], private=True)

    def finish(self, at: Point, say: str) -> None:
        """The lesson's end: the last words on a note, and the plane loops once and flies off the screen."""
        from core import lesson_frames
        self._put(lambda screen, scale: [lesson_frames.FinishFrames(at, say, screen, scale)], private=True)

    def scene(self, make) -> None:
        """Plays make(screen, scale): a page of the plane's introduction (core/tour_frames.py)."""
        self._put(lambda screen, scale: [make(screen, scale)])

    def clear(self) -> None:
        """Takes down whatever is showing."""
        if self._thread is not None and self._thread.is_alive():
            self._put(lambda screen, scale: [])

    # -- the overlay thread
    def _run(self) -> None:
        # Private copies of the DLLs: the argument types set below can't change how other code calls them
        u32, g32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
        u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u32.DefWindowProcW.restype = ctypes.c_ssize_t
        u32.CreateWindowExW.restype = wintypes.HWND
        u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                        wintypes.HANDLE, wintypes.HINSTANCE, ctypes.c_void_p]
        u32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                            ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
                                            ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                            ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD]
        g32.CreateDIBSection.restype = wintypes.HBITMAP
        g32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                         ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
        g32.CreateCompatibleDC.restype = wintypes.HDC
        g32.SelectObject.restype = wintypes.HGDIOBJ
        g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g32.DeleteDC.argtypes = [wintypes.HDC]
        g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        u32.GetDC.restype = wintypes.HDC
        u32.GetDC.argtypes = [wintypes.HWND]
        u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, wintypes.UINT]
        u32.RegisterClassExW.argtypes = [ctypes.c_void_p]
        u32.PeekMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        u32.TranslateMessage.argtypes = [ctypes.c_void_p]
        u32.DispatchMessageW.argtypes = [ctypes.c_void_p]
        u32.DispatchMessageW.restype = ctypes.c_ssize_t
        u32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        k32.GetModuleHandleW.restype = wintypes.HMODULE
        k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

        try:
            u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))          # real pixels, like the screen reading
        except Exception:
            pass
        self._proc = _WNDPROC(lambda h, m, w, l: u32.DefWindowProcW(h, m, w, l))     # kept alive on self
        hinst = k32.GetModuleHandleW(None)
        wc = _WNDCLASSEXW(cbSize=ctypes.sizeof(_WNDCLASSEXW), lpfnWndProc=self._proc, hInstance=hinst,
                          lpszClassName="LitePointMeOverlay")
        u32.RegisterClassExW(ctypes.byref(wc))
        hwnd = u32.CreateWindowExW(WS_EX, "LitePointMeOverlay", "", WS_POPUP, 0, 0, 1, 1, None, None, hinst, None)
        self._hwnd = hwnd
        scale = max(1.0, u32.GetDpiForSystem() / 96)
        screen = (u32.GetSystemMetrics(76), u32.GetSystemMetrics(77),           # the virtual screen: every monitor
                  u32.GetSystemMetrics(76) + u32.GetSystemMetrics(78),
                  u32.GetSystemMetrics(77) + u32.GetSystemMetrics(79))
        msg = wintypes.MSG()
        while True:
            try:
                build, private = self._jobs.get(timeout=0.5)
            except queue.Empty:                               # Windows' messages still need answers while it's idle:
                while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):      # whoever sent one waits until then
                    u32.TranslateMessage(ctypes.byref(msg))
                    u32.DispatchMessageW(ctypes.byref(msg))
                continue
            u32.SetWindowDisplayAffinity(hwnd, 0x11 if private else 0)     # WDA_EXCLUDEFROMCAPTURE, or WDA_NONE
            try:
                for frames in build(screen, scale):
                    if not self._animate(u32, g32, hwnd, msg, frames):
                        break                                 # something newer was asked for
            except Exception as e:
                logger.error("The overlay failed: %s", e)
            if self._jobs.empty():                            # straight on to the next: no blink between them
                u32.ShowWindow(hwnd, SW_HIDE)
                self._lay_buttons(None)

    def _lay_buttons(self, frames) -> None:
        """Puts a scene's buttons on the screen, or takes them away."""
        row = getattr(frames, "buttons", None)
        if self.buttons is None:
            return
        if row is None:
            self.buttons.hide()
        else:
            self.buttons.show(row[1], row[0], row[2])

    def _animate(self, u32, g32, hwnd, msg, frames) -> bool:
        """Plays one scene. False when a newer job cut it short."""
        w, h = frames.size
        l, t, _, _ = frames.region
        bmi = _BITMAPINFOHEADER(biSize=ctypes.sizeof(_BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1,
                                biBitCount=32, biCompression=0)
        screen_dc = u32.GetDC(None)
        mem_dc = g32.CreateCompatibleDC(screen_dc)
        bits = ctypes.c_void_p()
        dib = g32.CreateDIBSection(screen_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        old = g32.SelectObject(mem_dc, dib)
        blend = _BLENDFUNCTION(0, 0, 255, 1)                  # AC_SRC_OVER, per-pixel alpha
        dst, size, src = wintypes.POINT(l, t), wintypes.SIZE(w, h), wintypes.POINT(0, 0)
        # Windows' "Animation effects" switched off: skip the flying, show where it ends up
        skipped = 0.0 if animations_on() else getattr(frames, "intro", 0.0)
        try:
            start = time.perf_counter() - skipped
            shown, painted, raised = False, set(), -1.0
            row_at = getattr(frames, "buttons_after", None)       # when this scene's buttons come up
            self._lay_buttons(None)
            while True:
                if not self._jobs.empty():                    # a newer ask: drop this one
                    return False
                now = time.perf_counter() - start
                if now >= frames.total:
                    return True
                if not (shown and getattr(frames, "still", lambda _: False)(now)):       # nothing moves: don't redraw
                    painted = _copy_changed(frames.render(now), bits.value, painted)
                    u32.UpdateLayeredWindow(hwnd, screen_dc, ctypes.byref(dst), ctypes.byref(size), mem_dc,
                                            ctypes.byref(src), 0, ctypes.byref(blend), 2)      # ULW_ALPHA
                if not shown:
                    u32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                    shown = True
                if row_at is not None and now >= row_at:
                    row_at, raised = None, -1.0
                    self._lay_buttons(frames)
                if time.perf_counter() - raised > 0.4:
                    # Back above the taskbar, which also counts as "always on top": whichever was used last wins, and
                    # it covered half a circle round one of its own buttons
                    row = self.buttons.window if self.buttons is not None else None
                    if row:                                       # the note's buttons first, and this just below them
                        u32.SetWindowPos(row, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                    u32.SetWindowPos(hwnd, row or -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # NOSIZE | NOMOVE | NOACTIVATE
                    raised = time.perf_counter()
                while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):              # PM_REMOVE
                    u32.TranslateMessage(ctypes.byref(msg))
                    u32.DispatchMessageW(ctypes.byref(msg))
                time.sleep(max(0.0, 1 / getattr(frames, "fps", 60) - (time.perf_counter() - start - now)))
        finally:
            g32.SelectObject(mem_dc, old)
            g32.DeleteObject(dib)
            g32.DeleteDC(mem_dc)
            u32.ReleaseDC(None, screen_dc)
