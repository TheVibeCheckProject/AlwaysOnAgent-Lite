"""What's on screen, as a numbered list of things with their exact boxes (for "Where is…?", core/point_me.py).

Borrowed and trimmed from the owner's AgentComputerUse project (screen.py, ocr.py):
- Windows' accessibility list (UI Automation) of the window in front and of the taskbar: every button, link, tab
  and label with its name and box. Exact, and fast (~0.3 s for the taskbar).
- Windows' built-in text recognition (OCR) over a screenshot, for text the accessibility list doesn't name (pictures
  of text, custom-drawn apps). OCR text already inside a named item is dropped as a duplicate.
Everything is in real screen pixels: the reading thread is made DPI-aware (125%, 150% and 4K screens).
"""
from __future__ import annotations

import asyncio
import ctypes
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from core.profile_questions import is_password_label

logger = logging.getLogger("ScreenRead")

Rect = Tuple[int, int, int, int]          # left, top, right, bottom

# Kinds worth pointing at. Panes, groups and windows are containers: they'd swamp the list
KINDS = {"Button", "SplitButton", "Hyperlink", "MenuItem", "MenuBar", "TabItem", "ListItem", "TreeItem", "CheckBox",
         "RadioButton", "ComboBox", "Edit", "Text", "Image", "Header", "HeaderItem", "Slider", "Spinner", "Document",
         "ToolBar", "StatusBar", "Thumb", "DataItem", "Hyperlink", "AppBar", "SemanticZoom"}
AGAIN_S = 0.4                  # before reading a list that broke off once more
READ_BUDGET = 3000                        # elements visited per window, so a huge page can't stall it
READ_SECONDS = 2.0                        # and time: an editor's tree took 6 s whole (2026-11-11); the main controls
                                          # come early in the walk, and the answer must be ready by the time they've typed
MAX_ITEMS = 450
SWITCHES = {"Button", "CheckBox"}                          # asked whether they're on or off
CAN_BE_OFF = {"Button", "SplitButton", "MenuItem"}        # asked whether they're greyed out; asking takes time


@dataclass
class Item:
    kind: str
    name: str
    rect: Rect
    source: str = "uia"                   # uia | ocr
    n: int = 0
    words: List[Tuple[str, Rect]] = field(default_factory=list)   # per-word text + box, when known (OCR)
    value: str = ""                                                # the text in a text box (OCR), "at 40%", "on" or "off"
    cursor: bool = False                   # the text box what they type goes into now
    off: bool = False                      # greyed out: it can't be clicked yet
    ctrl: object = field(default=None, compare=False, repr=False)  # the UIA element behind it, when known (injected)

    def center(self) -> Tuple[int, int]:
        return (self.rect[0] + self.rect[2]) // 2, (self.rect[1] + self.rect[3]) // 2


@dataclass
class Snapshot:
    items: List[Item] = field(default_factory=list)
    image: object = None                  # the screenshot (PIL), for the picture fallback
    origin: Tuple[int, int] = (0, 0)      # where the screenshot's top-left is on screen
    window: str = ""                      # the window in front, by name
    window_rect: Optional[Rect] = None    # and its box, when Windows says
    hwnd: int = 0                         # and its number to Windows
    seconds: float = 0.0


def dpi_aware_thread() -> None:
    """Real pixels in this thread (per-monitor v2), whatever the process is."""
    try:
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass


def _clean(name: str) -> str:
    # Windows draws its icons as letters no font has a name for: "\ue994" isn't what the volume button is called
    name = re.sub("[\ue000-\uf8ff]", "", name or "")
    return " ".join(name.replace("​", "").replace("‎", "").replace("‏", "").split())


def _mark_cursor(items: List[Item]) -> None:
    """Which text box has the typing cursor: a new folder's name, waiting to be typed, looks like any other name."""
    import uiautomation as auto
    try:
        c = auto.GetFocusedControl()
        if c is None or c.ControlTypeName != "EditControl":
            return
        r = c.BoundingRectangle
        for i in items:
            i.cursor = i.kind == "Edit" and i.rect == (r.left, r.top, r.right, r.bottom)
    except Exception as e:
        logger.info("Couldn't tell where the cursor is: %s", e)


def _switch_at(c) -> str:
    """"on" or "off" for a switch or a tick box, "" for an ordinary button."""
    try:
        p = c.GetTogglePattern()
        return {0: "off", 1: "on"}.get(p.ToggleState, "") if p else ""
    except Exception:
        return ""


def _slider_at(c) -> str:
    """Where a slider stands: "at 0%"."""
    try:
        p = c.GetRangeValuePattern()
        return f"at {100 * (p.Value - p.Minimum) / (p.Maximum - p.Minimum):.0f}%"
    except Exception:
        return ""


_line = threading.local()


def connect() -> None:
    """This thread's line to Windows' list of what's on screen, open until the thread ends. It used to be closed after
    every reading; with an earlier reading still in use, as in every lesson, File Explorer then gave a third of its
    things the next time, and everything after that failed (2026-12-30, the owner's laptop; the same in 1.1.0)."""
    import uiautomation as auto
    if getattr(_line, "open", None) is None:
        _line.open = auto.UIAutomationInitializerInThread()


def _walk_well(root) -> List[Item]:
    """The window's list. When it broke off (something in it went away meanwhile), it's read once more, and the fuller one counts."""
    broke: List[bool] = []
    items = _walk(root, broke=broke)
    if broke:
        time.sleep(AGAIN_S)
        items = max(items, _walk(root), key=len)
    return items


def _walk(root, budget: int = READ_BUDGET, seconds: float = READ_SECONDS, broke: Optional[List[bool]] = None) -> List[Item]:
    import uiautomation as auto

    items: List[Item] = []
    visited = 0
    stop_at = time.time() + seconds
    walk = auto.WalkControl(root, maxDepth=50)
    while True:
        try:
            c, _depth = next(walk)
        except StopIteration:
            break
        except Exception as e:            # one that vanished (a menu closing) must not cost the rest of the list
            logger.info("The accessibility list broke off after %d things: %s", len(items), e)
            if broke is not None:
                broke.append(True)
            break
        visited += 1
        if visited > budget or time.time() > stop_at:
            break
        try:
            kind = c.ControlTypeName.replace("Control", "")
            if kind not in KINDS:
                continue
            name = _clean(c.Name)
            if not name or c.IsOffscreen:
                continue
            r = c.BoundingRectangle
            if r.right - r.left < 3 or r.bottom - r.top < 3:
                continue
            items.append(Item(kind, name, (r.left, r.top, r.right, r.bottom), ctrl=c,
                              off=kind in CAN_BE_OFF and not c.IsEnabled,
                              value=_slider_at(c) if kind == "Slider" else _switch_at(c) if kind in SWITCHES else ""))
        except Exception:
            continue                      # an element that vanished while reading
    return items


def _ocr(img, origin: Tuple[int, int]) -> List[Item]:
    from PIL import Image
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    rgba = img.convert("RGBA")
    r, g, b, a = rgba.split()
    writer = DataWriter()
    writer.write_bytes(Image.merge("RGBA", (b, g, r, a)).tobytes())          # Windows wants BGRA
    bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8,
                                                    img.width, img.height)

    async def recognize():
        return await OcrEngine.try_create_from_user_profile_languages().recognize_async(bitmap)

    result = asyncio.run(recognize())
    ox, oy = origin
    out = []
    for line in result.lines:
        boxes = [w.bounding_rect for w in line.words]
        if not boxes:
            continue
        left, top = min(b.x for b in boxes), min(b.y for b in boxes)
        right, bottom = max(b.x + b.width for b in boxes), max(b.y + b.height for b in boxes)
        words = [(_clean(w.text), (int(w.bounding_rect.x + ox), int(w.bounding_rect.y + oy),
                                    int(w.bounding_rect.x + w.bounding_rect.width + ox),
                                    int(w.bounding_rect.y + w.bounding_rect.height + oy)))
                 for w in line.words if _clean(w.text)]
        out.append(Item("Text", _clean(line.text), (int(left + ox), int(top + oy), int(right + ox), int(bottom + oy)),
                        "ocr", words=words))
    return out


def _inside(point: Tuple[int, int], r: Rect) -> bool:
    return r[0] <= point[0] <= r[2] and r[1] <= point[1] <= r[3]


def merge(uia: List[Item], ocr: List[Item]) -> List[Item]:
    """The accessibility items, plus OCR lines that aren't just the text of one of them. Numbered from 1."""
    items = list(uia)
    seen = {(i.name.lower(), i.rect) for i in items}
    for line in ocr:
        if not line.name:
            continue
        low = line.name.lower()
        dup = next((i for i in uia
                    if _inside(line.center(), i.rect) and (low in i.name.lower() or i.name.lower() in low)), None)
        if dup is not None:
            if not dup.words and line.words:          # the OCR line's word boxes land on the named item
                dup.words = line.words
            continue
        if (low, line.rect) not in seen:
            items.append(line)
            seen.add((low, line.rect))
    # Same name and box twice (nested controls): keep one
    unique, keys = [], set()
    for i in items:
        key = (i.name.lower(), i.rect)
        if key not in keys:
            keys.add(key)
            unique.append(i)
    unique = unique[:MAX_ITEMS]
    for n, i in enumerate(unique, 1):
        i.n = n
    return unique


def _attach_values(items: List[Item]) -> None:
    """Each UIA text box gets the text it holds now, read from the OCR inside its box.

    A box's value is the OCR text whose centre sits inside the box. Password
    boxes get nothing: a password is never stored. This is only the OCR reading,
    so a value the OCR cannot see reads as empty.
    """
    for item in items:
        if item.kind not in ("Edit", "ComboBox") or item.source != "uia":
            continue
        if item.value:
            continue
        if is_password_label(item.name or ""):
            continue  # never store a password (a whole-word "PIN" only: not "Shipping address")
        inside = [t for t in items
                  if t.kind == "Text" and t.source == "ocr" and _inside(t.center(), item.rect)]
        inside.sort(key=lambda t: (t.rect[1], t.rect[0]))
        if inside:
            item.value = " ".join(t.name for t in inside if t.name).strip()


_BAR = "LiteNeonBar"                      # neon_bar.py's window class
_front = 0                                # the window that was in front at the last reading


def _not_our_bar(top):
    """The window in front; when that's Lite's own bar, the one the person was in when they opened it, and the bar's
    box. Without this a reading while the bar shows was of the bar itself (2026-12-29: "Attach" was right, the window
    was made big, and then the AI was asked about a screen without the window)."""
    global _front
    if top is None or top.ClassName != _BAR:
        _front = (top.NativeWindowHandle or 0) if top is not None else 0
        return top, None
    import uiautomation as auto
    r, u32, H = top.BoundingRectangle, ctypes.windll.user32, ctypes.c_void_p
    if _front and u32.IsWindowVisible(H(_front)) and not u32.IsIconic(H(_front)):
        top = auto.ControlFromHandle(_front) or top
    return top, (r.left, r.top, r.right, r.bottom)


def snapshot(use_ocr: bool = True, on_captured=None) -> Snapshot:
    """Reads the screen now: the window in front, the taskbar, and OCR of the main screen. The window in front and
    the screenshot come first, then `on_captured()` is called, so the chat bar can appear without being in the
    picture or becoming "the window in front"; the slower reading happens after."""
    import uiautomation as auto
    from PIL import ImageGrab

    start = time.time()
    dpi_aware_thread()
    snap = Snapshot()
    uia: List[Item] = []
    connect()
    top = bar = None
    try:
        front = auto.GetForegroundControl()
        top, bar = _not_our_bar(front.GetTopLevelControl() if front is not None else None)
    except Exception as e:
        logger.warning("Finding the window in front failed: %s", e)
    try:
        snap.image = ImageGrab.grab()
    except Exception as e:
        logger.warning("Screenshot failed: %s", e)
    if on_captured:
        on_captured()
    try:
        if top is not None:
            snap.window = _clean(top.Name)
            snap.hwnd = top.NativeWindowHandle or 0
            r = top.BoundingRectangle
            if r.right > r.left and r.bottom > r.top:
                snap.window_rect = (r.left, r.top, r.right, r.bottom)
            uia += _walk_well(top)
            _mark_cursor(uia)
    except Exception as e:
        logger.warning("Reading the accessibility list failed: %s", e)
    try:                              # on its own: the window in front closing mustn't cost the taskbar too
        taskbar = auto.PaneControl(searchDepth=1, ClassName="Shell_TrayWnd")
        if taskbar.Exists(0, 0):
            uia += _walk(taskbar, budget=400, seconds=0.6)
    except Exception as e:
        logger.warning("Reading the taskbar failed: %s", e)
    ocr: List[Item] = []
    if use_ocr and snap.image is not None:
        try:
            ocr = [i for i in _ocr(snap.image, snap.origin) if bar is None or not _inside(i.center(), bar)]
        except Exception as e:
            logger.warning("OCR failed: %s", e)
    snap.items = merge(uia, ocr)
    _attach_values(snap.items)
    snap.seconds = time.time() - start
    return snap


def ocr_screen() -> List[Item]:
    """OCR of the screen now (the re-reader): the text showing, with boxes.

    Used when something needs to be read again after a change or a scroll:
    OCR reads the screen image for that. It does NOT re-walk the UIA
    accessibility tree. (UIA is read once and injected; OCR re-reads text.)
    """
    from PIL import ImageGrab

    dpi_aware_thread()
    try:
        image = ImageGrab.grab()
    except Exception as e:
        logger.warning("Screenshot for OCR failed: %s", e)
        return []
    try:
        return _ocr(image, (0, 0))
    except Exception as e:
        logger.warning("OCR re-read failed: %s", e)
        return []


def read_form_fields(browser) -> List[Item]:
    """Every Edit / ComboBox in the browser window, in ONE bulk cached read.

    One CacheRequest + FindAllBuildCache fetches Name, BoundingRectangle
    and ControlType (and the Value + ScrollItem patterns) for every input
    in the browser window in a single cross-process call -- no
    element-by-element tree walk, no property read per element. Below-fold
    fields are in this read too, with real off-screen rects (for the test
    form: Company and Nickname arrive with rects below the viewport), so
    the caller scrolls each field into view through its own element and
    there is no discover pass. The cached BoundingRectangle comes back as
    (x, y, width, height), not (left, top, right, bottom). Returns []
    when the bulk read is unavailable (then the caller falls back to the
    snapshot passed to do()).
    """
    try:
        import comtypes.client
        import uiautomation as auto
    except Exception:
        return []
    try:
        uia = comtypes.client.GetModule("UIAutomationCore.dll")
        factory = comtypes.client.CreateObject(
            "{ff48dba4-60ef-4201-aa87-54103eef594e}",
            interface=uia.IUIAutomation)
        cache = factory.CreateCacheRequest()
        cache.AddProperty(30005)  # Name
        cache.AddProperty(30001)  # BoundingRectangle
        cache.AddProperty(30003)  # ControlType
        cache.AddPattern(10002)   # ValuePattern (the text in the box)
        cache.AddPattern(10017)   # ScrollItemPattern (scroll into view)
        edit = factory.CreatePropertyCondition(30003, 50004)    # Edit
        combo = factory.CreatePropertyCondition(30003, 50003)   # ComboBox
        cond = factory.CreateOrCondition(edit, combo)
        # Scoped to the browser window only: Descendants of its subtree,
        # never the whole desktop tree. (AutomationElementMode_None is not
        # reachable through this comtypes wrapper -- the bulk read is
        # ~45 ms without it, so it is not needed.)
        found = browser.Element.FindAllBuildCache(4, cond, cache)
        items: List[Item] = []
        for i in range(found.Length):
            el = found.GetElement(i)
            try:
                name = el.GetCachedPropertyValue(30005)
                raw = el.GetCachedPropertyValue(30001)
                ctype = el.GetCachedPropertyValue(30003)
            except Exception:
                continue
            if not name:
                continue
            try:
                x, y, w, h = (float(v) for v in raw)
            except Exception:
                continue
            if w < 3 or h < 3:
                continue
            rect = (int(x), int(y), int(x + w), int(y + h))
            kind = "ComboBox" if ctype == 50003 else "Edit"
            try:
                ctrl = (auto.ComboBoxControl(element=el) if kind == "ComboBox"
                        else auto.EditControl(element=el))
            except Exception:
                ctrl = None
            items.append(Item(kind, str(name), rect, ctrl=ctrl))
        items.sort(key=lambda it: (it.rect[1], it.rect[0]))
        return items
    except Exception:
        return []
