"""The scenes of a lesson (core/teach.py): the plane flies to the next thing, circles it, leaves a note, waits, and says
goodbye. Each scene is a small set of pictures over time; core/overlay.py plays them in its window.

Calm on purpose: something moves when there's something new to look at, then everything holds still while the person
reads and does it. After a while a single nudge shows them where it was."""
from __future__ import annotations

import ctypes
import math
from ctypes import wintypes
from typing import List, Optional

from PIL import Image

from core.overlay import FLY_S, LOOP_S, Point, Rect, _bezier, _ease, _turn, beside, faded, flight_path, plane_at, region_for, ring_for, ring_point
from core.plane_art import CYAN, PINK, TICK, card, card_place, draw_plane, draw_sparks, draw_trail, marker, paste, spotlight, tick, tick_at

CARD_IN_S = 0.25                               # the note fading in
SETTLE_S = 0.7                                 # then nothing moves while they read and do it
SLIVER = 1                                     # left uncovered at the bottom: Windows takes something that covers the
#                                                whole screen for a film, and turns "Do not disturb" on (2026-12-30, live)
NUDGE_EVERY_S, NUDGE_S = 12.0, 1.2             # "it's still here": one bob now and then
FINISH_S = 5.0                                 # how long the last note stays, at least
READ_S = 0.075                                 # and for each letter in it: about how long reading takes a beginner


def monitor_all(point: Point) -> Optional[Rect]:
    """The whole monitor a point is on, taskbar included."""
    return monitor_box(point, part="all")


def monitor_box(point: Point, part: str = "work") -> Optional[Rect]:
    """The usable part (no taskbar) of the monitor a point is on, so a note never straddles two screens."""
    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
    try:
        u32 = ctypes.WinDLL("user32")
        u32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        u32.MonitorFromPoint.restype = wintypes.HANDLE
        u32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        info = Info(size=ctypes.sizeof(Info))
        if u32.GetMonitorInfoW(u32.MonitorFromPoint(wintypes.POINT(int(point[0]), int(point[1])), 2), ctypes.byref(info)):
            w = getattr(info, part)
            return w.left, w.top, w.right, w.bottom
    except Exception:
        pass
    return None


def _around(boxes, screen: Rect) -> Rect:
    l, t = max(screen[0], int(min(b[0] for b in boxes))), max(screen[1], int(min(b[1] for b in boxes)))
    r, b = min(screen[2], int(max(b[2] for b in boxes)) + 1), min(screen[3], int(max(b[3] for b in boxes)) + 1)
    return l, t, max(r, l + 1), max(b, t + 1)


class FlyFrames:
    """The flight to a thing and the loop that draws its circle. A short hop is quicker than a long flight."""

    def __init__(self, origin: Point, rect: Rect, screen: Rect, scale: float = 1.0, color=None):
        self.origin, self.ring, self.scale = origin, ring_for(rect), scale
        self.color = {"color": color} if color else {}
        far = math.hypot(self.ring[0] - origin[0], self.ring[1] - origin[1])
        self.fly = min(1.0, 0.45 + far / 1800)
        self.loop = 0.8
        self.total = self.intro = self.fly + self.loop
        self.region = region_for(origin, self.ring, screen)
        self.size = (self.region[2] - self.region[0], self.region[3] - self.region[1])

    def _at(self, t: float):
        t = min(t, self.total - 0.001)
        if t < self.fly:
            return plane_at(self.origin, self.ring, t / self.fly * FLY_S * 0.9999)
        return plane_at(self.origin, self.ring, FLY_S + (t - self.fly) / self.loop * LOOP_S)

    def render(self, t: float) -> Image.Image:
        l, top, _, _ = self.region
        frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
        looped = max(0.0, (t - self.fly) / self.loop)
        draw_trail(frame, flight_path(self._at, 0.0, min(t, self.fly), (l, top)), 1 - looped, self.scale)
        if looped:
            img, (x, y) = marker(self.ring, looped, scale=self.scale, **self.color)
            paste(frame, img, x - l, y - top)
        (px, py), heading = self._at(t)
        draw_plane(frame, (px - l, py - top), heading, 0.3 * self.scale, _turn(heading, self._at(t + 0.03)[1]),
                   math.sin(math.pi * min(1.0, t / self.fly)))
        return frame


class RestFrames:
    """The rest of the screen dims, leaving one bright thing: the circle, the plane on it, and the note beside it,
    until they've done it. It holds still from then on. No ring: only the note, with the plane at its corner."""
    total = math.inf

    def __init__(self, rect: Optional[Rect], note: Image.Image, screen: Rect, scale: float = 1.0, color=None,
                 near: Optional[Point] = None, dim: bool = True):
        self.ring = ring_for(rect) if rect else None
        self.scale, self.note = scale, note
        spot = (self.ring[0], self.ring[1]) if self.ring else near or ((screen[0] + screen[2]) / 2, screen[3] - 1)
        self.note_at = card_place(self.ring, note.size, monitor_box(spot) or screen, scale)
        nx, ny = self.note_at
        wing = 40 * scale
        boxes = [(nx, ny - wing, nx + note.width + wing, ny + note.height)]
        if self.ring:
            l, t, r, b = monitor_all(spot) or screen
            boxes.append((l, t, r, b - SLIVER - 1))              # _around() rounds up by one
        self.drawn = None
        if self.ring:
            self.drawn = marker(self.ring, scale=scale, **({"color": color} if color else {}))
            img, (x, y) = self.drawn
            boxes.append((x, y - wing, x + img.width, y + img.height))
            self.perch = ring_point(self.ring, 0.0)
        else:
            self.perch = (nx + note.width - 34 * scale, ny + 12 * scale)
        self.region = _around(boxes, screen)
        self.size = (self.region[2] - self.region[0], self.region[3] - self.region[1])
        self.dim = None
        if self.ring and dim:
            cx, cy, rx, ry = self.ring
            x, y = cx - self.region[0], cy - self.region[1]
            self.dim = spotlight(self.size, (x - rx - 16, y - ry - 16, x + rx + 16, y + ry + 16))

    def still(self, t: float) -> bool:
        """True once everything has arrived: nothing is redrawn after that."""
        return t > SETTLE_S

    fps = 30

    def render(self, t: float) -> Image.Image:
        l, top, _, _ = self.region
        frame = faded(self.dim, t / 0.4).copy() if self.dim else Image.new("RGBA", self.size, (0, 0, 0, 0))
        if self.drawn:
            img, (x, y) = self.drawn
            paste(frame, img, x - l, y - top)
        paste(frame, faded(self.note, t / CARD_IN_S), self.note_at[0] - l, self.note_at[1] - top)
        px, py = self.perch
        draw_plane(frame, (px - l, py - top), 0.0 if self.ring else -20, 0.3 * self.scale)
        return frame


class PointInFrames:
    """For a thing in the Start menu, Search or Quick Settings, which Windows won't let anyone draw on: the plane flies
    to the menu's edge, level with the thing, and points in, with the note on its far side."""
    total = math.inf
    fps = 30
    FLIGHT_S = 0.8

    def __init__(self, origin: Point, rect: Optional[Rect], note: Image.Image, panel: Rect, screen: Rect,
                 scale: float = 1.0):
        self.origin, self.note, self.scale, self.intro = origin, note, scale, self.FLIGHT_S
        home = monitor_box(((panel[0] + panel[2]) / 2, (panel[1] + panel[3]) / 2)) or screen
        self.perch, self.heading = beside(panel, rect, home)
        self.side = 1 if self.heading else -1                    # which way is away from the menu
        x = self.perch[0] + self.side * 34 * scale - (note.width if self.side < 0 else 0)
        self.note_at = (min(max(x, home[0]), home[2] - note.width),
                        min(max(self.perch[1] - note.height / 2, home[1]), home[3] - note.height))
        room = 60 * scale
        nx, ny = self.note_at
        self.region = _around([(nx, ny, nx + note.width, ny + note.height)]
                              + [(x - room, y - room, x + room, y + room) for x, y in (origin, self.perch)], screen)
        self.size = (self.region[2] - self.region[0], self.region[3] - self.region[1])

    def _at(self, t: float):
        k = min(1.0, t / self.FLIGHT_S)
        (x0, y0), (x1, y1) = self.origin, self.perch
        way = [(x0, y0), (x0 + (x1 - x0) * 0.2, y0 - 90), (x1 + self.side * 200, y1), (x1, y1)]
        p, q = _bezier(*way, _ease(k)), _bezier(*way, min(1.0, _ease(k) + 0.02))
        return p, self.heading if k >= 1 else math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))

    def _nudge(self, t: float) -> float:
        """Little pushes towards the thing: two when it lands, one now and then after."""
        t -= self.FLIGHT_S
        if t < 0:
            return 0.0
        late = t if t < 2 * NUDGE_S else (t - 2 * NUDGE_S) % NUDGE_EVERY_S - (NUDGE_EVERY_S - NUDGE_S)
        return 12 * abs(math.sin(late / NUDGE_S * math.pi)) if late > 0 else 0.0

    def still(self, t: float) -> bool:
        return t > self.FLIGHT_S + 2 * NUDGE_S + 0.2 and self._nudge(t) == 0.0 and self._nudge(t - 0.2) == 0.0

    def render(self, t: float) -> Image.Image:
        l, top, _, _ = self.region
        frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
        trail = 1 - max(0.0, t - self.FLIGHT_S) / 0.8
        draw_trail(frame, flight_path(self._at, 0.0, min(t, self.FLIGHT_S), (l, top)), trail, self.scale)
        paste(frame, faded(self.note, (t - self.FLIGHT_S * 0.7) / CARD_IN_S), self.note_at[0] - l, self.note_at[1] - top)
        (px, py), heading = self._at(t)
        draw_plane(frame, (px - self.side * self._nudge(t) * self.scale - l, py - top), heading, 0.34 * self.scale,
                   height=math.sin(math.pi * min(1.0, t / self.FLIGHT_S)))
        return frame


def wait_spot(at: Point, screen: Optional[Rect] = None) -> Point:
    """Where the plane waits: the middle of the monitor it's on. Beside the last thing clicked, it and its note covered
    what they needed next (the owner, 2026-12-28)."""
    l, t, r, b = monitor_box(at) or screen or (0, 0, 2 * at[0], 2 * at[1])
    return (l + r) / 2, t + (b - t) * 0.44


class WaitFrames:
    """Reading the screen and thinking: the plane goes round a small circle, its trail chasing it. With something to
    say, it glides to the middle of the screen first, and the note is under it there."""
    total = math.inf
    fps = 40
    R, ROUND_S, GLIDE_S = 24, 1.5, 0.6

    def __init__(self, at: Point, screen: Rect, scale: float = 1.0, say: str = ""):
        self.start, self.scale = at, scale
        self.at = at = wait_spot(at, screen) if say else at
        room = (self.R + 50) * scale
        boxes = [(at[0] - room, at[1] - room, at[0] + room, at[1] + room)]
        self.note = card(say, scale=scale) if say else None
        if self.note:
            ring = (at[0], at[1], self.R * scale, self.R * scale)
            x, y = self.note_at = card_place(ring, self.note.size, monitor_box(at) or screen, scale)
            boxes.append((x, y, x + self.note.width, y + self.note.height))
            boxes.append((self.start[0] - room, self.start[1] - room, self.start[0] + room, self.start[1] + room))
        self.region = _around(boxes, screen)
        self.size = (self.region[2] - self.region[0], self.region[3] - self.region[1])

    def render(self, t: float) -> Image.Image:
        frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
        k = min(1.0, t / self.GLIDE_S)
        k = k * k * (3 - 2 * k)
        cx = self.start[0] + (self.at[0] - self.start[0]) * k - self.region[0]
        cy = self.start[1] + (self.at[1] - self.start[1]) * k - self.region[1]
        r = self.R * self.scale
        if self.note:
            paste(frame, faded(self.note, t / CARD_IN_S), self.note_at[0] - self.region[0], self.note_at[1] - self.region[1])
        a = t / self.ROUND_S * 2 * math.pi
        tail = min(a, 4.2)
        path = [(cx + r * math.cos(a - tail + tail * i / 24), cy + r * math.sin(a - tail + tail * i / 24)) for i in range(25)]
        draw_trail(frame, path, scale=self.scale * 0.7)
        draw_plane(frame, path[-1], math.degrees(a) + 90, 0.26 * self.scale, 12)
        return frame


class FinishFrames:
    """The lesson's end: the plane swoops in, writes a big gold tick (Lite's logo: a plane with a gold tick), which goes
    off in a pop of sparks, loops the loop and shoots away. Quick, then the tick and the last words stay a while."""
    SWOOP_S, WRITE_S, AWAY_S, POP_S = 0.35, 0.5, 0.95, 0.75
    FLY_OFF_S = SWOOP_S + WRITE_S + AWAY_S
    fps = 60

    def __init__(self, at: Point, say: str, screen: Rect, scale: float = 1.0):
        s = scale
        self.scale, self.intro = scale, self.FLY_OFF_S
        self.total = max(FINISH_S, self.FLY_OFF_S + 1 + READ_S * len(say))
        self.note, self.origin = card(say, scale=scale), at
        home = monitor_box(at) or screen
        half = max(self.note.width / 2, 290 * s)                 # room for the sparks on both sides
        cx = min(max(at[0], home[0] + half + 6), home[2] - half - 6)
        top = min(max(at[1] + 40 * s, home[1] + 300 * s), home[3] - self.note.height - 6)
        self.note_at, self.mid = (cx - self.note.width / 2, top), (cx, top - 92 * s)
        self.region = _around([(cx - half, self.mid[1] - 380 * s, cx + 640 * s, top + self.note.height),
                               (at[0] - 40 * s, at[1] - 40 * s, at[0] + 40 * s, at[1] + 40 * s)], home)
        self.size = (self.region[2] - self.region[0], self.region[3] - self.region[1])
        self.whole = tick(self.mid, 1.0, scale)

    def still(self, t: float) -> bool:
        return self.FLY_OFF_S + 0.1 < t < self.total - 0.7

    def _spot(self, t: float) -> Point:
        """Where the plane is: a swoop onto the tick's start, along the tick, then a loop and away up to the right."""
        s, (mx, my) = self.scale, self.mid
        pen = lambda k: (mx + tick_at(k)[0] * s, my + tick_at(k)[1] * s)
        if t < self.SWOOP_S:
            k, a = _ease(max(0.0, t) / self.SWOOP_S), pen(0)
            return _bezier(self.origin, (self.origin[0] - 60 * s, self.origin[1] - 90 * s), (a[0] - 90 * s, a[1] - 110 * s), a, k)
        t -= self.SWOOP_S
        if t < self.WRITE_S:
            return pen(t / self.WRITE_S)
        k, (x, y) = min(1.0, (t - self.WRITE_S) / self.AWAY_S), pen(1)
        r, up = 46 * s, math.atan2(TICK[2][1] - TICK[1][1], TICK[2][0] - TICK[1][0])        # the way the pen left the page
        if k < 0.6:                                               # once round, from that heading back to it
            a = up + math.pi / 2 - k / 0.6 * 2 * math.pi
            ox, oy = x + r * math.cos(up - math.pi / 2), y + r * math.sin(up - math.pi / 2)
            return ox + r * math.cos(a), oy + r * math.sin(a)
        far = 480 * s * ((k - 0.6) / 0.4) ** 1.4 + 90 * s * (k - 0.6)
        return x + far * math.cos(up * 0.6), y + far * math.sin(up * 0.6)

    def _at(self, t: float):
        a, b = (t, t + 0.012) if t + 0.012 < self.FLY_OFF_S else (t - 0.012, t)
        p, q = self._spot(a), self._spot(b)
        return self._spot(t), math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))

    def render(self, t: float) -> Image.Image:
        l, top, _, _ = self.region
        frame = Image.new("RGBA", self.size, (0, 0, 0, 0))
        done = self.SWOOP_S + self.WRITE_S
        flying = t < self.FLY_OFF_S
        if flying:
            draw_trail(frame, flight_path(self._at, max(0.0, t - 0.4), t, (l, top)), scale=self.scale,
                       fade=min(1.0, (self.FLY_OFF_S - t) / 0.2))
        pop = (t - done) / self.POP_S
        draw_sparks(frame, (self.mid[0] - l, self.mid[1] - top), pop, self.scale)
        if t >= self.SWOOP_S:
            img, (x, y) = self.whole if t >= done else tick(self.mid, (t - self.SWOOP_S) / self.WRITE_S, self.scale)
            if 0 < pop < 0.4:                                      # it jumps a little as it goes off
                big = 1 + 0.16 * math.sin(pop / 0.4 * math.pi)
                w, h = img.size
                img = img.resize((int(w * big), int(h * big)), Image.BILINEAR)
                x, y = x - (img.width - w) / 2, y - (img.height - h) / 2
            paste(frame, img, x - l, y - top)
        words = t if not flying else t - self.SWOOP_S
        if words > 0:
            paste(frame, faded(self.note, words / CARD_IN_S), self.note_at[0] - l, self.note_at[1] - top)
        if flying:
            (px, py), heading = self._at(t)
            turn = _turn(heading, self._at(min(t + 0.03, self.FLY_OFF_S - 0.001))[1])
            plane = Image.new("RGBA", (int(90 * self.scale),) * 2, (0, 0, 0, 0))
            draw_plane(plane, (plane.width / 2, plane.height / 2), heading, 0.34 * self.scale, turn, 0.3)
            paste(frame, faded(plane, min(1.0, (self.FLY_OFF_S - t) / 0.15)), px - l - plane.width / 2, py - top - plane.height / 2)
        end = self.total - 0.6
        return faded(frame, 1 - (t - end) / 0.6) if t > end else frame


def with_buttons(note: Image.Image, which, scale: float):
    """The note with room under it for its buttons, and where in that they go. They're a window of their own
    (core/note_buttons.py): the overlay lays it there."""
    from core.note_buttons import layout
    _, (w, h) = layout(which, scale)
    edge = int(16 * scale)                                       # the glow round the note
    x, y = edge, note.height - edge + int(9 * scale)
    whole = Image.new("RGBA", (max(note.width, x + w + 2), y + h + 2), (0, 0, 0, 0))
    whole.paste(note, (0, 0))
    return whole, (x, y)


def step_scenes(origin: Point, rect: Optional[Rect], say: str, step: str, warn: str, close: str, screen: Rect,
                scale: float = 1.0, panel: Optional[Rect] = None, hint: str = "", keys=(),
                dim: bool = True, buttons=()) -> List[object]:
    """One step of a lesson: the flight there, then the circle and the note until something newer replaces them."""
    color, least, row = PINK if warn else None, 0, (0, 0)
    if buttons:
        from core.note_buttons import layout
        least = layout(buttons, scale)[1][0]
    note = card(say, step, close, edge=color if color and not panel else CYAN, warn=warn, hint=hint, scale=scale, keys=keys,
                least=least)
    if buttons:
        note, row = with_buttons(note, buttons, scale)
    if panel:
        last = PointInFrames(origin, rect, note, panel, screen, scale)
        after = last.FLIGHT_S * 0.7
    else:
        last, after = RestFrames(rect, note, screen, scale, color, near=origin, dim=dim), 0.1
    if buttons:                                                   # (which, where on the screen, how big), and when
        last.buttons = tuple(buttons), (last.note_at[0] + row[0], last.note_at[1] + row[1]), scale
        last.buttons_after = after
    return [last] if panel or not rect else [FlyFrames(origin, rect, screen, scale, color), last]
