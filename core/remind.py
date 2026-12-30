"""Reminders and to-dos asked for in the bar: "remind me to call the dentist tomorrow at 10", "add cat food to my list".

The same ones the chat makes (core/tools.py): they show under To-do, and a reminder pops up on time. One with no time
goes on the to-do list instead, and Lite says so."""
from __future__ import annotations

import datetime
import re
from typing import Dict, Optional

_PLAIN = re.compile(r"(?i)^(?:remind\s+me\s+(?:to|that|about)|don'?t\s+let\s+me\s+forget\s+(?:to|that|about))\s+(?P<do>\S.*)$|"
                    r"^(?:add|put)\s+(?P<add>\S.*?)\s+(?:to|on|onto|in)\s+my\s+(?:to[\s\-]?do(?:s|\s+list)?|tasks?(?:\s+list)?|list)$")
_WHEN = re.compile(r"(?i)\b(?:at|in|on|by|before|after|tomorrow|tonight|today|morning|afternoon|evening|noon|midnight|next|every|"
                   r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d)\b|\d")


def parse(text: str) -> Optional[Dict[str, str]]:
    """Only what has no time in it: working out "next Tuesday" is for the AI."""
    m = _PLAIN.match(text.strip())
    what = (m.group("do") or m.group("add") or "").strip() if m else ""
    return {"kind": "todo", "text": what} if what and not _WHEN.search(what) else None


def _memory():
    from core.memory import MemoryDB
    return MemoryDB()


def _said(ts: float) -> str:
    when, now = datetime.datetime.fromtimestamp(ts), datetime.datetime.now()
    days = (when.date() - now.date()).days
    day = "today" if days == 0 else "tomorrow" if days == 1 else when.strftime("on %A") if 1 < days < 7 else f"on {when.strftime('%B')} {when.day}"
    return f"{day} at {when.strftime('%I:%M %p').lstrip('0')}"


def do(action: Dict[str, str]) -> str:
    from core.tools import _trigger
    text = action["text"][:1].upper() + action["text"][1:]
    if action["kind"] == "reminder":
        try:
            at = _trigger(action.get("minutes"), action.get("at"))
        except (ValueError, TypeError):
            return "I couldn't tell when that is. Say it with a day and a time, like \"tomorrow at 10\"."
        if at is not None:
            _memory().add_reminder(message=text, trigger_at=at)
            return f"I'll remind you {_said(at)}: {text}"
    _memory().add_task(title=text)
    return f"It's on your to-do list: {text}. For a reminder, say when"
