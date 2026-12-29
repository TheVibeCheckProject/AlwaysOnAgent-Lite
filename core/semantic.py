"""Semantic fallback for the bar: embeddings first, Gemini as backup.

Runs ONLY when doer.parse_action returns None. Maps an unmatched command
onto one of the safe doer kinds (goto, click, type, type_in, press,
fill_form, check_form) -- never anything else, never a password, never
submit. Never raises out of parse_action: on any failure it returns None
and the bar falls through to point_me.find as it does today.
"""
from __future__ import annotations

import json
import logging
import math
import re
from typing import Dict, List, Optional

from core import doer, files, places

logger = logging.getLogger("Semantic")

EMBED_MODEL = "gemini-embedding-001"
EMBED_DIM = 768
SIMILARITY_THRESHOLD = 0.70

ALLOWLIST = ("goto", "open", "note", "click", "type", "type_in", "press", "search", "fill_form", "check_form",
             "place", "files", "write", "close", "lesson")
_FORBIDDEN = ("password", "submit")

# Example phrasings per kind. These are phrasings the deterministic parser
# MISSES (it runs first), so the fallback is what catches them.
EXAMPLES: Dict[str, List[str]] = {
    "goto": [
        "take me to YouTube",
        "navigate to Wikipedia",
        "visit Reddit",
        "open my Gmail",
    ],
    "open": [
        "fire up Notepad",
        "bring up the calculator",
        "can you open Word for me",
    ],
    "note": [
        "remind me in a note to call the dentist",
        "save a note that the wifi password is on the router",
        "put down a quick note about the meeting",
    ],
    "click": [
        "tap the print button",
        "select the settings icon",
        "press on the login button",
        "hit the back button",
    ],
    "type": [
        "write hello here",
        "enter my address",
    ],
    "type_in": [
        "put hello in the search box",
        "enter my email in the email field",
        "write Sam into the first name box",
        "type my number into the phone field",
        "put test in the box",
    ],
    "press": [
        "press enter",
        "hit tab",
        "press the spacebar",
        "tap escape",
    ],
    # Typing into a search box. Not "find X" or "search this page for X": those ask where X is on screen (a find)
    "search": [
        "do a search for cheap flights",
        "run a search for chocolate cake recipes",
        "look up the weather in Leeds",
    ],
    "fill_form": [
        "complete the form",
        "fill out this form for me",
        "please fill the form in",
        "do the form for me",
    ],
    "check_form": [
        "double-check the form",
        "review this form for mistakes",
        "make sure the form is right",
        "look over the form and tell me if it's accurate",
    ],
}

_EXAMPLE_VECTORS: Optional[List[tuple]] = None


def _reset_example_cache() -> None:
    """Tests only: forget the cached example embeddings."""
    global _EXAMPLE_VECTORS
    _EXAMPLE_VECTORS = None


def _cosine(a: List[float], b: List[float]) -> float:
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))


def _example_vectors(embed_fn, llm):
    """The example phrases, embedded once per process and cached."""
    global _EXAMPLE_VECTORS
    if _EXAMPLE_VECTORS is not None:
        return _EXAMPLE_VECTORS
    phrases = [(kind, p) for kind, ps in EXAMPLES.items() for p in ps]
    texts = [p for _, p in phrases]
    vectors = None
    try:
        if embed_fn is not None:
            vectors = embed_fn(texts)
        elif llm is not None:
            try:
                vectors = llm.embed_batch(texts)
            except Exception:
                vectors = llm.embed(texts)
    except Exception as e:
        logger.warning("Semantic: embedding the examples failed: %s", e)
        return None
    if not vectors or len(vectors) != len(texts):
        return None
    _EXAMPLE_VECTORS = [(kind, v) for (kind, _), v in zip(phrases, vectors)]
    return _EXAMPLE_VECTORS


def _embedding_kind(text: str, llm, embed_fn) -> Optional[str]:
    """Best-matching kind by cosine similarity, or None below threshold."""
    examples = _example_vectors(embed_fn, llm)
    if not examples:
        return None
    try:
        if embed_fn is not None:
            vecs = embed_fn([text])
        elif llm is not None:
            vecs = llm.embed([text])
        else:
            return None
    except Exception as e:
        logger.warning("Semantic: embedding the command failed: %s", e)
        return None
    if not vecs or not vecs[0]:
        return None
    best_kind = None
    best_score = 0.0
    for kind, vec in examples:
        score = _cosine(vecs[0], vec)
        if score > best_score:
            best_score = score
            best_kind = kind
    if best_kind is None or best_score < SIMILARITY_THRESHOLD:
        return None
    return best_kind


def _strip_trailing(text: str) -> str:
    t = text.strip()
    t = re.sub(r"(?i)\s+(please|for me)$", "", t).strip()
    return t


def _extract(kind: str, text: str) -> Optional[Dict[str, str]]:
    """Kind + command -> a full action, or None when the details are missing."""
    t = (text or "").strip().rstrip(".!?").strip()
    if not t:
        return None
    if kind in ("fill_form", "check_form"):
        return {"kind": kind}
    if kind == "goto":
        m = re.match(r"(?i)^(go to|go|open|navigate to|take me to|visit|browse to)\s+(.+)$", t)
        if not m:
            return None
        target = re.split(r"(?i)\s+and\s+", m.group(2).strip(), maxsplit=1)[0].strip()
        target = _strip_trailing(target)
        return {"kind": "goto", "target": target} if target else None
    if kind == "click":
        m = re.match(r"(?i)^(click(?:\s+on)?|tap(?:\s+on)?|select|press on|hit)\s+(.+)$", t)
        if not m:
            return None
        what = _strip_trailing(m.group(2).strip())
        return {"kind": "click", "what": what} if what else None
    if kind in ("type", "type_in"):
        m = re.match(r"(?i)^(type|enter|write|put)\s+(.+?)\s+(?:into|in)\s+(.+)$", t)
        if m:
            txt = _strip_trailing(m.group(2).strip())
            field = _strip_trailing(m.group(3).strip())
            if txt and field:
                return {"kind": "type_in", "text": txt, "field": field}
            return None
        if kind == "type":
            m = re.match(r"(?i)^(type|enter|write|put)\s+(.+)$", t)
            if not m:
                return None
            txt = _strip_trailing(m.group(2).strip())
            return {"kind": "type", "text": txt} if txt else None
        return None
    if kind == "open":
        m = re.match(r"(?i)^(?:can you\s+)?(?:open|launch|start|run|fire up|bring up|load)\s+(.+?)(?:\s+for me)?$", t)
        target = re.sub(r"(?i)^(?:the|my)\s+", "", _strip_trailing(m.group(1))) if m else ""
        return {"kind": "open", "target": target} if target else None
    if kind == "note":
        m = re.match(r"(?i)^.*?\bnote\b\s*(?:that|saying|about|to say|:)?\s*(.*)$", t)
        return {"kind": "note", "text": _strip_trailing(m.group(1)) if m else ""}
    if kind == "search":
        m = re.match(r"(?i)^(?:(?:do|run) a search for|search(?: for)?|look up|look for)\s+(.+)$", t)
        txt = _strip_trailing(m.group(1).strip()) if m else ""
        return {"kind": "search", "text": txt} if txt else None
    if kind == "press":
        m = re.match(r"(?i)^(press|hit|tap)\s+(.+)$", t)
        if not m:
            return None
        key = re.sub(r"^the\s+", "", _strip_trailing(m.group(2).strip()).lower())
        key = re.sub(r"\s+", " ", key)
        if key in doer.KEYS:
            return {"kind": "press", "key": key}
        return None
    return None


def _validate(action) -> Optional[Dict[str, str]]:
    """A Gemini reply -> a safe action, or None when it is not one."""
    if not isinstance(action, dict):
        return None
    kind = action.get("kind")
    if kind not in ALLOWLIST:
        return None
    if kind in ("fill_form", "check_form"):
        return {"kind": kind}
    if kind == "place":
        v = action.get("place")
        return {"kind": kind, "place": v} if isinstance(v, str) and v in places.BY_KEY else None
    if kind == "write":
        v = action.get("about")
        return {"kind": kind, "about": v.strip()} if isinstance(v, str) and v.strip() else None
    if kind == "lesson":
        v = action.get("goal")
        return {"kind": kind, "goal": v.strip()} if isinstance(v, str) and v.strip() else None
    if kind == "close":                    # only what the words themselves would close: one app's or folder's window
        v = action.get("target")
        return doer._parse_close(f"close {v}") if isinstance(v, str) and v.strip() else None
    if kind == "files":
        v, where = action.get("what"), action.get("in")
        return files.looking_for(v, where if where in files.FOLDER_KEYS else "") if isinstance(v, str) else None
    if kind == "goto":
        v = action.get("target")
        return {"kind": kind, "target": v.strip()} if isinstance(v, str) and v.strip() else None
    if kind == "click":
        v = action.get("what")
        return {"kind": kind, "what": v.strip()} if isinstance(v, str) and v.strip() else None
    if kind == "type":
        v = action.get("text")
        return {"kind": kind, "text": v.strip()} if isinstance(v, str) and v.strip() else None
    if kind == "type_in":
        v, f = action.get("text"), action.get("field")
        if isinstance(v, str) and v.strip() and isinstance(f, str) and f.strip():
            return {"kind": "type_in", "text": v.strip(), "field": f.strip()}
        return None
    if kind == "open":
        v = action.get("target")
        return {"kind": kind, "target": v.strip()} if isinstance(v, str) and v.strip() else None
    if kind == "note":
        v = action.get("text")
        return {"kind": kind, "text": v.strip() if isinstance(v, str) else ""}
    if kind == "search":
        v = action.get("text")
        return {"kind": kind, "text": v.strip()} if isinstance(v, str) and v.strip() else None
    if kind == "press":
        v = action.get("key")
        if isinstance(v, str) and v.strip().lower() in doer.KEYS:
            return {"kind": "press", "key": v.strip().lower()}
        return None
    return None


_BACKUP_PROMPT = (
    "Classify this command into exactly one action. "
    "Reply with ONLY the JSON object, no other words.\n"
    "\n"
    "Kinds and their exact shapes:\n"
    '{"kind": "goto", "target": "..."} -- open a website or app\n'
    '{"kind": "open", "target": "..."} -- open an app (Notepad, Calculator, Word...) or website by name\n'
    '{"kind": "note", "text": "..."} -- write down a note saying the text\n'
    '{"kind": "click", "what": "..."} -- click a named thing on screen\n'
    '{"kind": "type", "text": "..."} -- type text at the cursor\n'
    '{"kind": "type_in", "text": "...", "field": "..."} -- type text into a named field\n'
    '{"kind": "press", "key": "..."} -- press a key: enter, tab, space, escape, backspace, delete, arrows, home, end, page up, page down\n'
    '{"kind": "search", "text": "..."} -- search for something in the search box of the page or app on screen\n'
    '{"kind": "fill_form"} -- fill in the form on screen\n'
    '{"kind": "check_form"} -- check the form on screen for accuracy\n'
    '{"kind": "place", "place": "..."} -- go to a place of the computer itself. "desktop" also covers clearing every '
    'window out of the way, "windows back" undoes that. Never for deleting, emptying or switching something '
    'off. place is one of: ' + ", ".join(places.for_ai()) + "\n"
    '{"kind": "files", "what": "...", "in": "..."} -- look for files on the computer. what is the sort of file or words '
    'from its name ("mp4 files", "tax pdf"); in is downloads, documents, pictures, music, videos, desktop, or "" for '
    'everywhere\n'
    '{"kind": "write", "about": "..."} -- make up a text of its own (a story, poem, email, letter) and type it; about is '
    'what to write, in their words. Words to type exactly as given are "type"\n'
    '{"kind": "close", "target": "..."} -- close one app\'s window, by the app\'s name\n'
    '{"kind": "lesson", "goal": "..."} -- they want to get something done, or something is wrong, and it takes steps '
    'they have to click through themselves (change a setting, fix a problem, use an app). goal is what they want, in a '
    'few plain words\n'
    '{"kind": "none"} -- the command is not one of these actions\n'
    "\n"
    'A question about where something is on the screen ("where is X", "where does it say X", "find X on this page", '
    '"show me X") is none: it asks to be shown where X is, not to search or click.\n'
    "\n"
    "Never invent another kind. Never include a password. Never submit a form.\n"
)


def _their_site(text: str, action: Optional[Dict[str, str]]) -> Optional[Dict[str, str]]:
    """An address the AI came up with is never opened: what they asked for is looked up instead (doer._resolve_url)."""
    if action and action["kind"] in ("goto", "open") and re.search(r"\w\.\w|/", action["target"]) \
            and action["target"].lower() not in text.lower():
        return _extract("goto", text) or {"kind": "goto", "target": text.strip().rstrip(".!?")}
    return action


def _gemini_action(text: str, llm) -> Optional[Dict[str, str]]:
    """One classify call; None when the model fails, rambles, or is refused."""
    try:
        msg, _route = llm.complete(
            [{"role": "user", "content": _BACKUP_PROMPT + "\nCommand: " + text}],
            max_tokens=120,
            temperature=0,
        )
        content = (msg.get("content") or "").strip()
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
        return _their_site(text, _validate(json.loads(content)))
    except Exception as e:
        logger.warning("Semantic: Gemini backup failed: %s", e)
        return None


def parse_action(text, llm=None, embed_fn=None) -> Optional[Dict[str, str]]:
    """Semantic fallback. Never raises; None means 'not an action'.

    Embeddings first (cached examples + cosine similarity, threshold 0.70),
    then one Gemini classify call. A command mentioning a password or a
    submit is refused before either stage runs.
    """
    try:
        t = (text or "").strip()
        if not t:
            return None
        low = t.lower()
        if any(w in low for w in _FORBIDDEN):
            return None
        if doer.FIND_QUESTION.match(t):
            return None                    # "where is X": to be shown, never an action

        kind = _embedding_kind(t, llm, embed_fn)
        if kind is not None:
            action = _extract(kind, t)
            if action is not None:
                return action
        if llm is None:
            return None
        return _gemini_action(t, llm)
    except Exception as e:
        logger.warning("Semantic parse failed: %s", e)
        return None
