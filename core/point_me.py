""""Where is…?": finds the thing someone asks about on their screen.

1. The list (core/screen_read.py): the names of everything on screen go to the AI as text, and it picks a number. That
   works with either free key, takes about a second, lands on the item's exact edges, and sends no picture.
2. The picture, only if nothing in the list matches and there's a Google key: the screenshot goes to Gemini, which
   answers with a box. Slower (5-40 s measured) and less exact on small icons, but finds things that have no name.
"""
from __future__ import annotations

import io
import json
import logging
import re
from dataclasses import replace
from typing import Any, Dict, List, Optional, Tuple

from core.llm import LLMUnavailable
from core.screen_read import Item, Rect, Snapshot

logger = logging.getLogger("PointMe")

# Picking a number from the list is a tiny answer: one slow model shouldn't hold the bar for 30 s
PICK_TIMEOUT_S = 12
VISION_MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]   # most exact first (spike, 2026-11-11)


def extract_text_query(ask: str) -> Optional[str]:
    """The literal text someone is asking about, with or without quotes.

    Quotes win when present. Otherwise strip a leading question phrasing
    ("where does it say", "where is", "where's", "find", "what does it say")
    and take the rest as the text, so no quotation marks are needed.
    """
    # Double quotes, or single quotes that aren't apostrophes: "where's John's email" has no quoted text
    m = (re.search(r'["\u201c]([^"\u201d]+)["\u201d]', ask)
         or re.search(r"(?<!\w)['\u2018]([^'\u2019]+)['\u2019](?!\w)", ask))
    if m:
        return m.group(1).strip()
    m = re.search(
        r'(?:where\s+(?:does\s+it\s+say|is\s+the\s+(?:text|word)|says?|is)|'
        r"where's|wheres|"
        r'find(?:\s+the)?(?:\s+text)?|'
        r'where\s+are|show\s+me(?:\s+where)?|locate|point\s+(?:to|at|out)|highlight|circle|'
        r"can\s+you\s+(?:see|find|spot)|help\s+me\s+find|i\s+can'?t\s+(?:find|see)|"
        r'what\s+(?:does\s+it\s+say|says?))\s+(.+)',
        ask, re.I)
    if m:
        clean = re.sub(r'[\?\.\!]+$', '', m.group(1)).strip()
        # Where to look isn't part of the words to find: "scripts on this page" is "scripts"
        clean = re.sub(r'\s+(?:on|in)\s+(?:the\s+|this\s+|my\s+)?(?:screen|page|window|site|app|document|tab)$', '',
                       clean, flags=re.I).strip()
        clean = re.sub(r'\s+(?:here|on\s+screen)$', '', clean, flags=re.I).strip()
        clean = re.sub(r'\s+(?:is|are)$', '', clean, flags=re.I).strip()       # "show me where the cart is"
        clean = re.sub(r'^(?:the|a|an)\s+', '', clean, flags=re.I).strip()
        return clean or None
    return None


def _norm_word(text: str) -> str:
    return re.sub(r'^[^A-Za-z0-9]+|[^A-Za-z0-9]+$', '', (text or '').lower())


def _word_rect(item: Item, target: str) -> Rect:
    """The box of `target` inside a longer item, from its per-word boxes; the item's own box if unknown."""
    words = getattr(item, "words", None) or []
    if not words or not target:
        return item.rect
    want = [w for w in (_norm_word(w) for w in target.split()) if w]
    if not want:
        return item.rect
    have = [_norm_word(w) for w, _ in words]
    for i in range(len(have) - len(want) + 1):                       # the exact run of words
        if have[i:i + len(want)] == want:
            rs = [r for _, r in words[i:i + len(want)]]
            return (min(r[0] for r in rs), min(r[1] for r in rs),
                    max(r[2] for r in rs), max(r[3] for r in rs))
    if len(want) == 1:                                              # one word containing it ("update" in "updates")
        for w, r in words:
            if want[0] in _norm_word(w):
                return r
    return item.rect


def _area(rect: Rect) -> int:
    return max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])


def _overlaps(a: Rect, b: Rect) -> bool:
    """True when two boxes are (nearly) the same place: they share most of the smaller one,
    or one holds the other's centre."""
    if _area(a) == 0 or _area(b) == 0:
        return False
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    if inter >= 0.5 * min(_area(a), _area(b)):
        return True
    cx, cy = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
    if a[0] <= cx <= a[2] and a[1] <= cy <= a[3]:
        return True
    cx, cy = (a[0] + a[2]) // 2, (a[1] + a[3]) // 2
    return b[0] <= cx <= b[2] and b[1] <= cy <= b[3]


def _dedupe(items: List[Item]) -> List[Item]:
    """One item per place: the same text in boxes that overlap collapses to the smallest (most precise) one.
    Two different controls that merely overlap (one inside another) are kept. The order stays the best match first."""
    kept: List[Item] = []
    for item in items:
        dup = next((k for k in kept
                    if item.name and k.name
                    and (item.name.lower() in k.name.lower() or k.name.lower() in item.name.lower())
                    and _overlaps(item.rect, k.rect)), None)
        if dup is None:
            kept.append(item)
        elif _area(item.rect) < _area(dup.rect):
            kept[kept.index(dup)] = item
    return kept


def find_exact_text_items(ask: str, items: List[Item]) -> List[Item]:
    """Items whose name contains the exact text queried, case-insensitively.
    Most specific first (a control literally named it, then the shortest name); each item's box is narrowed to
    just the matched word(s) when its per-word boxes say where that is."""
    target = extract_text_query(ask)
    if not target or len(target) < 2:
        return []
    low_target = target.lower()
    matches = [i for i in items if low_target in i.name.lower()]
    matches.sort(key=lambda i: (0 if i.name.lower() == low_target else 1, len(i.name)))
    narrowed = [replace(i, rect=_word_rect(i, target)) for i in matches]
    narrowed = [i for i in narrowed if i.kind != "Document"]  # the whole page is not a thing to circle
    return _dedupe(narrowed)


def describe(items: List[Item]) -> str:
    """The list as the AI reads it: "12. Button: Print"."""
    more = lambda i: " (greyed out)" if i.off else " (the cursor is in it)" if i.cursor else f" ({i.value})" if i.value and i.kind in ("Slider", "Button", "CheckBox") else ""
    return "\n".join(f"{i.n}. {i.kind}: {i.name[:90]}{more(i)}" for i in items)


def pick_messages(ask: str, items: List[Item], window: str = "") -> List[Dict[str, Any]]:
    where = f' The window in front is "{window}".' if window else ""
    return [
        {"role": "system", "content": (
            "You help someone find things on their computer screen. You get a numbered list of what's on screen "
            "(buttons, links, labels, text), and what they're looking for, in their own words." + where + " "
            "Pick the item they mean; think about synonyms (the clock shows the time, the network button is Wi-Fi). "
            "If they ask about several things, pick one item for each, in the order they asked (at most 4). "
            "Reply with only JSON: {\"n\": [<number>, ...]} or {\"n\": []} if nothing in the list is it.")},
        {"role": "user", "content": f"Looking for: {ask}\n\nOn screen:\n{describe(items)}"},
    ]


def _json(text: str) -> Optional[dict]:
    """The JSON object in a reply (models wrap it in code fences or words); nested objects and lists allowed."""
    text = text or ""
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            if depth == 0:
                try:
                    data = json.loads(text[start:i + 1])
                    if isinstance(data, dict):
                        return data
                except ValueError:
                    pass
                break
        start = text.find("{", start + 1)
    return None


def parse_pick(text: str, count: int) -> List[int]:
    """The numbers picked, in order, each once, only ones in the list. Takes {"n": 3} or {"n": [3, 7]}."""
    data = _json(text)
    if not data:
        return []
    raw = data.get("n")
    raw = raw if isinstance(raw, list) else [raw]
    out: List[int] = []
    for n in raw:
        try:
            n = int(n)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= count and n not in out:
            out.append(n)
    return out[:4]


def parse_boxes(text: str, width: int, height: int, origin=(0, 0)) -> List[Tuple[Rect, str]]:
    """Gemini's boxes, in order: {"items": [{"box_2d": [...], "label": "..."}]} (or one {"box_2d": ...})."""
    data = _json(text)
    if not data or data.get("found") is False:
        return []
    entries = data.get("items") if isinstance(data.get("items"), list) else [data]
    out = []
    for e in entries[:4]:
        if isinstance(e, dict):
            rect = _box(e.get("box_2d"), width, height, origin)
            if rect:
                out.append((rect, str(e.get("label") or "")))
    return out


def parse_box(text: str, width: int, height: int, origin=(0, 0)) -> Optional[Rect]:
    """One box ([ymin, xmin, ymax, xmax], 0-1000 of the picture) -> screen pixels. None if it found nothing."""
    found = parse_boxes(text, width, height, origin)
    return found[0][0] if found else None


def _box(box, width: int, height: int, origin) -> Optional[Rect]:
    try:
        y0, x0, y1, x1 = [float(v) for v in box]
    except (TypeError, ValueError):
        return None
    if not (0 <= x0 < x1 <= 1000 and 0 <= y0 < y1 <= 1000):
        return None
    ox, oy = origin
    return (round(ox + x0 / 1000 * width), round(oy + y0 / 1000 * height),
            round(ox + x1 / 1000 * width), round(oy + y1 / 1000 * height))


def png_for_ai(image, longest: int = 1600) -> bytes:
    """The screenshot, shrunk (fast, and inside free-tier limits). The box comes back as 0-1000, so no scale to keep."""
    small = image.copy()
    small.thumbnail((longest, longest))
    buf = io.BytesIO()
    small.save(buf, "PNG")
    return buf.getvalue()


def _found(rects, labels, how) -> Dict[str, Any]:
    return {"found": True, "rects": rects, "rect": rects[0], "labels": labels, "label": ", ".join(labels),
            "how": how, "message": ""}


def find(ask: str, snap: Snapshot, llm, use_picture: bool = True, on_status=None) -> Dict[str, Any]:
    """{"found": bool, "rects": [(l, t, r, b), ...] in the order asked, "rect": the first, "labels", "label",
    "how": "list" | "picture" | "", "message": str}"""
    ask = ask.strip()
    if not ask:
        return {"found": False, "rects": [], "rect": None, "labels": [], "label": "", "how": "",
                "message": "Type what you're looking for."}
    # The AI answers with the numbers it was shown, and a pick is looked up by position: a list filtered by the
    # caller kept its old numbers, so "76" took the item after the one meant (2026-11-16: a bookmark was clicked
    # instead of Amazon's search box). Numbered 1..n here, whatever the caller did.
    if any(item.n != k for k, item in enumerate(snap.items, 1)):
        snap = replace(snap, items=[replace(item, n=k) for k, item in enumerate(snap.items, 1)])

    unavailable: Optional[LLMUnavailable] = None
    if snap.items:
        exact = find_exact_text_items(ask, snap.items)
        if exact:
            return _found([i.rect for i in exact[:4]], [i.name for i in exact[:4]], "text")
        try:
            msg, route = llm.complete(pick_messages(ask, snap.items, snap.window), max_tokens=40, temperature=0,
                                      timeout=PICK_TIMEOUT_S)
            picked = parse_pick(msg.get("content") or "", len(snap.items))
            logger.info("Picked %s for %r (%s)", picked, ask, route)
            if picked:
                items = _dedupe([snap.items[n - 1] for n in picked])
                items = [i for i in items if i.kind != "Document"]  # the whole page is not a thing to circle
                if items:
                    return _found([i.rect for i in items], [i.name for i in items], "list")
        except LLMUnavailable as e:
            unavailable = e
            logger.warning("Picking from the list failed: %s", e)
        except Exception as e:
            logger.warning("Picking from the list failed: %s", e)

    if use_picture and snap.image is not None and getattr(llm, "gemini_key", ""):
        if on_status:
            on_status("Looking closer…")
        prompt = (f"Find {ask} in this screenshot of a computer screen. If several things are asked for, find "
                  "each, in the order asked (at most 4). Reply with only JSON: "
                  '{"found": true, "items": [{"box_2d": [ymin, xmin, ymax, xmax], "label": "what it is"}]} with box_2d '
                  'normalized to 0-1000, or {"found": false} if it isn\'t on screen.')
        try:
            text = llm.look(png_for_ai(snap.image), prompt, models=VISION_MODELS)
            boxes = parse_boxes(text, snap.image.width, snap.image.height, snap.origin)
            if boxes:
                return _found([b[0] for b in boxes], [b[1] or ask for b in boxes], "picture")
        except Exception as e:
            logger.warning("Looking at the picture failed: %s", e)

    if unavailable is not None:                    # no AI answered: saying "not on screen" would be wrong
        return {"found": False, "rects": [], "rect": None, "labels": [], "label": "", "how": "",
                "message": str(unavailable)}
    return {"found": False, "rects": [], "rect": None, "labels": [], "label": "", "how": "",
            "message": f"I couldn't find {ask} on your screen. Try other words, or open the window it's in first."}
