"""Asking for something to be written: "type a 200 word story", "write a thank you email to my boss".

The AI writes it, and Lite puts it where the cursor is. Words to type exactly ("type hello") stay exactly that.
Before it (2026-12-29), "open notepad and type a 200 word story" typed the words "a 200 word story".

The AI is never given the person's own details: it leaves [my name] and the like, and Lite fills those in here.
"""
from __future__ import annotations

import re
from typing import Dict, Optional

from core import details, places

_KINDS = (r"story|stories|tale|poems?|haikus?|limericks?|sonnet|essays?|letter|e-?mail|paragraphs?|sentences?|jokes?|riddles?|"
          r"songs?|lyrics|rap|speech|toast|eulogy|summary|recipes?|review|apology|bio|biography|caption|article|"
          r"blog(?:\s+post)?|post|tweet|script|dialogue|monologue|resignation|invitation|introduction|description|"
          r"facts?|quotes?|slogans?|prayer|fable|fairy\s?tale|outline|obituary|complaint|proposal|cover\s+letter|"
          r"thank[\s\-]?yous?")
_NEED_MORE = r"message|text|list|report|reply|response|guide|instructions|ad|advert|plan|schedule|tips|ideas|names|reasons|words"
_VERB = (r"(?:type(?:\s+(?:up|out|in))?|write(?:\s+(?:up|out|down))?|compose|draft|make\s+up|come\s+up\s+with|generate|"
         r"put|add|insert)")
_HOW_MANY = r"(?:an?|some|another|one|two|three|four|five|six|seven|eight|nine|ten|\d+)"
_PLACE = r"(?:this|the|that|my|a|an)?\s*(?:new\s+|blank\s+|empty\s+)?"
_WHERE = (r"(?:notepad|sticky\s+notes?|text\s+box|chat\s+box|message\s+box|box|field|document|doc|page|chat|"
          r"text\s+file|window|e-?mail)")
_FIRST = re.compile(rf"^{_VERB}\s+(?:me\s+)?(?:(?:in|into|on|inside)\s+)(?P<at>{_PLACE}{_WHERE})\s*[,:]?\s+"
                    r"(?:me\s+)?(?P<about>\S.*)$", re.I)
_PLAIN = re.compile(rf"^{_VERB}\s+(?:me\s+|us\s+)?(?:up\s+)?(?P<about>\S.*)$", re.I)
_LAST = re.compile(rf"\s+(?:in|into|on|inside)\s+(?P<at>(?:this|the|that|my|a|an)?\s*(?:new\s+|blank\s+|empty\s+)?{_WHERE}|here)$",
                   re.I)
_ABOUT = re.compile(rf"^(?:{_HOW_MANY})[\s\-]+(?:[\w'\-]+[\s\-]+){{0,6}}?(?:(?:{_KINDS})\b|"
                    rf"(?:{_NEED_MORE})\s+(?:about|to|for|of|on|that|explaining|telling|asking|why)\b)|"
                    rf"^(?:{_KINDS})\s+(?:about|to|for|of|on)\b", re.I)
# "a thank-you note to my neighbor", "a note to my landlord about the leak": for the AI. "a note to call mum" and
# "a quick note about the meeting" are the person's own notes (doer._parse_note).
_SOMEONE = r"(?:my|our|his|her|their|the)"
_NOTE_TO = re.compile(rf"^{_HOW_MANY}[\s\-]+(?!(?:quick|new|sticky)[\s\-]+notes?\b)(?:[\w'\-]+[\s\-]+){{1,5}}?(?:notes?|cards?)\s+"
                      rf"(?:to\s+{_SOMEONE}|for|about|thanking|from)\b|"
                      rf"^{_HOW_MANY}[\s\-]+(?:[\w'\-]+[\s\-]+){{0,3}}?notes?\s+to\s+{_SOMEONE}\s+.*?"
                      r"\b(?:about|for|thanking|asking|explaining|because)\b", re.I)
_WRITE_ME = re.compile(rf"^(?:write|compose|draft)\s+(?:me\s+|us\s+)?(?:up\s+)?(?P<about>{_HOW_MANY}\s+\S.*)$", re.I)
MOST = 6000                                                  # letters: about 1000 words


def _for_the_ai(about: str) -> bool:
    return bool(_ABOUT.match(about) or _NOTE_TO.match(about))


def not_word_for_word(text: str, action: Optional[Dict[str, str]]) -> Optional[Dict[str, str]]:
    """What the AI fallback made of an ask, put right: "write a short something for someone" read as typing just those
    words is never what was meant ("type" is the word for that)."""
    if not action or action.get("kind") != "type":
        return action
    asked = re.sub(r"(?i)^(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?", "", text.strip().rstrip(".!?").strip())
    m = _WRITE_ME.match(asked)
    said = action.get("text", "").strip().rstrip(".!?").lower()
    return {"kind": "write", "about": m.group("about")} if m and said == m.group("about").strip().lower() else action


def parse(text: str) -> Optional[Dict[str, str]]:
    """ "write a 200 word story in notepad" -> {"kind": "write", "about": "a 200 word story", "app": "Notepad"}, or None
    when it's words to type as they are."""
    t = places._POLITE.sub("", (text or "").strip().rstrip(".!?").strip(), count=1) if text else ""
    if not t:
        t = (text or "").strip()
    m, at = _FIRST.match(t), ""
    if m:
        at = m.group("at")
    else:
        m = _PLAIN.match(t)
        if m is None:
            return None
    about = m.group("about").strip()
    last = _LAST.search(about)
    if last and _for_the_ai(about[:last.start()]):
        about, at = about[:last.start()], at or last.group("at")
    if about[:1] in "\"'\u201c\u2018" or not _for_the_ai(about):
        return None
    out = {"kind": "write", "about": about}
    if re.search(r"(?i)notepad", at):
        out["app"] = "Notepad"
    elif re.search(r"(?i)sticky", at):
        out["app"] = "Sticky Notes"
    return out


_PROMPT = (
    "Write what is asked for below. Your reply is put straight into the person's document or message, so reply with only "
    "the text itself: no introduction, no comments, no markdown, no choices to pick from. Keep to the length asked for; "
    "when none is, keep it short. Use straight quotes and plain hyphens.\n"
    "If it's from the person themselves (a letter, an email, an application), write exactly [my name], [my phone number], "
    "[my email address] or [my address] where those belong, and a short [blank to fill in] for any other fact about them: "
    "never make one up. Use a blank only when the text makes no sense without that fact: word it so none is needed "
    "('my cat', not '[my cat's name]'), and never a choice like [he/she]. In stories, poems, jokes and other made-up writing use no brackets at all, and invent any names.\n\n"
    "Asked for: ")


def compose(about: str, llm) -> str:
    """What was asked for, written. Raises core.llm.LLMUnavailable when no AI answers; "" when it said nothing."""
    msg, _route = llm.complete([{"role": "user", "content": _PROMPT + about}], max_tokens=4000, temperature=0.8,
                               timeout=45)
    return tidy(msg.get("content") or "")


def tidy(text: str) -> str:
    """Without what a chat reply has and a document shouldn't: code fences, bold marks, headings; the person's details
    put in."""
    t = text.replace("\r\n", "\n").strip()
    t = re.sub(r"^```\w*\n|\n?```$", "", t)
    t = re.sub(r"(?m)^#{1,6}\s+", "", t)
    t = re.sub(r"\*\*(\S(?:.*?\S)?)\*\*", r"\1", t)
    for a, b in (("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2014", " - "), ("\u2013", "-"),
                 ("\u2026", "..."), ("\u00a0", " ")):
        t = t.replace(a, b)
    t = re.sub(r"[ \t]+\n", "\n", re.sub(r"(?<=\S) +- +", " - ", t))
    if len(t) > MOST:
        t = t[:MOST].rsplit(".", 1)[0] + "."

    def fill(m):
        keys = details.named(m.group(1))
        known, _missing = details.values(keys) if keys and len(keys) == 1 else ({}, [])
        return known.get(keys[0], m.group(0)) if known else m.group(0)
    return re.sub(r"\[(my [\w ]{3,20})\]", fill, t, flags=re.I).strip()
