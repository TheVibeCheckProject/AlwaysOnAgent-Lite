""""Where is…?" on the desktop: the hotkey, the neon bar (core/neon_bar.py), and the plane's overlay (core/overlay.py).

run.py makes one PointMeUI after its windows exist and stops it on exit. Windows-only.
"""
from __future__ import annotations

import concurrent.futures
import ctypes
import logging
import re
import sys
import threading
import time
from typing import Dict, Optional, Tuple

from core import apps, doer, explain, files, places, point_me, report, screen_read, understand, windows
from core.config import CONFIG_DIR, editing_config, load_config
from core.help_page import Help, wanted as wants_help
from core.hotkey import SPARE, GlobalHotkey
from core.llm import LiteLLM, LLMUnavailable
from core.my_lessons import Lessons
from core.neon_bar import NeonBar
from core.note_buttons import NoteButtons
from core.overlay import Overlay
from core.plane_button import PlaneButton
from core.starter_lessons import Starters
from core.teach import Teacher
from core.tour import Tour, _user32, keys_said, take_front, theirs_in_front
from core.voice import VOICE

logger = logging.getLogger("PointMeUI")
SAID_S, READ_A_S = 2.5, 14.0                                   # a note that only says it's done: up this long, and more for more letters
NEEDS_AI = {"write", "click", "type_in", "find", "search"}    # steps that ask the AI on the way


def _agreed() -> bool:
    return bool((load_config().get("point_me") or {}).get("agreed"))


def _agree() -> None:
    with editing_config() as cfg:
        pm = dict(cfg.get("point_me") or {})
        pm["agreed"] = True
        cfg["point_me"] = pm


def _setting(name: str, value) -> None:
    with editing_config() as cfg:
        cfg["point_me"] = {**(cfg.get("point_me") or {}), name: value}


# "Tell the maker", "report a problem", "send feedback": the report opens (core/report.py)
_TELL = re.compile(r"(?i)^(?:(?:please|can i|how do i|i want to|i'd like to|i need to|let me)\s+)*(?:"
                   r"(?:tell|message|contact|email|write(?:\s+to)?|talk\s+to)\s+(?:the|your|lite'?s?)\s+(?:maker|developer|creator|owner)s?|"
                   r"(?:report|send)\s+(?:a\s+|an\s+|some\s+)?(?:problem|bug|issue|mistake|feedback)(?:\s+(?:with|about|to|in)\s+"
                   r"(?:lite|the\s+maker|this\s+app|you))?|give\s+(?:you\s+)?feedback|(?:lite|this\s+app)\s+(?:is\s*n'?t\s+working|"
                   r"does\s*n'?t\s+work|is\s+broken)(?:\s+right)?)\s*[.!?]*$")


def _mouse_now() -> Optional[Tuple[int, int]]:
    """Where the mouse is, in real pixels, leaving this thread's own idea of pixels as it was."""
    u32 = ctypes.WinDLL("user32")
    u32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    u32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    was = u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        return doer._cursor()
    finally:
        u32.SetThreadDpiAwarenessContext(was)


class PointMeUI:
    def __init__(self):
        self.bar: Optional[NeonBar] = None
        self.hotkey: Optional[GlobalHotkey] = None
        self.overlay = Overlay()
        self._snap: Optional[concurrent.futures.Future] = None     # the screen as it was when the hotkey was pressed
        self._mouse: Optional[Tuple[int, int]] = None              # and what they were pointing at: "what's this?"
        self.lessons = Lessons(CONFIG_DIR / "lessons")
        self.starters = Starters()
        self.overlay.buttons = NoteButtons()
        self.teacher = Teacher(self.overlay, lambda: screen_read.snapshot(True), lessons=self.lessons, voice=VOICE,
                               buttons=self.overlay.buttons, trouble=report.remember)
        self._button_on, self._asked_at = True, float("-inf")
        self.button: Optional[PlaneButton] = None                  # the plane at the edge of the screen
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        self.asking = False
        self._front = 0                                            # the app they were in when the bar opened
        self.help = Help(self)                                     # "help"
        self.tour = Tour(self)                                     # "Meet your agent's plane"

    def setup(self) -> bool:
        """Starts the (hidden) bar and registers the hotkey. False if the feature is off or not on Windows."""
        cfg = load_config().get("point_me") or {}
        if not cfg.get("enabled", True) or sys.platform != "win32":
            return False
        self.bar = NeonBar(self.ask, lambda: self.tour.showing or _agreed(), _agree,
                            suggest=lambda: [f"How do I {g}?" for g in self.lessons.names() or self.starters.names()])
        self.bar.start()
        apps.warm_up()                     # the Start menu's apps, read now so "open Notepad" doesn't wait for them
        self._start_hotkey(cfg)
        at = cfg.get("button_at")
        at = tuple(at) if isinstance(at, list) and len(at) == 2 and all(isinstance(v, int) for v in at) else None
        self.button = PlaneButton(self.on_button, self._button_away, lambda at: _setting("button_at", list(at)), at)
        self.button.start()
        return True

    def _start_hotkey(self, cfg: Dict) -> None:
        """Their shortcut, or the first spare one nobody has: another app may have taken it (Claude Desktop uses
        Ctrl + Alt + Space too). When it isn't the one they know, a note in the app says so, once."""
        wanted = (cfg.get("hotkey") or "ctrl+alt+space").replace(" ", "").lower()
        for combo in dict.fromkeys([wanted, "ctrl+alt+space", *SPARE]):
            try:
                hotkey = GlobalHotkey(combo, self.on_hotkey)
            except ValueError as e:
                logger.warning("The Where is…? hotkey setting isn't usable: %s", e)
                continue
            if hotkey.start():
                self.hotkey = hotkey
                break
        now, told = self.hotkey.combo if self.hotkey else "", cfg.get("hotkey_told") or wanted
        if now == told:
            return
        _setting("hotkey_told", now or "none")
        if not now and told == "none":
            return
        from core.memory import MemoryDB
        if now == wanted:
            MemoryDB().add_proactive_notice(subject=f"Your shortcut is {keys_said(now)} again", kind="notice",
                                            content="Press it anywhere to ask about your screen.")
        elif now:
            MemoryDB().add_proactive_notice(
                subject=f"Your shortcut is now {keys_said(now)}", kind="notice",
                content=f"Another app is using {keys_said(wanted)}. Press the new one anywhere to ask about your screen.")
        else:
            MemoryDB().add_proactive_notice(
                subject="The keyboard shortcut isn't working", kind="notice",
                content=f"Other apps are using {keys_said(wanted)} and the spare ones. Click Lite's button at the edge "
                        "of your screen instead.")

    def keys(self) -> str:
        """The shortcut that works right now, for the screen: "Ctrl + Alt + Space". Empty when there's none."""
        return keys_said(self.hotkey.combo) if self.hotkey else ""

    def stop(self) -> None:
        self.help.close()
        self.tour.stop()
        self.teacher.stop()
        if self.hotkey:
            self.hotkey.stop()
        if self.button:
            self.button.stop()

    def _button_away(self) -> bool:
        """Whether the plane at the edge should be out of sight: the bar or a lesson is up, or it's switched off in
        Settings (looked up every few seconds, so the switch works at once)."""
        if time.monotonic() - self._asked_at > 3:
            self._asked_at = time.monotonic()
            pm = load_config().get("point_me") or {}
            self._button_on = bool(pm.get("enabled", True) and pm.get("button", True))
        if self.button:
            self.button.over_all = self.tour.hide_button is False
        if self.tour.hide_button is not None:
            return self.tour.hide_button or not self._button_on
        return not self._button_on or self.bar.visible or self.teacher.busy() or self.help.open

    def on_button(self) -> None:
        """The plane was clicked. The mouse is on the plane then, not on what they're wondering about."""
        if self.tour.clicked():
            return
        self.open_bar()
        self._mouse = None

    def on_hotkey(self) -> None:
        if not self.tour.clicked():
            self.open_bar()

    def back_in_front(self) -> None:
        """The app they were in before the bar opened gets the keyboard back."""
        if self._front:
            u32 = _user32()
            if u32.IsWindow(self._front) and not u32.IsIconic(self._front):
                take_front(u32, self._front)

    def open_bar(self, text: str = "") -> None:
        """text: something to start with (an example from the help page)."""
        self.teacher.stop()                # asking something new ends the lesson they were in
        self.help.close()
        if self.bar.visible:
            self.bar.hide()
            return
        captured = threading.Event()
        # The screen is read as it is now, before the bar covers anything; the slow part carries on while they type
        self._snap = self._pool.submit(screen_read.snapshot, True, captured.set)
        self._mouse, self._front = _mouse_now(), theirs_in_front()
        captured.wait(1.5)
        self.bar.show(text)

    def button_wanted(self) -> bool:
        """Whether the plane waits at the edge of the screen: it can be switched off in Settings."""
        self._asked_at = float("-inf")
        self._button_away()
        return self._button_on

    def ask(self, text: str, plane_xy: Tuple[int, int]) -> None:
        """Called by the bar (in a worker thread) on Enter, with where the bar's plane is on screen."""
        if self.tour.showing:                                       # its example: the tour answers it
            return self.tour.asked(plane_xy)
        if wants_help(text):                                        # before anything else: it works with no AI key too
            self.tour.went("help")
            return self.help.show(plane_xy, self.keys())
        if _TELL.match(places.tidy(text)):                          # and so does this
            return self._tell_the_maker()
        self.asking = True
        try:
            self._ask(text, plane_xy)
            self.tour.went("failed" if getattr(self.bar, "said", "") == "bad" else "done")
        finally:
            self.asking = False

    def _tell_the_maker(self) -> None:
        if self.teacher.tell is None:
            return self.bar.status("It's in Lite's Settings, near the bottom.")
        self.bar.hide()
        self.teacher.tell()

    def _confirm_lesson(self, original: str):
        return self.bar.choose(f'Same as “{original}”?', ["Yes, remember", "Start fresh"], stay_open=True)

    def _ask(self, text: str, plane_xy: Tuple[int, int]) -> None:
        cfg = load_config()
        llm = LiteLLM(gemini_key=cfg.get("gemini_api_key", ""), groq_key=cfg.get("groq_api_key", ""))
        meant = understand.understand(text, llm, self.starters, self.lessons, windows.sort_of_front(),
                                       confirm_lesson=self._confirm_lesson)
        if meant.want == "cancel":
            return
        saved = not llm.has_any_key() and meant.want == "teach" and self.lessons.find(meant.goal)
        logger.info("%r is taken as %s (%s)", text, list(meant), meant.by)
        if not llm.has_any_key() and not (saved or meant.starter or meant.want == "answer" or meant.want == "do" and not NEEDS_AI & {s["kind"] for s in meant.steps}):
            return self.bar.status("Add your free AI key in Lite's Settings first.", "bad")
        try:
            snap = self._snap.result(timeout=20) if self._snap else screen_read.snapshot()
        except Exception as e:
            logger.warning("Reading the screen failed: %s", e)
            return self.bar.status("I couldn't read your screen. Try again.", "bad")
        text = places.tidy(text)                                    # "how do ii see teh desktop"
        if meant.want == "teach":                                   # the plane shows them each click, and they do it
            return self._teach(meant.goal if meant.starter is None else meant.starter["goal"], snap, llm, plane_xy, meant.starter)
        if meant.want == "explain":
            return self._explain(text, snap, llm, plane_xy)
        if meant.want == "answer":                                  # "how many cups in a quart?"
            self.bar.launch()
            return self.teacher.show(None, meant.text, plane_xy)
        if meant.want == "do":                                      # up to three steps, reading the screen between them
            # The bar's plane lifts off inside run(), once any question in the bar ("Notepad or Sticky Notes?") is
            # answered: lifting off now would hide the question
            message, ok = doer.run(meant.steps, snap, llm, self.overlay, self.bar, plane_xy,
                                   read_screen=lambda: screen_read.snapshot(True))
            logger.info("Do %r: %s", meant.steps, message)
            return self._say(meant.steps, message, ok, plane_xy)
        # "find the wedding speech": may be a file. When a quick look doesn't see it here, they choose, rather than wait
        # half a minute for the AI to study a picture of the screen
        wanted, result = files.maybe(text), None
        if wanted:
            result = point_me.find(text, snap, llm, use_picture=False)
            if not result["found"] and result["message"].startswith("I couldn't find"):    # not "the AI is busy"
                pick = self.bar.choose("I don't see that on this screen. Is it a file?",
                                       ["Search my computer", "Look closer at the screen"])
                if pick is None:
                    return self.bar.status("Okay, I left it.")
                if pick == 0:
                    message, ok = doer.run([wanted], snap, llm, self.overlay, self.bar, plane_xy)
                    logger.info("Do %r: %s", [wanted], message)
                    return self.bar.status(message, "" if ok else "bad")
        if result is None or not result["found"]:
            result = point_me.find(text, snap, llm, on_status=lambda s: self.bar.status(s.rstrip("…"), "busy"))
        logger.info("Where is %r: %s (%s; screen read in %.1f s, %d items)", text, result["label"] or "not found",
                    result["how"], snap.seconds, len(snap.items))
        if result["found"]:
            self.bar.launch()                                       # the bar's plane lifts off...
            self.overlay.play(plane_xy, result["rects"])            # ...and the real one tours each, in order
        else:
            self.bar.status(result["message"], "bad")

    def _say(self, steps, message: str, ok: bool, plane_xy: Tuple[int, int]) -> None:
        """How it went. The bar is gone once Lite has touched the screen, and what was said in it then was never seen
        (2026-12-30: "remind me ..." seemed to do nothing), so it's a note instead: when it didn't work, and when nothing
        on the screen shows that it did."""
        self.bar.status(message, "" if ok else "bad")
        if doer.handed_back() and (not ok or message.endswith(doer.PICK_ONE) or not all(map(doer.shows_itself, steps))):
            self.teacher.show(None, message, plane_xy, SAID_S + len(message) / READ_A_S)

    def _teach(self, goal: str, snap: screen_read.Snapshot, llm, plane_xy: Tuple[int, int], starter=None) -> None:
        how = self.teacher.run(goal, snap, llm, plane_xy, self.bar, starter=starter)
        logger.info("Lesson %r: %s", goal, how)

    def _explain(self, text: str, snap: screen_read.Snapshot, llm, plane_xy: Tuple[int, int]) -> None:
        """"What's this?": a note beside what the mouse was on."""
        if self._mouse is None and not explain.about_the_page(text):
            keys = self.keys()
            return self.bar.status(f"Rest the mouse on it, press {keys}, and ask again." if keys else
                                   "I can't tell which thing you mean. Ask \"what does … do?\" with its name.", "bad")
        self.bar.status("Having a look", "busy")
        try:
            found = explain.explain(text, snap, self._mouse, llm)
        except LLMUnavailable as e:
            return self.bar.status(str(e), "bad")
        if found is None:
            return self.bar.status("I can't tell what that is. Rest the mouse on it, then ask again.", "bad")
        if not self.bar.visible:                                    # closed while it was thinking
            return
        rect, say = found
        self.bar.launch()
        self.teacher.show(rect, say, plane_xy)
