"""Draws the README's hand-lettered artwork into .github/readme/: the banner, headings, doodles, buttons and the diagram.

    python scripts/readme_art.py path/to/Caveat.ttf

The same family as The Vibe Check Project's other READMEs (Caveat lettering, turned into outlines so nobody needs the
font), in Lite's own colours: the cyan, pink and gold of its opening screen, with its own icon where the others have
stars. Needs: pip install fonttools uharfbuzz. Caveat is free (SIL Open Font License).
"""
from __future__ import annotations

import io
import math
import random
import re
import sys
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

OUT = Path(__file__).resolve().parent.parent / ".github" / "readme"
CYAN, PINK, GOLD, PAPER, NIGHT = "#06B6D4", "#EC4899", "#F5B301", "#EAF6FF", "#070B18"
BRIGHT = {CYAN: "#22D3EE", PINK: "#FF6BB5", GOLD: "#FFC83D"}       # the same colours on the dark panels


class Pen:
    """Handwriting as SVG outlines."""

    def __init__(self, path: str, weight: int):
        font = instantiateVariableFont(TTFont(path), {"wght": weight})
        data = io.BytesIO()
        font.save(data)
        self.glyphs, self.names = font.getGlyphSet(), font.getGlyphOrder()
        self.em = font["head"].unitsPerEm
        self.hb = hb.Font(hb.Face(data.getvalue()))

    def _shape(self, text: str):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.hb, buf)
        return list(zip(buf.glyph_infos, buf.glyph_positions))

    def width(self, text: str, size: float) -> float:
        return sum(p.x_advance for _, p in self._shape(text)) * size / self.em

    def write(self, text: str, x: float, y: float, size: float, fill: str, anchor: str = "start") -> str:
        k = size / self.em
        x -= {"start": 0, "middle": 0.5, "end": 1}[anchor] * self.width(text, size)
        pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        for info, pos in self._shape(text):
            t = TransformPen(pen, (k, 0, 0, -k, x + pos.x_offset * k, y - pos.y_offset * k))
            self.glyphs[self.names[info.codepoint]].draw(t)
            x += pos.x_advance * k
        return f'<path d="{pen.getCommands()}" fill="{fill}"/>'


def svg(name: str, w: float, h: float, title: str, *body: str) -> None:
    (OUT / f"{name}.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:g} {h:g}" width="{w:g}" height="{h:g}">\n'
        f"<title>{title}</title>\n" + "\n".join(body) + "\n</svg>\n", encoding="utf-8", newline="\n")


def underline(x0: float, x1: float, y: float, colour: str, width: float, seed: str) -> str:
    """One stroke of the marker that comes back on itself at the end."""
    r, n = random.Random(seed), 7
    d = f"M{x0:.1f},{y:.1f}"
    for i in range(1, 2 * n + 1, 2):
        a, b = x0 + (x1 - x0) * i / (2 * n), x0 + (x1 - x0) * (i + 1) / (2 * n)
        d += f" Q{a:.1f},{y + r.uniform(-1.6, 1.6):.1f} {b:.1f},{y + r.uniform(-1.4, 1.4):.1f}"
    d += f" Q{x1 - 30:.1f},{y + 9:.1f} {x1 - 70:.1f},{y + 6:.1f}"
    return f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="{width}" stroke-linecap="round"/>'


def box(x: float, y: float, w: float, h: float, colour: str, seed: str, fill: float = 0.16, r: float = 20) -> str:
    """A hand-drawn box: its sides lean a little, and the line is gone over twice."""
    q, out = random.Random(seed), []
    for k in range(2):
        j = [q.uniform(-2.2, 2.2) for _ in range(8)]
        d = (f"M{x + r:.1f},{y + j[0]:.1f} L{x + w - r:.1f},{y + j[1]:.1f} Q{x + w:.1f},{y:.1f} {x + w + j[2]:.1f},{y + r:.1f} "
             f"L{x + w + j[3]:.1f},{y + h - r:.1f} Q{x + w:.1f},{y + h:.1f} {x + w - r:.1f},{y + h + j[4]:.1f} "
             f"L{x + r:.1f},{y + h + j[5]:.1f} Q{x:.1f},{y + h:.1f} {x + j[6]:.1f},{y + h - r:.1f} "
             f"L{x + j[7]:.1f},{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y + j[0]:.1f}")
        out.append(f'<path d="{d}" fill="{colour if not k else "none"}" fill-opacity="{fill}" stroke="{colour}" '
                   f'stroke-width="{3 if not k else 1.3}" stroke-opacity="{1 if not k else 0.6}" stroke-linejoin="round"/>')
    return "".join(out)


def arrow(d: str, tip: tuple, angle: float, colour: str, dashed: bool = False) -> str:
    x, y = tip
    wings = [(x - 17 * math.cos(math.radians(angle + s)), y - 17 * math.sin(math.radians(angle + s))) for s in (28, -28)]
    head = f"M{wings[0][0]:.1f},{wings[0][1]:.1f} L{x},{y} L{wings[1][0]:.1f},{wings[1][1]:.1f}"
    dash = ' stroke-dasharray="3 9"' if dashed else ""
    return (f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="3.2" stroke-linecap="round"{dash}/>'
            f'<path d="{head}" fill="none" stroke="{colour}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>')


def plane(x: float, y: float, scale: float, turn: float, glow: bool = True) -> str:
    """Lite's own icon (static/img/aoal-desktop.svg): the white and blue plane with its gold check, pointing right before
    it's turned. The check sits upright when it's turned -30, as it is in the icon."""
    halo = '<circle r="92" fill="url(#halo)"/>' if glow else ""
    icon = (OUT.parent.parent / "static" / "img" / "aoal-desktop.svg").read_text(encoding="utf-8")
    edge, lit, shade, check = (re.search(rf'<path d="([^"]+)" fill="{c}"', icon).group(1) for c in ("#7FE9FF", "#E8FDFF", "#3FB9E8", "#FEC84A"))
    return (f'<g transform="translate({x} {y}) rotate({turn}) scale({scale})">{halo}<g transform="rotate(90) translate(-563.5 -527.5)">'
            f'<path d="{edge}" fill="#7FE9FF"/><path d="{lit}" fill="#E8FDFF"/><path d="{shade}" fill="#3FB9E8"/></g>'
            f'<g transform="rotate(30) translate(1 0) scale(.62) translate(-563.5 -527.5)"><path d="{check}" fill="#FEC84A"/></g></g>')


def panel(w: int, h: int, glows: str) -> str:
    dots = "".join(f'<circle cx="{x}" cy="{y}" r="1.3"/>' for x in range(20, w, 34) for y in range(20, h, 34))
    return (f'<defs><linearGradient id="t" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#22D3EE"/>'
            f'<stop offset="0.55" stop-color="#8EA8FF"/><stop offset="1" stop-color="#FF6BB5"/></linearGradient>'
            f'<radialGradient id="halo"><stop offset="0" stop-color="#00E5FF" stop-opacity="0.55"/>'
            f'<stop offset="1" stop-color="#00E5FF" stop-opacity="0"/></radialGradient>{glows}</defs>'
            f'<rect width="{w}" height="{h}" rx="28" fill="{NIGHT}"/><rect width="{w}" height="{h}" rx="28" fill="url(#g1)"/>'
            f'<rect width="{w}" height="{h}" rx="28" fill="url(#g2)"/><g fill="#FFFFFF" fill-opacity="0.06">{dots}</g>')


def glow(name: str, cx: float, cy: float, r: float, colour: str, strength: float) -> str:
    return (f'<radialGradient id="{name}" cx="{cx}" cy="{cy}" r="{r}"><stop offset="0" stop-color="{colour}" '
            f'stop-opacity="{strength}"/><stop offset="1" stop-color="{colour}" stop-opacity="0"/></radialGradient>')


def banner(bold: Pen) -> None:
    body = [panel(1280, 350, glow("g1", 0.1, 0.08, 0.6, "#06B6D4", 0.34) + glow("g2", 0.92, 0.95, 0.55, "#EC4899", 0.28)),
            bold.write("AlwaysOnAgent Lite", 74, 168, 132, "url(#t)")]
    end = 74 + bold.width("AlwaysOnAgent Lite", 132)
    body += [underline(68, end + 6, 206, BRIGHT[GOLD], 5, "banner"),
             bold.write("tell it what to do, or ask it to show you", 78, 255, 50, PAPER)]
    x = 76.0
    for text, colour in (("free to use", CYAN), ("for Windows", PINK), ("you stay in control", GOLD)):
        w = bold.width(text, 30) + 44
        body += [f'<rect x="{x:.1f}" y="281" width="{w:.1f}" height="44" rx="22" fill="none" stroke="{BRIGHT[colour]}" '
                 'stroke-width="2" stroke-dasharray="6 5"/>', bold.write(text, x + 22, 311, 30, PAPER)]
        x += w + 18
    body += [f'<path d="M858,318 C950,330 1010,300 1006,262 C1002,232 962,238 970,268 C984,318 1104,300 1148,150" fill="none" '
             f'stroke="{PAPER}" stroke-opacity="0.75" stroke-width="3" stroke-dasharray="4 10" stroke-linecap="round"/>',
             plane(1160, 104, 1.2, -30)]
    svg("banner", 1280, 350, "AlwaysOnAgent Lite: tell it what to do, or ask it to show you", *body)


HEADINGS = ("What it does", "See it work", "You stay in charge", "By the numbers", "Get it", "Set it up", "Your first try",
            "How it works", "Your privacy", "If something goes wrong", "Help and source code")

DOODLES = {
    "eye": "M2.5,16 C7,9 11.5,6.8 16,6.8 C20.5,6.8 25,9 29.5,16 C25,23 20.5,25.2 16,25.2 C11.5,25.2 7,23 2.5,16 M16,11.4 "
           "C18.8,11.4 20.6,13.4 20.6,16 C20.6,18.6 18.8,20.6 16,20.6 C13.2,20.6 11.4,18.6 11.4,16 C11.4,13.6 13,11.6 15.6,11.4",
    "point": "M7,3.6 C7.2,10.6 7.2,17.6 7.4,24.6 C9.2,23 11,21.2 12.6,19.4 C14,22.6 15.4,25.6 17,28.6 C18.2,28.2 19.4,27.6 "
             "20.6,27 C19.2,24 17.8,21 16.6,17.8 C19,17.8 21.4,17.6 24,17.4 C18.4,12.8 12.8,8.2 7,3.6",
    "bolt": "M18.5,2.5 C15,8.5 12,13 8.6,18 C12,17.8 15,17.6 18,17.4 C16.4,21.4 14.6,25.4 13,29.5 C17.4,24 21.4,18.6 "
            "24.6,13.6 C21.6,13.8 18.6,14 15.8,14.2 C16.8,10.4 17.6,6.6 18.5,2.5",
    "pencil": "M4,28 C4.6,25.4 5.2,22.8 6.2,20.4 C12,14.2 17.8,8.4 23.6,3.2 C25.6,4.4 27.4,6.2 28.6,8.4 C23,14.4 17.2,20.2 "
              "11.2,25.8 C8.8,26.8 6.4,27.4 4,28 M20,6.8 C22,8 23.8,9.8 25,12",
    "heart": "M16,27.5 C9,22 3.5,17 3.6,11.2 C3.8,6.8 7.2,4.2 10.6,4.4 C13.2,4.6 15,6.4 16,8.8 C17.2,6.2 19.2,4.4 22,4.4 "
             "C25.6,4.4 28.6,7.2 28.4,11.4 C28.2,17 22.8,22 16,27.5",
    "shield": "M16,3 C12,5.4 8,6.6 4.6,6.8 C4.6,14 5.4,21.6 16,29 C26.6,21.6 27.4,14 27.4,6.8 C24,6.6 20,5.4 16,3 M11,16 "
              "C12.6,17.6 14,19 15,20.6 C17.6,16.8 19.6,14 22,11.6",
    "check": "M4,17 C6.5,19 9,21.5 11.5,25 C15,18 20,11 28.5,4",
    "home": "M3,15.6 C7.4,11.6 11.8,7.8 16.2,4 C20.4,7.8 24.8,11.6 29,15.4 M7,13 C7,18 7,23 7.2,28 C13,28.2 19,28.2 25,28 "
            "C25.2,23 25.2,18 25,12.8 M13.4,28 C13.4,24.8 13.4,21.8 13.6,18.8 C15.2,18.6 16.8,18.6 18.6,18.8 C18.8,21.8 18.8,24.8 18.8,28",
}
DOODLE_COLOURS = {"eye": CYAN, "point": CYAN, "bolt": PINK, "pencil": PINK, "heart": GOLD, "shield": GOLD, "check": CYAN, "home": PINK}


def headings(bold: Pen) -> None:
    for i, text in enumerate(HEADINGS):
        w = bold.width(text, 46)
        svg("h-" + text.lower().replace(" ", "-"), round(w + 34), 64, text,
            bold.write(text, 10, 44, 46, (CYAN, PINK)[i % 2]), underline(4, w + 18, 54, GOLD, 3.2, text))
    for name, d in DOODLES.items():
        svg(f"d-{name}", 32, 32, name, f'<path d="{d}" fill="none" stroke="{DOODLE_COLOURS[name]}" stroke-width="2.7" '
            'stroke-linecap="round" stroke-linejoin="round"/>')


def buttons(bold: Pen) -> None:
    for name, text, fill in (("b-download", "Download for Windows", True), ("b-watch", "Watch the tutorial", False)):
        w = round(bold.width(text, 38) + 100)
        if fill:
            body = [box(5, 5, w - 10, 62, GOLD, name, 1), bold.write(text, 68, 48, 38, "#1B1400"),
                    '<path d="M36,20 C36.4,28 36.2,34 36,42 M27,34 C30,37.4 33,40.4 36,43.4 C39,40.4 42,37.4 45,34 M25,51 C32,51.8 '
                    '40,51.8 47,51" fill="none" stroke="#1B1400" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>']
        else:
            body = [box(5, 5, w - 10, 62, NIGHT, name, 1), box(5, 5, w - 10, 62, BRIGHT[CYAN], name, 0),
                    bold.write(text, 68, 48, 38, PAPER),
                    f'<path d="M29,20 C35,26 42,31 49,36 C42,41 35,46 29,52 C28.6,41 28.6,31 29,20 Z" fill="{BRIGHT[CYAN]}"/>']
        svg(name, w, 72, text, *body)


def diagram(bold: Pen) -> None:
    c, p, g = BRIGHT[CYAN], BRIGHT[PINK], BRIGHT[GOLD]
    mid = lambda text, x, y, size, fill=PAPER: bold.write(text, x, y, size, fill, "middle")     # noqa: E731
    svg("how-it-works", 1280, 600, "How a lesson works: you ask, Lite reads the names on your screen, a free AI picks the "
        "next step, Lite highlights it, and you click",
        panel(1280, 600, glow("g1", 0.5, 0.5, 0.5, "#06B6D4", 0.22) + glow("g2", 0.95, 0.95, 0.5, "#EC4899", 0.2)),
        box(50, 220, 290, 150, c, "you"), mid("you ask", 195, 275, 48, c), mid("“how do I print this?”", 195, 324, 33),
        box(465, 170, 350, 236, g, "plane", 0.13), mid("Lite", 640, 228, 54, g),
        mid("reads the names on your screen", 640, 280, 30), mid("finds the next thing to click", 640, 322, 30),
        mid("and highlights it", 640, 364, 30),
        box(940, 220, 290, 150, p, "click"), mid("you click it", 1085, 275, 48, p), mid("and learn it as you go", 1085, 322, 30),
        box(480, 24, 320, 86, "#A78BFA", "ai", 0.18), mid("a free AI", 640, 62, 36, "#C4B5FD"),
        mid("Google’s or Groq’s, your own key", 640, 94, 26),
        arrow("M346,292 C384,282 420,282 456,290", (458, 290), 8, c), arrow("M821,290 C860,280 896,282 930,290", (932, 290), 10, g),
        arrow("M612,166 C606,150 606,134 610,118", (611, 114), -80, "#C4B5FD", True),
        arrow("M668,114 C674,130 674,146 670,160", (669, 164), 100, "#C4B5FD", True),
        bold.write("what’s here?", 592, 148, 27, "#C4B5FD", "end"), bold.write("this one next", 690, 148, 27, "#C4B5FD"),
        arrow("M1084,378 C1070,520 760,520 662,418", (658, 414), 226, p, True),
        mid("then the next step, until you’re there", 915, 528, 34, p),
        mid("your chats, notes and details", 205, 468, 32), mid("are kept on your computer", 205, 506, 32),
        arrow("M150,434 C136,418 134,402 142,384", (143, 380), -75, c))


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    OUT.mkdir(parents=True, exist_ok=True)
    bold = Pen(sys.argv[1], 700)
    for draw in (banner, headings, buttons, diagram):
        draw(bold)
    print(f"{len(list(OUT.glob('*.svg')))} drawings in {OUT}")


if __name__ == "__main__":
    main()
