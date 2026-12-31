"""My lessons: a lesson that went well is kept, so asking for the SAME thing again shows the same steps at once instead
of asking the AI at every one.

The idea and its hard lines are AgentComputerUse's "retasks" (retasks.py, 2026-10-11), with one difference: here the
person still does every click, and Lite only points.
- Only the same question counts, give or take capitals, spacing and end punctuation. Other wording needs their explicit approval.
- Things are found again by what they are and what they're called, in the same app; never by where they were.
- The ending is never repeated: "your computer is up to date" was true that day. The AI looks at the screen as it is.
- Only a lesson with no wrong turns is kept, and never one with a password in it.
- When something isn't where it was, the AI carries on from there. If that works out, the new way replaces the old one;
  a lesson that goes wrong twice in a row is dropped.

One small file each, in the "lessons" folder beside Lite's settings. They stay on this computer."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.lesson_recall import topic
from core.profile_questions import is_password_label
from core.screen_read import Item, Snapshot

logger = logging.getLogger("MyLessons")

DROP_AFTER_FAILS = 2
KEEP_MOST = 60                                 # the least recently used go first
_SECRET = re.compile(r"(?i)\b(?:password|passcode|passphrase|pin|security code|card number)\b")
_ID = re.compile(r"[0-9a-f]{12}")


def norm(goal: str) -> str:
    return " ".join((goal or "").lower().split()).rstrip(" .!?")


def lesson_id(goal: str) -> str:
    return hashlib.sha1(norm(goal).encode("utf-8")).hexdigest()[:12]


def app_of(window: str) -> str:
    """The app in a window's title: "Holiday - File Explorer" and "Work - File Explorer" are the same one."""
    return re.split(r"\s[-–—]\s", window or "")[-1].strip().lower()


def step_of(do: str, say: str, item: Optional[Item], snap: Snapshot) -> Dict[str, Any]:
    """A step as it's kept: what to do, what to say, and the thing by its kind, name and app."""
    step: Dict[str, Any] = {"do": do, "say": say}
    if item is not None:
        w, (x, y) = snap.window_rect, item.center()
        inside = w is None or w[0] <= x <= w[2] and w[1] <= y <= w[3]
        step.update(kind=item.kind, name=item.name, app=app_of(snap.window) if inside else "")      # "": the taskbar
    return step


def _same_name(a: str, b: str) -> bool:
    return re.sub(r"\d+", "#", a.strip().lower()) == re.sub(r"\d+", "#", b.strip().lower())         # "Zoom: 125%"


def target(step: Dict[str, Any], snap: Snapshot) -> Optional[Item]:
    """The thing a kept step was about, on the screen now. Only when it's certain: exactly one, not greyed out, in the
    same app. Sending someone to the wrong button is worse than taking a second to ask."""
    if step.get("app") and step["app"] != app_of(snap.window):
        return None
    same = [i for i in snap.items if i.kind == step.get("kind") and not i.off]
    if "switch" in step:                                          # a row and the switch in it can share a name
        same = [i for i in same if (i.value in ("on", "off")) == step["switch"]]
    names = [str(n).strip().lower() for n in [step.get("name", ""), *step.get("or", ())]]
    exact = [i for i in same if i.name.strip().lower() in names]
    found = exact or [i for i in same if _same_name(i.name, str(step.get("name", "")))]
    if len(found) > 1 and step.get("switch") is False:            # the row, and the little arrow at its end: the row,
        row = max(found, key=lambda i: (i.rect[2] - i.rect[0]) * (i.rect[3] - i.rect[1]))          # circled at its words
        if all(row.rect[0] <= i.rect[0] and i.rect[2] <= row.rect[2] and row.rect[1] <= i.rect[1]
               and i.rect[3] <= row.rect[3] for i in found):
            return row
    return found[0] if len(found) == 1 else None


def _whole(lesson: Any) -> bool:
    return isinstance(lesson, dict) and isinstance(lesson.get("steps"), list) and bool(lesson["steps"]) \
        and all(isinstance(s, dict) and s.get("do") for s in lesson["steps"])


def aliases(lesson: Dict[str, Any]) -> List[str]:
    """Only equivalent, confirmed phrases survive a backup or a change of vocabulary."""
    words = lesson.get("aliases")
    goal = lesson.get("goal")
    if not isinstance(words, list) or not isinstance(goal, str):
        return []
    key = topic(norm(goal))
    if key is None:
        return []
    return list(dict.fromkeys(norm(w) for w in words if isinstance(w, str) and
                              norm(w) != norm(goal) and topic(norm(w)) == key))[-12:]


class Lessons:
    def __init__(self, folder: Path):
        self.folder = folder

    def _path(self, lid: str) -> Path:
        return self.folder / f"{lid}.json"

    def _read(self, path: Path) -> Optional[Dict[str, Any]]:
        try:
            lesson = json.loads(path.read_text(encoding="utf-8"))
            return lesson if _whole(lesson) else None
        except (OSError, ValueError):
            return None

    def _write(self, lesson: Dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._path(lesson["id"])
        part = path.with_suffix(".part")                          # whole or not at all, if the computer goes off now
        part.write_text(json.dumps(lesson, indent=1, ensure_ascii=False), encoding="utf-8")
        part.replace(path)

    def files(self) -> Dict[str, bytes]:
        """Every kept lesson as its file, for the backup: {"<id>.json": what's in it}."""
        return {self._path(f["id"]).name: json.dumps(f, ensure_ascii=False).encode("utf-8") for f in self.all()
                if _ID.fullmatch(str(f.get("id", "")))}

    def put_back(self, text: bytes) -> bool:
        """One lesson from a backup. False when it isn't a whole one of ours; its own id says where it goes, so
        nothing in the file can point at another place."""
        try:
            lesson = json.loads(text)
            goal = lesson["goal"]
            if not isinstance(goal, str) or not _whole(lesson) or not all(
                    isinstance(lesson.get(k, 0), int) for k in ("uses", "fails")):
                return False
            if "aliases" in lesson:
                lesson["aliases"] = aliases(lesson)
            self._write({**lesson, "id": lesson_id(goal), "norm": norm(goal)})
            return True
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            logger.warning("Couldn't put a lesson back: %s", type(e).__name__)
            return False

    def find(self, goal: str) -> Optional[Dict[str, Any]]:
        lesson = self._read(self._path(lesson_id(goal)))
        return lesson if lesson and lesson.get("norm") == norm(goal) else None

    def alternative(self, goal: str) -> Optional[Tuple[str, bool]]:
        """Return (original goal, already confirmed) for a single unambiguous match."""
        word = norm(goal)
        key = topic(word)
        if key is None or self.find(goal):
            return None
        candidates = []
        for lesson in self.all():
            original = lesson.get("goal")
            if not isinstance(original, str) or topic(norm(original)) != key:
                continue
            if lesson.get("id") == lesson_id(original) and lesson.get("norm") == norm(original):
                candidates.append((original, word in aliases(lesson)))
        confirmed = [pair for pair in candidates if pair[1]]
        matches = confirmed or candidates
        return matches[0] if len(matches) == 1 else None

    def remember_as(self, original: str, goal: str) -> bool:
        """Recheck after the user answers. Never recreate a deleted lesson."""
        if self.alternative(goal) != (original, False):
            return False
        lesson = self.find(original)
        if not lesson:
            return False
        lesson["aliases"] = (aliases(lesson) + [norm(goal)])[-12:]
        try:
            self._write(lesson)
            return True
        except OSError:
            return False

    def went_well(self, goal: str, steps: Sequence[Dict[str, Any]]) -> bool:
        """Keeps the lesson, or its newer way of doing it. False if it isn't one to keep."""
        pointed = [s for s in steps if s["do"] not in ("open", "scroll")]
        if not pointed or any(_SECRET.search(f'{s.get("say", "")} {s.get("name", "")}') or
                              s["do"] == "type" and is_password_label(str(s.get("name", ""))) for s in steps):
            return False
        old = self.find(goal) or {}
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        try:
            self._write({"id": lesson_id(goal), "goal": goal.strip(), "norm": norm(goal), "steps": list(steps),
                         "aliases": aliases(old), "created": old.get("created") or now, "used": now,
                         "uses": old.get("uses", 0) + 1, "fails": 0})
            for extra in self.all()[KEEP_MOST:]:
                self.forget(extra["id"])
        except OSError as e:
            logger.warning("Couldn't keep the lesson: %s", e)
            return False
        return True

    def went_wrong(self, goal: str) -> None:
        lesson = self.find(goal)
        if lesson is None:
            return
        lesson["fails"] = lesson.get("fails", 0) + 1
        try:
            if lesson["fails"] >= DROP_AFTER_FAILS:
                self.forget(lesson["id"])
            else:
                self._write(lesson)
        except OSError as e:
            logger.warning("Couldn't update the lesson: %s", e)

    def all(self) -> List[Dict[str, Any]]:
        """The kept lessons, the last one used first."""
        found = [self._read(p) for p in self.folder.glob("*.json")] if self.folder.is_dir() else []
        return sorted((f for f in found if f), key=lambda f: str(f.get("used", "")), reverse=True)

    def names(self, most: int = 3) -> List[str]:
        """The ones to offer as buttons: the most used, then the most recent."""
        return [str(f["goal"]) for f in sorted(self.all(), key=lambda f: -int(f.get("uses", 0)))[:most]]

    def clear_aliases(self, lid: str) -> bool:
        lesson = self._read(self._path(lid)) if _ID.fullmatch(lid) else None
        if not lesson or lesson.get("id") != lid:
            return False
        lesson.pop("aliases", None)
        self._write(lesson)
        return True

    def forget(self, lid: str) -> bool:
        if not _ID.fullmatch(lid or "") or not self._path(lid).exists():
            return False
        self._path(lid).unlink()
        return True
