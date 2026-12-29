"""The person's own details, when they ask for them by name: "type my name, address and phone number".

They come from what's saved in Lite (the profile the form filler uses), then from what the chat remembers ("My phone
number is ..."). All on this computer: the details are never sent to an AI, and never written in the log.
Before it (2026-12-29), "type my name" typed the words "my name".
"""
from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Tuple

from core import profile_questions
from core.config import load_config

logger = logging.getLogger("Details")

# What people say -> the profile's own name for it. Longest first where one starts another
_ITEMS: Tuple[Tuple[str, str], ...] = (
    (r"first\s+name", "first_name"), (r"(?:last|family)\s+name|surname", "last_name"),
    (r"middle\s+name", "middle_name"), (r"nick\s?name", "nickname"), (r"(?:full\s+|whole\s+)?name", "full_name"),
    (r"e-?mail(?:\s+address)?", "email"),
    (r"(?:(?:cell|mobile|home|tele)?\s*phone|cell|mobile|contact)(?:\s+(?:number|no|#))?|number", "phone"),
    (r"(?:full\s+|home\s+|mailing\s+|street\s+|postal\s+|house\s+)?address", "address"),
    (r"(?:zip|postal)(?:\s?code)?|post\s?code", "zip"), (r"city|town", "city"), (r"state|province", "state"),
    (r"country", "country"), (r"date\s+of\s+birth|birth\s?date|birthday|dob", "dob"),
    (r"company(?:\s+name)?|employer", "company"),
)
_ITEM = re.compile("|".join(f"(?P<k{i}>{words})(?!\\w)" for i, (words, _key) in enumerate(_ITEMS)), re.I)
_BETWEEN = re.compile(r"(?:\s|,|;|&|\+|\band\b|\bthen\b|\balso\b|\bmy\b|\bin\s+(?=my\b))*", re.I)
SAYS = {"full_name": "name", "dob": "date of birth", "zip": "zip code", "phone": "phone number",
        "email": "email address"}


def named(text: str) -> Optional[List[str]]:
    """ "my name, address and phone number" -> ["full_name", "address", "phone"], or None when it's anything else.
    It has to start with "my", and be nothing but details: "my name is Sam" is typed as it is."""
    t = (text or "").strip().rstrip(".!?").strip()
    m = re.match(r"(?i)(?:(?:in|out|down)\s+)?(?:all\s+(?:of\s+)?)?my\s+(?:own\s+)?", t)
    if m is None:
        return None
    at, keys = m.end(), []
    while at < len(t):
        item = _ITEM.match(t, at)
        if item is None:
            return None
        key = _ITEMS[int(item.lastgroup[1:])][1]
        if key not in keys:
            keys.append(key)
        at = _BETWEEN.match(t, item.end()).end()
    return keys or None


def _remembered(facts: List[str], key: str) -> str:
    """One detail from what the chat remembers about them. Only when the fact is plainly theirs: "User's mum's phone
    number is ..." isn't."""
    words = {"phone": r"(?:(?:cell|mobile|home)\s+)?(?:phone|cell|mobile)(?:\s+number)?", "email": r"e-?mail(?:\s+address)?",
             "address": r"(?:(?:home|mailing|street)\s+)?address", "full_name": r"(?:full\s+)?name",
             "dob": r"date\s+of\s+birth|birthday", "company": r"company|employer"}.get(key)
    if words is None:
        words = re.escape(key.replace("_", " "))
    looks = {"phone": r"\+?[\d(][\d\s().\-]{6,}\d", "email": r"[^\s@]+@[^\s@]+\.\w+"}.get(key, r"\S.*?")
    for fact in facts:                                       # the latest first
        m = re.match(rf"(?i)^(?:the\s+)?(?:my|user'?s?|the\s+user'?s)\s+(?:{words})\s*(?:is|:|=)\s*(?P<v>{looks})[.\s]*$",
                     fact.strip().replace("\u2019", "'"))
        if m:
            return m.group("v").strip()
    return ""


def _facts() -> List[str]:
    try:
        from core.memory import MemoryDB
        return MemoryDB().get_latest_memories(200)
    except Exception as e:
        logger.warning("Couldn't read what's remembered: %s", type(e).__name__)
        return []


def values(keys: List[str]) -> Tuple[Dict[str, str], List[str]]:
    """({key: what to type}, [keys nobody has told Lite])."""
    try:
        saved = {str(k): str(v).strip() for k, v in (load_config().get("profile") or {}).items() if v}
    except Exception:
        saved = {}
    facts: Optional[List[str]] = None
    out, missing = {}, []
    for key in keys:
        value = saved.get(key, "")
        if not value and key == "full_name":
            value = " ".join(saved[k] for k in ("first_name", "last_name") if saved.get(k))
        if not value and key in ("first_name", "last_name") and len(saved.get("full_name", "").split()) > 1:
            value = saved["full_name"].split()[0 if key == "first_name" else -1]
        if not value:
            facts = _facts() if facts is None else facts
            value = _remembered(facts, key)
        if value and key == "address":                       # the whole of it, when it's kept in parts
            has = value.lower()
            area = " ".join(saved[k] for k in ("state", "zip") if saved.get(k) and saved[k].lower() not in has)
            city = saved.get("city", "")
            value = ", ".join(p for p in (value, city if city.lower() not in has else "", area) if p)
        if value:
            out[key] = value
        else:
            missing.append(key)
    return out, missing


def ask_for(missing: List[str]) -> str:
    """Leaves a question in Lite's chat for each one (as the form filler does). What to say in the bar."""
    names = [SAYS.get(k, k.replace("_", " ")) for k in missing]
    for key, name in zip(missing, names):
        profile_questions.add(name.capitalize(), f"What is your {name}?", key)
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    return f"I don't know your {listed} yet, so I didn't type. Say hi in Lite's chat and I'll ask you there."
