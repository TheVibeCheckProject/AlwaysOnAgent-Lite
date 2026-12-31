"""What does someone mean? An order is done, a question is taught, and "where is" is pointed at.

"Tell it what to do, or ask it to show you." People don't use the words we thought of, so no list of phrasings is ever
the last word here:

1. The words alone (core/doer.py, core/commands.py, core/places.py) settle the plain cases at once, with no AI. But only
   when what they came to is real: "open a notepad" once read as an app called "a notepad" (2026-12-30), and nothing
   checked whether there is one. `real()` does.
2. For everything else the AI is told what Lite can do and says which of those is meant ("make it hush" is "mute").
   It can only choose from that list; what it says is checked here before anything happens.
3. An order nothing on the list can do isn't refused: Lite shows them how.
4. With no AI, the words are all there is, and a lesson Lite came with is the next best thing.

What this can never come to: typing a password, submitting, or an address the person didn't say themselves.
"""
from __future__ import annotations

import datetime
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core import apps, commands, details, doer, explain, files, folders, places, remind, writing
from core.teach import lesson_goal, lesson_hoped_for

logger = logging.getLogger("Understand")

SAY_MOST = 220
FORBIDDEN = re.compile(r"(?i)\b(?:password|passcode|submit)\b")
# "Where is X": to be shown, never acted on (2026-11-16: "where is scripts on this page?" was guessed into a click)
WHERE = re.compile(r"(?i)^\s*(?:(?:hey|please|so|ok(?:ay)?)\s+)*(?:where\b|which\s+(?:one|button|icon)\b|"
                   r"how\s+(?:do|can|would)\s+i\s+(?:find|see|spot|locate)\s+(?:the|my|a)\s+(?:[\w\-]+\s+){0,3}(?:button|icon|symbol|menu|sign|logo)\b)")
# Looking for something: may be on the screen, may be a file or a place of the computer. Only ever those
LOOKING = re.compile(r"(?i)^\s*(?:can\s+you\s+(?:see|find|show|spot)|show\s+me|find|locate|point\s+(?:to|at|out)|circle|highlight|"
                     r"help\s+me\s+find|i\s+(?:can'?t|can\s?not)\s+(?:find|see))\b")
SAFE_TO_SHOW = {"place", "files", "show_app", "lookup"}
SAFE_TO_MOVE = {"scroll down", "scroll up", "top", "bottom", "zoom in", "find on page", "select all"}
SHORT = 9                      # words: past that there's more to an ask than a pattern sees ("I need to write a quick
                               # note, so could you launch that simple editor" was taken as a note, 2026-12-30)
# "I can't check live weather, but you can search for it": then that's what to do
_CANT_SAY = re.compile(r"(?i)\b(?:i\s+(?:cannot|can'?t|don'?t\s+have|am\s+(?:not\s+able|unable))|i'm\s+(?:not\s+able|unable)|as\s+an\s+ai)\b")
_LEARNING = re.compile(r"(?i)\b(?:help\s+(?:me|us)|teach|learn|assist|trying\s+to)\b")
# Asked how, however it's spelled ("can you teech me how to prnt this"): shown, never just done
_ASKS_HOW = re.compile(r"(?i)\b(?:t[eai]{1,3}ch\s+me|(?:sho?w|tell|learn)\s+me\s+(?:how|the\s+steps)|how\s+(?:to|do\s+(?:i|you|u)|can\s+i|does\s+one))\b")
_POLITE_END = re.compile(r"(?i)[\s,]+(?:please|pls|plz|for\s+me|thanks?(?:\s+you)?|thx|if\s+you\s+(?:can|could)|right\s+now|now|"
                         r"real\s+quick|quickly|ok(?:ay)?|(?:will|would|can|could)\s+(?:you|ya|u))[\s.!?]*$")
_WORDS_OF_THEIRS = re.compile(r"(?i)^(?:type|write|note|jot|put|enter|search|draft|compose)\b")


@dataclass
class Meant:
    """want: "do" (steps), "teach" (goal, maybe a starter lesson), "explain" or "where" (text), or "answer" (text: the answer)."""
    want: str
    steps: List[Dict[str, str]] = field(default_factory=list)
    goal: str = ""
    starter: Optional[Dict[str, Any]] = None
    text: str = ""
    by: str = "words"

    def __iter__(self):
        return iter((self.want, self.steps if self.want == "do" else self.goal if self.want == "teach" else self.text))


_KEYBOARD = {0x2010: "-", 0x2011: "-", 0x2018: "'", 0x2019: "'", 0x201c: '"', 0x201d: '"', 0xa0: " ", 0x202f: " ", 0x2009: " "}     # what phones and Word put in


def plain(text: str) -> str:
    """The ask without its manners: "can you open notepad for me please" is "open notepad". Words they want typed or
    searched for are left exactly as they are."""
    t = places.tidy(text).strip().rstrip(".!?").strip().translate(_KEYBOARD)
    bare = re.sub(r"(?i)^(?:(?:hey|hi|hello|ok|okay|so|just|now|please|pls|um+|uh+|lite)[\s,]+)*(?:(?:can|could|will|would)\s+(?:you|u)\s+)?"
                  r"(?:(?:please|pls|just)\s+)*", "", t)
    if _WORDS_OF_THEIRS.match(bare):
        return bare or t
    while (shorter := _POLITE_END.sub("", bare)) != bare and shorter.strip():
        bare = shorter
    return bare.strip() or t


# ---------------- is it real? ----------------

def real(step: Dict[str, str]) -> bool:
    """Whether a step is about something that's there: an app on this computer, a site Lite knows, an address they gave."""
    kind = step.get("kind")
    if kind == "unknown":
        return False
    if kind not in ("open", "goto"):
        return True
    target = step["target"]
    if doer._resolve_url(target)[0]:
        return True
    return kind == "open" and bool(apps.find(target, apps.installed()))


def by_hand(step: Dict[str, str], want: str) -> bool:
    """Whether "help me ..." asks to learn this one: "help me print this", "help me type a capital letter". Not "help me
    open my downloads", nor typing their own details."""
    return step["kind"] in ("command", "make_folder", "click", "press", "search") or (
        bool(re.match(r"(?i)(?:type|enter)\b", want)) and not details.named(step.get("text", "")))


def settled(steps: Optional[List[Dict[str, str]]], text: str) -> bool:
    """Whether what the words came to can be trusted without anyone reading the whole ask: it's about something real, and
    the ask is short and plain, or it's words to type exactly as they are."""
    if not steps or not all(map(real, steps)):
        return False
    if whole(text) or re.match(r"(?i)type\b", plain(text)) and steps[0]["kind"] in ("type", "type_in"):
        return True
    # "search for my tax papers": this page's search box, the web, or their files? The words don't say
    return len(plain(text).split()) <= SHORT and not (len(steps) == 1 and steps[0]["kind"] == "search")


def shows(step: Dict[str, str]) -> bool:
    return step["kind"] in SAFE_TO_SHOW or step["kind"] == "command" and step["command"] in SAFE_TO_MOVE


def whole(text: str) -> Optional[Dict[str, str]]:
    """A step from the parsers that only match when every word of the ask is accounted for."""
    t = plain(text)
    return commands.parse(t.lower()) or folders.parse(t) or remind.parse(t)


def by_words(text: str) -> Optional[List[Dict[str, str]]]:
    """The steps the words alone come to, or None."""
    one = whole(text)
    return [one] if one else doer.parse_steps(plain(text))


# ---------------- asking the AI ----------------

_PROMPT = """You decide what a person wants from Lite, a helper on their Windows computer. They typed an ask into its box. Many are older or new to computers: expect typing mistakes, vague words, and things called by the wrong name. Work out what they mean, not just what the words say.

What they want is one of these:
- "do": they're telling Lite to do something, however it's put ("open that", "I need a folder", "can you make it louder", or just "louder"), and THE LIST can do it.
- "teach": they ask how, or want to learn or be shown how; or they say something is wrong or hard ("nothing prints", "I can't hear"); or they want something done that nothing on THE LIST does (change a setting, connect something, remove a program).
- "where": they ask where something is on the screen, or want it pointed out.
- "explain": they ask what something on the screen is or means.
- "answer": a question or a chat that has nothing to do with their screen, which you can answer yourself for certain.
If they're telling, not asking how, and THE LIST can do it, it's always "do".

THE LIST: each kind of step, with what goes in it.
- command, with "command": one of these names
%(commands)s
- place, with "place": go to a place of the computer itself, one of: %(places)s. "desktop" gets every window out of the way so they see the desktop; "windows back" undoes that. The ones after "control panel" are pages of Windows' settings: only to open that page
- open, with "target": open an app, by the name Windows knows it by ("Notepad", "Calculator", "Paint", "Word")
- goto, with "target": open a website, by its plain name ("YouTube", "Gmail"), never an address you made up
- lookup, with "text": look something up on the web: news, weather, prices, opening hours, anything that changes or that you aren't sure of
- close, with "target": close an app that's open, by its name; "this window" for the one in front
- make_folder, with "name" (the name they gave, or "") and "in" (desktop, documents, downloads, pictures, music, videos, or "" if they didn't say)
- files, with "what" (a sort of file, or words from its name) and "in" (one of those folders, or "" for everywhere): look for files saved on the computer
- reminder, with "text" (what to be reminded of) and "at" (YYYY-MM-DDTHH:MM, worked out from the time now) or "minutes" (only for "in 20 minutes"). With no day or time in the ask, use todo
- todo, with "text": put something on their to-do list
- note, with "text": write down a note for themselves, in Notepad or a sticky note
- write, with "about" (what to write, in their words): make up a letter, email, message, poem or story, and type it where the cursor is
- type, with "text": type exactly the words they gave, where the cursor is
- type_in, with "text" and "field": type exactly the words they gave into a box they name
- search, with "text": use the search box of the page they're on
- click, with "what": click something on the screen that they name
- press, with "key": enter, tab, space, escape, backspace, delete, up, down, left, right, home or end
- fill_form: fill in the form or boxes on the screen with their own details
- check_form: check what's filled in on the form

Nothing on THE LIST deletes, moves or renames files, installs or removes programs, changes settings, turns things on or off (except the sound) or shuts the computer down: asks for those are "teach".
"search" is only for the page they're on. For something they saved it's files; for anything else, lookup.
Never put a password in a step, never submit or send anything, and never add a step they didn't ask for.

Reply with only one JSON object with these three keys, and nothing after it:
"want": one of the five words above
"steps": for "do", 1 to 3 steps in order, each an object with "kind" and what goes in it; otherwise []
"goal": for "teach", what they want in a few plain words, starting with a verb; for "answer", the answer in 25 words or fewer; otherwise ""

Asks and replies:
"its to quiet" -> {"want": "do", "steps": [{"kind": "command", "command": "volume up"}], "goal": ""}
"get my letter from last week up" -> {"want": "do", "steps": [{"kind": "files", "what": "letter", "in": ""}], "goal": ""}
"put these boxes in for me" -> {"want": "do", "steps": [{"kind": "fill_form"}], "goal": ""}
"open word and write a poem about rain" -> {"want": "do", "steps": [{"kind": "open", "target": "Word"}, {"kind": "write", "about": "a poem about rain"}], "goal": ""}
"my camera wont work" -> {"want": "teach", "steps": [], "goal": "get the camera working"}
"make the clock go away" -> {"want": "teach", "steps": [], "goal": "hide the clock"}
"how many cups in a quart" -> {"want": "answer", "steps": [], "goal": "Four cups make a quart."}

It is now %(now)s.%(front)s
The ask: """
_ONCE_MORE = "That reply couldn't be used. Reply again to the same ask with only the JSON object: \"want\", \"steps\" and \"goal\"."


def _now() -> str:
    return datetime.datetime.now().strftime("%A, %Y-%m-%d, %H:%M")


def _prompt(front: str = "") -> str:
    return _PROMPT % {"commands": commands.for_ai(), "places": ", ".join(places.for_ai()), "now": _now(),
                      "front": f" The window in front of them is {front}." if front else ""}


def checked(step: Any, text: str = "") -> Optional[Dict[str, str]]:
    """One step the AI gave, as Lite would write it, or None when it isn't something Lite does."""
    if not isinstance(step, dict):
        return None
    kind = step.get("kind")

    def said(name: str) -> str:
        v = step.get(name)
        return v.strip() if isinstance(v, str) else ""
    if kind in ("fill_form", "check_form"):
        return {"kind": kind}
    if kind == "command":
        return {"kind": kind, "command": said("command")} if said("command") in commands.BY_KEY else None
    if kind == "place":
        return {"kind": kind, "place": said("place")} if said("place") in places.BY_KEY else None
    if kind == "make_folder":
        where = said("in").lower()
        return {"kind": kind, "name": folders.clean_name(said("name")), "in": where if where in files.FOLDER_KEYS else ""}
    if kind == "files":
        return files.looking_for(said("what"), said("in") if said("in") in files.FOLDER_KEYS else "") if said("what") else None
    if kind == "close":                                      # only what the words themselves would close: one window
        return doer._parse_close(f"close {said('target')}") if said("target") else None
    if kind == "press":
        return {"kind": kind, "key": said("key").lower()} if said("key").lower() in doer.KEYS else None
    if kind == "note":
        return {"kind": kind, "text": said("text")}
    if kind == "reminder" and said("text"):
        minutes = step.get("minutes")
        wait = {"minutes": minutes} if isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and minutes > 0 else {}
        return {"kind": kind, "text": said("text"), "at": said("at")} if said("at") else {"kind": kind, "text": said("text"), **wait} if wait \
            else {"kind": "todo", "text": said("text")}
    if kind == "type_in":
        return {"kind": kind, "text": said("text"), "field": said("field")} if said("text") and said("field") else None
    if kind in ("open", "goto"):
        target = said("target")
        # An address the AI came up with is never opened: the name is looked up instead, and the person picks
        if re.search(r"\w\.\w|/", target) and target.lower() not in text.lower():
            target = re.sub(r"(?i)^(?:https?://)?(?:www\.)?([\w\-]+).*$", r"\1", target)
        return {"kind": kind, "target": target} if target else None
    needs = {"click": "what", "type": "text", "search": "text", "write": "about", "todo": "text", "lookup": "text"}.get(kind)
    return {"kind": kind, needs: said(needs)} if needs and said(needs) else None


# What's true today and not tomorrow. A backup model made up a forecast, degrees and all (2026-12-30, live), so whatever an
# AI says to these is thrown away, and the question is looked up
CHANGES = re.compile(r"(?i)\b(?:weather|forecast|temperature|rain(?:ing|y)?|snow(?:ing|y)?|sunny|storm|umbrella|news|headlines?|pric(?:e|es|ey)|"
                     r"costs?|how\s+much\s+(?:is|are|does|do)|scores?|who\s+(?:won|is\s+winning|is\s+the\s+(?:current\s+)?(?:president|prime\s+minister|king|queen|pope|mayor|governor|ceo))|"
                     r"stocks?|shares?|exchange\s+rate|traffic|open(?:ing)?\s+(?:hours|times?|today|now|until|on)|what\s+time\s+does|closing\s+time|"
                     r"latest|currently|right\s+now|this\s+(?:week|month|year)|tonight|on\s+tv|flight|delayed|recall(?:ed)?|near\s+(?:me|here)|nearest|closest)\b")


_THE_DATE = re.compile(r"(?i)\b(?:what|which|whats|what's)\b.*\b(?:day|weekday|date|time|month|year)\b(?!.*\b(?:open|close|start|play|on\s+tv|flight)\w*)")


_CLOCK = re.compile(r"^(?:tell\s+me\s+)?(?:what(?:'?s|\s+is)?\s+)?(?:the\s+)?(?:(?P<time>time)(?:\s+is\s+it|\s+it\s+is|\s+is)?|"
                    r"(?:day|date|today'?s\s+date)(?:\s+of\s+the\s+week)?(?:\s+is\s+(?:it|today)|\s+it\s+is|\s+is)?)(?:\s+(?:now|right\s+now|today))?$", re.I)


def clock(text: str) -> str:
    """The time or the day, from the computer's own clock: no AI needed. "" when that's not what was asked."""
    m, now = _CLOCK.match(plain(text)), datetime.datetime.now()
    if m is None:
        return ""
    if m.group("time"):
        return f"It's {now.strftime('%I:%M %p').lstrip('0')}"
    return f"It's {now.strftime('%A, %B')} {now.day}, {now.year}"


def _read(content: str, text: str, by: str) -> Optional[Meant]:
    """The AI's reply as a decision, or None when it isn't one. A smaller backup model may answer with just the step."""
    got, _end = json.JSONDecoder().raw_decode(content[content.index("{"):])
    want, goal, steps = got.get("want"), got.get("goal"), got.get("steps")
    if want is None and got.get("kind"):
        want, steps = "do", [got]
    steps = [writing.not_word_for_word(text, checked(s, text)) for s in (steps if isinstance(steps, list) else [])]
    goal = goal.strip().rstrip(".") if isinstance(goal, str) else ""
    if want == "do" and steps and all(steps):
        return Meant("do", steps=steps, by=by)
    if goal and want in ("teach", "do"):                     # an order the list can't do: they're shown how
        return Meant("teach", goal=goal, by=by)
    if want == "answer" and (_CANT_SAY.search(goal) or CHANGES.search(text) and not _THE_DATE.search(text)):
        return Meant("do", steps=[{"kind": "lookup", "text": plain(text)[:200]}], by=by)
    if want == "answer" and goal:
        return Meant("answer", text=goal.translate(_KEYBOARD)[:SAY_MOST], by=by)
    return Meant(want, text=text, by=by) if want in ("where", "explain") else None


def by_ai(text: str, llm, front: str = "") -> Optional[Meant]:
    """What the AI takes it to mean, asked once more when its reply is no use. None when it can't say. Never raises."""
    messages = [{"role": "user", "content": _prompt(front) + json.dumps(text)}]
    for _ in range(2):
        try:
            msg, route = llm.complete(messages, max_tokens=300, temperature=0)
        except Exception as e:
            logger.warning("The AI couldn't say what was meant: %s", e)
            return None
        content = str(msg.get("content") or "")
        try:
            meant = _read(content, text, route)
        except Exception:
            meant = None
        if meant is not None:
            return meant
        logger.info("No use of the AI's reply (%s): %r", route, content[:200])
        messages = messages[:1] + [{"role": "assistant", "content": content or "{}"}, {"role": "user", "content": _ONCE_MORE}]
    return None


# ---------------- all of it ----------------

def _recall(goal: str, lessons, confirm, starter) -> Optional[Meant]:
    """Only the explicit how-to path may ask to remember a different wording."""
    if lessons.find(goal):
        return Meant("teach", goal=goal)
    match = lessons.alternative(goal) if confirm else None
    if not match:
        return None
    original, confirmed = match
    if confirmed:
        return Meant("teach", goal=original, by="saved wording")
    pick = confirm(original)
    if pick is None:
        return Meant("cancel")
    if pick == 0:
        saved = lessons.remember_as(original, goal)
        return Meant("teach", goal=original, by="confirmed" if saved else "once")
    # Keep any built-in steps available offline, without routing back to the declined saved goal.
    fresh = dict(starter, goal=goal) if starter else None
    return Meant("teach", goal=goal, starter=fresh)


def understand(text: str, llm, starters, lessons, front: str = "", confirm_lesson=None) -> Meant:
    """What they mean. front: the sort of window they were in ("a web browser"). starters: the lessons Lite came with; lessons: their own way of doing things, from last time."""
    text = places.tidy(text)

    def teach(goal: str, by: str = "words", starter=None) -> Meant:
        starter = starter or starters.find(goal) or starters.find(text)
        return Meant("teach", goal=goal, starter=None if starter and lessons.find(goal) else starter, by=by)

    has_ai = llm is not None and llm.has_any_key()
    if WHERE.match(text) and (not lesson_goal(text) or re.match(r"(?i)\W*how\b", text)):
        steps = by_words(text)                               # "where are my photos?" is about files, not the screen
        kept = steps and len(steps) == 1 and steps[0]["kind"] in SAFE_TO_SHOW and not WHERE_ON_SCREEN.search(text)
        if kept:
            return Meant("do", steps=steps)
        lost = None if WHERE_ON_SCREEN.search(text) else starters.find(text)       # "where did my download go?"
        return teach(lost["goal"], starter=lost) if lost else Meant("where", text=text)
    if said := clock(text):
        return Meant("answer", text=said)
    goal = lesson_goal(text)
    if goal:
        known = starters.find(goal) or starters.find(text)
        recalled = _recall(goal, lessons, confirm_lesson, known)
        if recalled:
            return recalled
        meant = None if known or not has_ai or FORBIDDEN.search(text) else by_ai(text, llm, front)
        # "How do you spell necessary?" isn't about the computer. Asked how, it's never just done
        return meant if meant and (meant.want == "answer" or meant.want == "do" and meant.steps[0]["kind"] == "lookup") else teach(goal)
    if explain.about_this(text):
        return Meant("explain", text=text)
    looking, hoped = bool(LOOKING.match(text)), lesson_hoped_for(text)
    steps = by_words(text)
    if steps is None and hoped and not hoped[1]:
        steps = by_words(hoped[0])                           # "help me open my downloads" is "open my downloads"
    to_learn = bool(steps and _LEARNING.search(text)) and any(by_hand(s, hoped[0] if hoped else plain(text)) for s in steps)
    if (settled(steps, text) if has_ai else steps and all(map(real, steps))) and not to_learn:
        return Meant("do", steps=steps)
    starter = starters.find(text)
    # A lesson Lite came with, at once: for what's gone wrong, for learning, and for what Lite can't do itself
    if starter and (not starter.get("does") or _LEARNING.search(text) or hoped and hoped[1] or not has_ai):
        return teach(starter["goal"], starter=starter)
    if has_ai and not FORBIDDEN.search(text):
        meant = by_ai(text, llm, front)
        if meant is not None and meant.want == "do" and _ASKS_HOW.search(text) and any(by_hand(s, plain(text)) for s in meant.steps):
            return teach(hoped[0] if hoped else plain(text), meant.by)
        if meant is not None and looking and meant.want == "do" and not all(map(shows, meant.steps)):
            meant = None                                     # they're looking for something, not telling
        if meant is not None and meant.want == "teach":
            return teach(meant.goal, meant.by)
        if meant is not None:
            return meant
    # No AI, or it had nothing: the words are all there is
    if starter:
        return teach(starter["goal"], starter=starter)
    if steps and not to_learn:
        return Meant("do", steps=steps)
    if hoped and not looking:
        return teach(hoped[0])
    return Meant("where", text=text)


WHERE_ON_SCREEN = re.compile(r"(?i)\b(?:button|icon|symbol|sign|logo|menu|screen|page|thing)\b")
