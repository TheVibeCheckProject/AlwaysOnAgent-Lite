"""How the paper plane and everything it draws look: the plane itself, its dashed flight trail, the marker-pen circle,
and the note card it leaves beside a thing. Only pictures (Pillow): core/overlay.py puts them on the screen.

Drawn like someone marking up a page by hand, because that's what the plane is for: the circle wobbles, thickens and
runs past its own start the way a marker does, and the trail is the dashed line of a paper plane in a cartoon. Every
drawing has a soft dark edge under its colour, so it reads on a white page as well as on a dark one.
"""
from __future__ import annotations

import math
import random
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

Point = Tuple[float, float]
Rect = Tuple[int, int, int, int]
Ring = Tuple[float, float, float, float]       # centre x, centre y, radius across, radius down

GOLD = (255, 194, 26)
CYAN = (0, 240, 255)
INK = (234, 246, 255)
PINK = (255, 79, 163)
DIM = (154, 163, 189)
NIGHT = (7, 6, 12)

FONT = Path(__file__).resolve().parent.parent / "static" / "fonts" / "gochi_hand.ttf"


@lru_cache(maxsize=16)
def hand_font(size: int, plain: bool = False) -> ImageFont.ImageFont:
    """The handwriting, or Windows' own font for words the handwriting has no letters for (Greek, Polish, Chinese)."""
    for name in (["segoeui.ttf"] if plain else [str(FONT), "segoeui.ttf"]):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def font_for(text: str, size: int) -> ImageFont.ImageFont:
    try:
        text.encode("cp1252")
        return hand_font(size)
    except UnicodeEncodeError:
        return hand_font(size, plain=True)


# ---------------------------------------------------------------- the plane

BANKS = 9                                      # how many tilts are drawn, from fully left to fully right


def _draw_plane(scale: float, bank: float) -> Image.Image:
    """The splash's paper plane (static/js/setup.js), pointing right. bank -1..1 tilts it into a turn: the wing on the
    inside narrows and falls into shade, the other opens up. Drawn at 3x and shrunk, for smooth edges."""
    s = scale * 3
    size = int(176 * scale) * 3                    # wider than the plane: its glow needs somewhere to fade out
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = size / 2
    P = lambda x, y: (c + x * s, c + y * s)
    up, down = 1 - 0.55 * max(0.0, -bank), 1 - 0.55 * max(0.0, bank)      # how open each wing is
    shade = lambda base, k: tuple(int(v * (0.80 + 0.20 * k)) for v in base) + (255,)
    outline = [P(46, 0), P(-15, -43 * up), P(-48, -29 * up), P(-30, 0), P(-48, 29 * down), P(-15, 43 * down), P(46, 0)]
    d.line(outline, fill=(24, 74, 128, 235), width=max(3, int(6.5 * s)), joint="curve")    # white on a white page
    d.polygon([P(46, 0), P(-15, -43 * up), P(-48, -29 * up), P(-30, -3), P(18, 0)], fill=shade((232, 243, 253), up))
    d.polygon([P(46, 0), P(-15, 43 * down), P(-48, 29 * down), P(-30, 3), P(18, 0)], fill=shade((255, 255, 255), down))
    # The folds: the keel, and a crease along each wing
    d.polygon([P(18, 0), P(-30, -4), P(-34, 0), P(-30, 4)], fill=(112, 184, 248, 210))
    crease = max(1, int(1.1 * s))
    d.line([P(46, 0), P(-32, -17 * up)], fill=(150, 190, 225, 200), width=crease)
    d.line([P(46, 0), P(-32, 17 * down)], fill=(165, 203, 235, 200), width=crease)
    d.line([P(46, 0), P(-30, 0)], fill=CYAN + (255,), width=max(2, int(2.6 * s)))
    return img.resize((size // 3, size // 3), Image.LANCZOS)


@lru_cache(maxsize=64)
def plane_sprite(scale: float = 0.3, bank_step: int = 0) -> Image.Image:
    """The plane with its glow, for one of the BANKS tilts (0 = level). Copied by rotate(), never drawn on."""
    img = _draw_plane(scale, bank_step / (BANKS // 2))
    glow = Image.new("RGBA", img.size, CYAN + (0,))
    glow.putalpha(img.getchannel("A").filter(ImageFilter.GaussianBlur(max(2.0, 18 * scale)))
                  .point(lambda v: int(v * 0.6)))
    return Image.alpha_composite(glow, img)


def bank_step(turn: float) -> int:
    """The tilt for a turn of so many degrees a frame-ish step (clockwise is positive on screen)."""
    half = BANKS // 2
    return max(-half, min(half, round(turn / 5)))


def paste(frame: Image.Image, img: Image.Image, x: float, y: float) -> None:
    """Puts img with its top-left at (x, y), cut to the frame: it may hang over an edge of the screen."""
    x, y = int(x), int(y)
    l, t = max(0, -x), max(0, -y)
    r, b = min(img.width, frame.width - x), min(img.height, frame.height - y)
    if r > l and b > t:
        frame.alpha_composite(img if (l, t, r, b) == (0, 0, *img.size) else img.crop((l, t, r, b)), (x + l, y + t))


def draw_plane(frame: Image.Image, at: Point, heading: float, scale: float = 0.3, turn: float = 0.0,
               height: float = 0.0) -> None:
    """The plane at `at`, turned to `heading` and tilted by `turn`. `height` 0..1 lifts it off the page: its shadow
    drops further away and softens, and it comes a little closer."""
    sprite = plane_sprite(round(scale * (1 + 0.10 * height), 3), bank_step(turn)).rotate(
        -heading, resample=Image.BICUBIC, expand=True)
    if height > 0.02:
        soft = max(2, int(sprite.width * 0.05 * (1 + height)))
        shade = Image.new("L", (sprite.width + soft * 4, sprite.height + soft * 4), 0)
        shade.paste(sprite.getchannel("A").point(lambda v: 0 if v < 190 else 105), (soft * 2, soft * 2))
        shade = shade.filter(ImageFilter.GaussianBlur(soft))
        shadow = Image.new("RGBA", shade.size, (4, 6, 18, 0))
        shadow.putalpha(shade)
        drop = 34 * height * scale / 0.3
        paste(frame, shadow, at[0] - shadow.width / 2 + drop * 0.5, at[1] - shadow.height / 2 + drop)
    paste(frame, sprite, at[0] - sprite.width / 2, at[1] - sprite.height / 2)


# ---------------------------------------------------------------- the trail

DASH, GAP = 13.0, 10.0


def dashes(path: Sequence[Point], dash: float = DASH, gap: float = GAP) -> List[List[Point]]:
    """The path cut into dashes, measured from its start so they stay put while the path grows."""
    out: List[List[Point]] = []
    on, left = True, dash
    piece: List[Point] = [path[0]] if path else []
    for a, b in zip(path, path[1:]):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        done = 0.0
        while length - done > left:
            done += left
            k = done / length
            p = (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
            if on:
                out.append(piece + [p])
            piece, on = [p], not on
            left = dash if on else gap
        left -= length - done
        if on and length:
            piece.append(b)
    if on and len(piece) > 1:
        out.append(piece)
    return out


def draw_trail(frame: Image.Image, path: Sequence[Point], fade: float = 1.0, scale: float = 1.0) -> None:
    """The dashed line behind the plane, fainter the further back it goes. Drawn straight onto the frame, so it goes
    first, under everything else: a layer of its own the size of a flight across a 4K screen took 30 ms a frame."""
    pieces = dashes(path, DASH * scale, GAP * scale)
    if not pieces or fade <= 0:
        return
    d = ImageDraw.Draw(frame)
    for width, color, most in ((6 * scale, (4, 10, 24), 70), (3 * scale, CYAN, 235)):
        for i, piece in enumerate(pieces):
            alpha = int(most * fade * (0.15 + 0.85 * (i + 1) / len(pieces)))
            d.line(piece, fill=color + (alpha,), width=max(1, round(width)), joint="curve")


# ---------------------------------------------------------------- the marker circle

OVERRUN = 0.09                                 # how far past its own start the marker runs (part of a turn)


def marker_path(ring: Ring, k: float = 1.0) -> List[Tuple[float, float, float]]:
    """The circle as a hand draws it, up to k (0..1) of the way: points (x, y, pen width). It starts at the top, going
    clockwise, a little uneven, and runs past its start on the outside. The same ring always wobbles the same way, so
    it doesn't shiver from frame to frame."""
    cx, cy, rx, ry = ring
    rnd = random.Random(int(cx) * 7919 + int(cy))
    a1, a2, p1, p2 = rnd.uniform(1.2, 2.2), rnd.uniform(0.5, 1.1), rnd.uniform(0, 6.28), rnd.uniform(0, 6.28)
    whole = 1 + OVERRUN
    n = max(40, int((rx + ry) / 4))
    out = []
    for i in range(int(n * k) + 1):
        turn = i / n * whole
        a = -math.pi / 2 + turn * 2 * math.pi
        settle = min(1.0, turn * 6) if turn < 0.5 else 1.0          # it starts exactly at the top
        off = settle * (a1 * math.sin(2 * a + p1) + a2 * math.sin(5 * a + p2)) + 7.0 * max(0.0, turn - 0.86) / 0.23
        width = 5.4 + 1.3 * math.sin(a * 1.5 + p1)
        ends = min(1.0, (i + 2) / 5, (n - i + 2) / 6)               # thin where the pen touches down and lifts
        out.append((cx + (rx + off) * math.cos(a), cy + (ry + off) * math.sin(a), width * ends))
    return out


def marker(ring: Ring, k: float = 1.0, color=GOLD, scale: float = 1.0) -> Tuple[Image.Image, Point]:
    """The circle's picture (dark edge, glow, line) and where its top-left goes on screen."""
    cx, cy, rx, ry = ring
    return ink([(x, y, w * scale) for x, y, w in marker_path(ring, k)], (cx - rx, cy - ry, cx + rx, cy + ry), color, scale)


def ink(path: Sequence[Tuple[float, float, float]], box, color=GOLD, scale: float = 1.0) -> Tuple[Image.Image, Point]:
    """A marker-pen line through (x, y, pen width) points inside box, and where its picture's top-left goes."""
    pad = int(26 * scale)
    l, t = int(box[0]) - pad, int(box[1]) - pad
    size = (int(box[2] - box[0]) + 2 * pad + 2, int(box[3] - box[1]) + 2 * pad + 2)
    line = Image.new("L", (size[0] * 2, size[1] * 2), 0)         # twice the size, then shrunk: smooth edges
    d = ImageDraw.Draw(line)
    pts = [((x - l) * 2, (y - t) * 2, max(1.0, w)) for x, y, w in path]
    for (x0, y0, w0), (x1, y1, w1) in zip(pts, pts[1:]):
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / 1.5))      # one round dot after another: a felt tip
        for j in range(n):
            f = j / n
            x, y, w = x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, w0 + (w1 - w0) * f
            d.ellipse((x - w, y - w, x + w, y + w), fill=255)
    line = line.resize(size, Image.LANCZOS)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    for blur, tint, strength in ((9 * scale, color, 0.85), (2 * scale, (70, 34, 0), 0.75)):
        soft = Image.new("RGBA", size, tint + (0,))
        soft.putalpha(line.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * strength)))
        out = Image.alpha_composite(out, soft)
    ink = Image.new("RGBA", size, color + (0,))
    ink.putalpha(line)
    return Image.alpha_composite(out, ink), (l, t)


# ---------------------------------------------------------------- the tick, when a lesson is done

TICK = ((-78, -2), (-26, 50), (92, -78))       # its three corners around its middle: Lite's logo is a plane with a gold tick


def tick_at(k: float) -> Point:
    """The pen's place on the tick at k (0..1): down the short stroke, a moment at the corner, up the long one."""
    (ax, ay), (bx, by), (cx, cy) = TICK
    bend = 0.34
    if k < bend:
        f = math.sin(k / bend * math.pi / 2)
        return ax + (bx - ax) * f, ay + (by - ay) * f + 5 * math.sin(f * math.pi)
    f = 1 - math.cos((k - bend) / (1 - bend) * math.pi / 2)
    return bx + (cx - bx) * f - 7 * math.sin(f * math.pi), by + (cy - by) * f


def tick(at: Point, k: float = 1.0, scale: float = 1.0) -> Tuple[Image.Image, Point]:
    """The gold tick around `at`, as far as the pen has got."""
    n = 48
    path = []
    for i in range(int(n * min(1.0, k)) + 1):
        x, y = tick_at(i / n)
        width = (8.5 + 3.5 * i / n) * min(1.0, (i + 2) / 5)        # it presses harder on the way up
        path.append((at[0] + x * scale, at[1] + y * scale, width * scale))
    s = scale
    return ink(path * 2 if len(path) == 1 else path, (at[0] - 78 * s, at[1] - 78 * s, at[0] + 92 * s, at[1] + 56 * s), GOLD, s)


def draw_sparks(frame: Image.Image, at: Point, k: float, scale: float = 1.0) -> None:
    """The pop when the tick is done, k (0..1) of the way out: short pen strokes and a few tiny folded planes."""
    if not 0 < k < 1:
        return
    rnd, d = random.Random(7), ImageDraw.Draw(frame)
    out, left = 1 - (1 - k) ** 3, 1 - k                            # fast, then slowing; shorter and fainter as it goes
    for i in range(18):
        a = (i + rnd.uniform(-0.25, 0.25)) / 18 * 2 * math.pi
        far, long = rnd.uniform(130, 215), rnd.uniform(16, 34)
        color = (CYAN, GOLD, PINK)[i % 3]
        r = (74 + (far - 74) * out) * scale
        x, y = at[0] + r * math.cos(a) * 1.15, at[1] + r * math.sin(a)
        alpha = int(255 * min(1.0, left * 2))
        if i % 6 == 1:
            b, s = a + 2.5 * k, 11 * scale                         # a tiny plane, tumbling
            P = lambda ang, m: (x + m * s * math.cos(b + ang), y + m * s * math.sin(b + ang))
            d.polygon([P(0, 1.2), P(2.5, 1), P(math.pi, 0.45), P(-2.5, 1)], fill=INK + (alpha,), outline=CYAN + (alpha,))
            continue
        tail = long * left * scale
        ends = [(x, y), (x + tail * math.cos(a), y + tail * math.sin(a))]
        d.line(ends, fill=(4, 10, 24, alpha // 3), width=max(1, round(8 * scale)))
        d.line(ends, fill=color + (alpha,), width=max(1, round(4.5 * scale)))


# ---------------------------------------------------------------- the note card

BIG, SMALL = 36, 23                            # the note's letters: read at arm's length, by any eyes
CARD_W, CARD_PAD, CARD_GAP = 430, 24, 26       # widest words, room round them, and how far the card sits from the ring


def wrap(text: str, font, width: float, lines: int = 9) -> List[str]:
    """Words into lines no wider than width; what doesn't fit in `lines` ends in "…"."""
    out, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and font.getlength(trial) > width:
            out.append(line)
            line = word
        else:
            line = trial
    if line:
        out.append(line)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = out[-1].rstrip(" .,") + "…"
    return out


def _keycap(name: str, scale: float) -> Image.Image:
    """One key as it looks on a keyboard. "Win" gets its four little squares, since that's what's printed on it."""
    s, font = scale, hand_font(int(30 * scale))
    h, w = int(58 * s), int(max(58 * s, 32 * s + (0 if name == "Win" else font.getlength(name))))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for box, color, r in (((0, 0, w, h), (96, 108, 134), 11), ((2 * s, 1 * s, w - 2 * s, h - 7 * s), (238, 244, 252), 9)):
        layer = Image.new("RGBA", img.size, color + (0,))
        layer.putalpha(_rounded(img.size, box, r * s))
        img = Image.alpha_composite(img, layer)
    d = ImageDraw.Draw(img)
    cx, cy = w / 2, (h - 6 * s) / 2
    if name == "Win":
        for dx, dy in ((-11, -11), (1, -11), (-11, 1), (1, 1)):
            d.rectangle((cx + dx * s, cy + dy * s, cx + (dx + 10) * s, cy + (dy + 10) * s), fill=(28, 36, 60, 255))
    else:
        d.text((cx - font.getlength(name) / 2, cy - font.size * 0.62), name, font=font, fill=(28, 36, 60, 255))
    return img


def spotlight(size: Tuple[int, int], hole: Optional[Tuple[float, float, float, float]], dark: float = 0.5) -> Image.Image:
    """The screen dimmed, except for a soft-edged opening round one thing."""
    mask = Image.new("L", size, int(255 * dark))
    if hole:
        pad = 60
        l, t, r, b = [int(v) for v in hole]
        cut = Image.new("L", (r - l + 2 * pad, b - t + 2 * pad), 255)
        ImageDraw.Draw(cut).ellipse((pad, pad, r - l + pad, b - t + pad), fill=0)
        cut = cut.filter(ImageFilter.GaussianBlur(10)).point(lambda v: int(v * dark))
        mask.paste(cut, (l - pad, t - pad))
    out = Image.new("RGBA", size, (4, 6, 16, 0))
    out.putalpha(mask)
    return out


def _rounded(size: Tuple[int, int], box, radius: float) -> Image.Image:
    """A rounded box as a mask with smooth corners (Pillow draws them jagged at the size asked for)."""
    big = Image.new("L", (size[0] * 3, size[1] * 3), 0)
    ImageDraw.Draw(big).rounded_rectangle([v * 3 for v in box], radius=radius * 3, fill=255)
    return big.resize(size, Image.LANCZOS)


def card(say: str, left: str = "", right: str = "", edge=CYAN, warn: str = "", hint: str = "",
         scale: float = 1.0, keys: Sequence[str] = (), least: float = 0) -> Image.Image:
    """The note: what to do in the bar's handwriting on the bar's dark ground, a drawn gold line under it, and two
    small words at the bottom (which step this is, and how to stop). keys: keyboard keys to draw under the words. least: how wide to be at least (the buttons under it)."""
    s = scale
    big, small = font_for(say, int(BIG * s)), font_for(left + right + warn + hint, int(SMALL * s))
    lines = wrap(say, big, CARD_W * s)
    warned = wrap(warn, small, CARD_W * s, 2) if warn else []
    hinted = wrap(hint, small, CARD_W * s, 2) if hint else []
    caps = [_keycap(k, s) for k in keys]
    caps_w = sum(c.width for c in caps) + 34 * s * max(0, len(caps) - 1)
    caps_h = caps[0].height + 16 * s if caps else 0
    foot = bool(left or right)
    pad, step, tiny = CARD_PAD * s, big.size * 1.08, small.size * 1.2
    words = max([big.getlength(t) for t in lines] + [small.getlength(t) for t in warned + hinted]
                + [small.getlength(left) + small.getlength(right) + 34 * s if foot else 0, caps_w, 120 * s])
    w = int(max(words + 2 * pad, least))
    h = int(pad * 0.7 + len(warned + hinted) * tiny + caps_h + len(lines) * step + (16 * s + tiny if foot else 0) + pad * 0.7)
    g = int(16 * s)                                              # room for the glow
    img = Image.new("RGBA", (w + 2 * g, h + 2 * g), (0, 0, 0, 0))
    shape = _rounded(img.size, (g, g, g + w, g + h), 20 * s)
    glow = Image.new("RGBA", img.size, edge + (0,))
    glow.putalpha(shape.filter(ImageFilter.GaussianBlur(7 * s)).point(lambda v: int(v * 0.42)))
    img = Image.alpha_composite(img, glow)
    rim = 1.4 * s
    for color, mask in ((edge, shape), (NIGHT, _rounded(img.size, (g + rim, g + rim, g + w - rim, g + h - rim),
                                                        20 * s - rim))):
        fill = Image.new("RGBA", img.size, color + (0,))
        fill.putalpha(mask.point(lambda v, a=0.62 if color is edge else 0.97: int(v * a)))
        img = Image.alpha_composite(img, fill)
    d = ImageDraw.Draw(img)
    x, y = g + pad, g + pad * 0.62
    for t in warned:
        d.text((x, y), t, font=small, fill=PINK + (255,))
        y += tiny
    for t in lines:
        d.text((x, y), t, font=big, fill=INK + (255,))
        y += step
    if caps:
        at = x
        for i, cap in enumerate(caps):
            if i:
                d.text((at + 11 * s, y + caps_h / 2 - big.size * 0.72), "+", font=big, fill=INK + (255,))
                at += 34 * s
            paste(img, cap, at, y + 7 * s)
            at += cap.width
        y += caps_h
    for t in hinted:
        d.text((x, y), t, font=small, fill=CYAN + (255,))
        y += tiny
    if foot:
        y += 9 * s
        span = w - 2 * pad
        d.line([(x + span * i / 24, y + math.sin(i / 24 * math.pi * 2.2) * 1.5 * s) for i in range(25)],
               fill=(PINK if warn else GOLD) + (255,), width=max(2, round(2.6 * s)), joint="curve")
        y += 7 * s
        d.text((x, y), left, font=small, fill=(PINK if warn else GOLD) + (255,))
        d.text((x + span - small.getlength(right), y), right, font=small, fill=DIM + (255,))
    return img


def card_place(ring: Optional[Ring], size: Tuple[int, int], screen: Rect, scale: float = 1.0) -> Point:
    """The card's top-left: under the ring if there's room, else above, right or left of it, never over it if that can
    be helped. With no ring, near the bottom middle of the screen."""
    w, h = size
    if ring is None:
        return (screen[0] + screen[2] - w) / 2, screen[3] - h - 70 * scale
    cx, cy, rx, ry = ring
    gap = CARD_GAP * scale
    lo_x, hi_x, lo_y, hi_y = screen[0] + 6, screen[2] - w - 6, screen[1] + 6, screen[3] - h - 6
    slide_x = min(max(cx - w / 2, lo_x), hi_x)                   # under or over it, slid along to stay on screen
    slide_y = min(max(cy - h / 2, lo_y), hi_y)
    above = cy - ry - gap - 26 * scale - h                       # the plane sits on top of the ring
    for x, y in ((slide_x, cy + ry + gap), (slide_x, above), (cx + rx + gap, slide_y), (cx - rx - gap - w, slide_y)):
        if lo_x <= x <= hi_x and lo_y <= y <= hi_y:
            return x, y
    return slide_x, min(max(cy + ry + gap, lo_y), hi_y)
