"""Pending form-field questions: boxes the form filler didn't know, asked in the agent chat.

One JSON file, pending_questions.json, in the app's data dir (the same dir the config lives in).
Each entry: {"label", "question", "profile_key", "asked", "asked_count"}.
The agent chat asks one at a time, oldest first; an answer is saved into
config["profile"][profile_key] and the question is removed.
A password field never gets in here.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

from core.config import get_data_dir

_FILENAME = "pending_questions.json"
_PASSWORD_WORDS = ("password", "passcode")
_QUESTION_WORDS = {
    "what", "when", "where", "who", "why", "how", "is", "are", "can", "could",
    "would", "should", "do", "does", "did", "will", "tell", "give", "list", "show",
}
_COMMAND_WORDS = {
    "go", "open", "click", "type", "press", "fill", "search", "remind", "set",
    "find", "play", "run", "start", "stop", "close", "delete", "send", "buy",
    "book", "check", "create", "make", "write",
}
_NOT_AN_ANSWER = {
    "hi", "hello", "hey", "yo", "thanks", "thank you", "ok", "okay", "yes", "no",
    "sure", "yep", "nope", "please", "good", "great", "cool", "got it", "alright",
}


def _path() -> Path:
    return get_data_dir() / _FILENAME


def load() -> List[Dict]:
    try:
        with open(_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return [d for d in data if isinstance(d, dict) and d.get("label")] if isinstance(data, list) else []
    except Exception:
        return []


def save(questions: List[Dict]) -> None:
    try:
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(questions, f, indent=2)
    except Exception:
        pass


def is_password_label(label: str) -> bool:
    """A label that asks for a secret: never filled, never asked about."""
    low = (label or "").lower()
    if any(w in low for w in _PASSWORD_WORDS):
        return True
    return re.search(r"\bpin\b", low) is not None


def add(label: str, question: str, profile_key: str) -> bool:
    """Store a question, unless the label is already pending or is a password field."""
    label = (label or "").strip()
    if not label or is_password_label(label):
        return False
    questions = load()
    if any((q.get("label") or "").lower() == label.lower() for q in questions):
        return False  # already pending: don't ask twice
    questions.append({"label": label, "question": question, "profile_key": profile_key,
                      "asked": False, "asked_count": 0})
    save(questions)
    return True


def looks_like_answer(text: str) -> bool:
    """A plain statement, not a question and not a command: the user is answering."""
    t = (text or "").strip()
    if not t or t.endswith("?"):
        return False
    if t.lower() in _NOT_AN_ANSWER:
        return False
    first = re.split(r"[\s,;:]+", t.lower())[0].strip(".,!?:;")
    return first not in _QUESTION_WORDS and first not in _COMMAND_WORDS


def extract_answer(text: str, label: str, profile_key: str) -> str:
    """Just the value: strip a leading 'my <thing> is' / '<thing> is' / 'it's'."""
    t = (text or "").strip()
    for cand in (label, profile_key.replace("_", " ")):
        words = " ".join(str(cand).lower().split())
        if words:
            m = re.match(r"(?i)^(?:my\s+)?" + re.escape(words) + r"\s*(?:is|:)\s*(.+)$", t)
            if m and m.group(1).strip():
                return m.group(1).strip()
    m = re.match(r"(?i)^(?:it'?s|it is)\s+(.+)$", t)
    if m and m.group(1).strip():
        return m.group(1).strip()
    return t
