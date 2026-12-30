"""Lessons Lite knows from the first day: the things people new to computers ask most, each with its steps already
worked out. They're quick, they work when the free AI is busy, and most work before there's an AI key at all.

One small file each in core/starters/, shaped like the lessons Lite keeps for itself (core/my_lessons.py), plus:
- ask: the ways of asking. Every word of a question has to be one the lesson knows, so "make the text bigger" is
  taught here and "make the text bigger in Word" goes to the AI. A wrong lesson is worse than a slower one.
- end: what to say when it's done. Nothing is claimed about their computer: only the AI looks at how it turned out.
- avoid: buttons nobody is sent to in this lesson, not even when the AI takes over ("Restore all items").
- never: words that mean it's about something else after all.
- steps can also be "choose" (theirs to pick: a photo, a network; any click is the answer, and with a name, that's
  circled as an example; "look" says where to look, for "I don't see it"), "optional" (skipped when
  it isn't there), "unless" that app is in front already, "quiet" (nothing shows when it's done: copying), have other
  names ("or"), or say whether the thing is a switch.

The names are the ones Windows 11 uses in English, so on anything else the AI teaches it instead."""
from __future__ import annotations

import ctypes
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional

logger = logging.getLogger("StarterLessons")

FOLDER = Path(__file__).resolve().parent / "starters"
DOES = {"open", "click", "drag", "press", "scroll", "choose"}
# Words that don't change what's being asked for
SMALL: FrozenSet[str] = frozenset(
    "a an the my our your this these that those it its it's is am are be i i'm im me we you to of on in for with and so "
    "very really too just please hey hi ok okay lite can could would will do does how what's way help want need like "
    "make get computer pc laptop computer's again now something here there some".split())


def words(text: str) -> List[str]:
    t = (text or "").lower().replace("\u2019", "'")
    t = re.sub(r"\bwi[\s-]?fi\b", "wifi", t)
    t = re.sub(r"i{2,}", "i", t)                                  # a key that sticks
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", t)


def suits_this_computer() -> bool:
    """Windows 11 in English: the names in the lessons are the ones on its screen."""
    if sys.platform != "win32":
        return False
    try:
        return sys.getwindowsversion().build >= 22000 and ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 9
    except (AttributeError, OSError):
        return False


def whole(lesson: Any) -> bool:
    """Whether a lesson has everything it needs. One that hasn't is passed over, never half given."""
    try:
        return bool(lesson["goal"] and lesson["end"] and lesson["ask"] and lesson["steps"]) and all(
            s["do"] in DOES and s["say"] and (s["do"] not in ("click", "drag") or s["kind"] and s["name"])
            for s in lesson["steps"])
    except (KeyError, TypeError):
        return False


class Starters:
    def __init__(self, folder: Path = FOLDER, suits=suits_this_computer):
        self.folder, self._suits = folder, suits
        self._all: Optional[List[Dict[str, Any]]] = None

    def all(self) -> List[Dict[str, Any]]:
        """Every lesson that can be given on this computer, in the order of their files."""
        if self._all is None:
            self._all = []
            for path in sorted(self.folder.glob("*.json")) if self._suits() else []:
                try:
                    lesson = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as e:
                    logger.warning("Couldn't read the lesson %s: %s", path.name, e)
                    continue
                if whole(lesson):
                    self._all.append(lesson)
                else:
                    logger.warning("The lesson %s isn't whole: left out", path.name)
        return self._all

    def find(self, text: str) -> Optional[Dict[str, Any]]:
        """The one lesson a question is about, or None. Two that both fit is no answer either."""
        said = words(text)
        fits = [f for f in self.all() if any(_fits(said, way, f.get("also", "")) for way in f["ask"])
                and not set(said) & set(f.get("never", "").split())]
        return fits[0] if len(fits) == 1 else None

    def names(self) -> List[str]:
        """The ones to offer as buttons to someone who hasn't had a lesson yet."""
        return [f["goal"] for f in self.all() if f.get("offer")]


def _fits(said: List[str], way: str, also: str) -> bool:
    """way: groups of words with | between the ones that mean the same ("bigger|larger text|words|font"). A question
    fits when it has a word from each group, and no word that neither the lesson nor SMALL knows. A "*" at the end lets
    any other word by, for what people name in their own way ("I deleted my resume")."""
    groups = [set(g.split("|")) for g in way.split() if g != "*"]
    known = set(also.split()).union(SMALL, *groups)
    return bool(said) and all(g & set(said) for g in groups) and (way.endswith("*") or all(w in known for w in said))
