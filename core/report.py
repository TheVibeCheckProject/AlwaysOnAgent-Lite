"""Tell the maker: a short report about what went wrong, for the person to read, change and send.

Nothing goes anywhere until they press Send it, and then only the words in the box (and their email address, if they
want an answer and typed one). The last trouble is only remembered while Lite runs, never written down, and the report
holds what they asked, the step it stopped at, and the versions of Lite and Windows: no picture of the screen, no names
of files, no key, nothing that says who they are. It goes to a small inbox of our own (workers/lite-reports.js in the
Website repo), which emails it to us. Their own email program is there for anyone who'd rather, or when that's down."""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import sys
import urllib.error
import urllib.request
import webbrowser
from typing import Dict, Optional
from urllib.parse import quote

from core.version import __version__

logger = logging.getLogger("Report")

TO = "wecare@thevibecheckproject.com"
SUBJECT = "AlwaysOnAgent Lite: something went wrong"
OWN_WORDS = "What happened, in my own words:\n"
INBOX = "https://vibe-reports.caseagent72401.workers.dev/report"
LONGEST = 4000                            # letters; the inbox takes no more
ADDRESS = re.compile(r"[^\s@<>,;:\"]+@[^\s@<>,;:\"]+\.[^\s@<>,;:\"]+")
LONGEST_LINK = 1900                       # Windows cuts a longer one off

_last: Optional[Dict[str, str]] = None


def remember(goal: str, step: str = "", said: str = "", by: str = "") -> None:
    """The lesson that just went wrong. by: whether Lite knew its steps already or the AI worked them out."""
    from core.teach import covered
    global _last
    _last = {k: covered(v) for k, v in {"goal": goal, "step": step, "said": said, "by": by}.items()}


def forget() -> None:
    global _last
    _last = None


def windows() -> str:
    if sys.platform != "win32":
        return sys.platform
    v = sys.getwindowsversion()
    return f"Windows {'11' if v.build >= 22000 else '10'} (build {v.build})"


def words() -> str:
    lines = [OWN_WORDS, ""]
    if _last:
        lines += [f"What I asked: {_last['goal']}"]
        lines += [f"Where it stopped: {_last['step']}"] if _last["step"] else []
        lines += [f"What Lite said: {_last['said']}"] if _last["said"] else []
        lines += [f"The steps came from: {_last['by']}"] if _last["by"] else []
    return "\n".join(lines + [f"Lite {__version__} on {windows()}"])


def send(text: str, reply: str = "", number: str = "") -> str:
    """Sends the words in the box. "" when they've arrived, or what to tell them. number: the same for every try at
    sending one report, so an answer lost on the way doesn't make it two."""
    text, reply = (text or "").strip(), (reply or "").strip()
    if not text:
        return "Write a few words first."
    if len(text) > LONGEST:
        return "That's a bit too long to send. Could you make it shorter?"
    if reply and (len(reply) > 200 or not ADDRESS.fullmatch(reply)):
        return "That email address doesn't look right. Fix it, or leave it empty."
    body = json.dumps({"id": number or secrets.token_urlsafe(16), "text": text, "reply": reply}).encode("utf-8")
    ask = urllib.request.Request(INBOX, data=body, method="POST", headers={
        "Content-Type": "application/json", "X-Lite": "report", "User-Agent": "AlwaysOnAgent-Lite"})
    try:
        with urllib.request.urlopen(ask, timeout=12) as r:
            if json.loads(r.read().decode("utf-8")).get("received"):
                return ""
    except urllib.error.HTTPError as e:
        logger.info("The report wasn't taken: %s", e.code)
        if e.code == 429:
            return "You've sent a few already, thank you! Please try this one again in an hour."
    except (urllib.error.URLError, OSError, ValueError) as e:
        logger.info("The report couldn't be sent: %s", type(e).__name__)
    return "It couldn't be sent just now. Your words are still here: try again, or use your own email."


def link(text: str) -> str:
    return f"mailto:{TO}?subject={quote(SUBJECT)}&body={quote(text.replace(chr(13), '').replace(chr(10), chr(13) + chr(10)))}"


def open_email(text: str) -> bool:
    """Opens a new email in their own email program, filled in. False when there's none, or it's too long for one."""
    to = link(text)
    if len(to) > LONGEST_LINK:
        return False
    try:
        if sys.platform == "win32":
            os.startfile(to)
            return True
        return webbrowser.open(to)
    except OSError as e:
        logger.info("No email program: %s", e)
        return False
