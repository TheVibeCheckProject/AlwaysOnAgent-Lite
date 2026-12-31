"""Local suggestions for explicit how-to questions. Never use them to execute a command."""
from __future__ import annotations

import re
from typing import Optional

# Match the entire goal. A trailing "back", "off", account name or destination can
# change the task. Only a small vocabulary of interchangeable phrases is offered.
_PATTERNS = (
    r"(?:change|set|switch|choose|pick) (?:my |the |a )?(?:desktop (?:background|picture|wallpaper)|wallpaper|picture behind (?:my|the) icons)",
    r"(?:make|create|add) (?:a |one )?(?:new )?folder",
    r"(?:print|print out) (?:this|my|the) document",
    r"(?:make (?:the |my )?(?:text|words|font) (?:larger|bigger)|increase (?:my |the )?(?:font|text) size)",
    r"(?:make (?:the |my )?(?:text|words|font) smaller|decrease (?:my |the )?(?:font|text) size)",
    r"(?:attach|add) (?:a |an |my |the )?(?:photo|image|picture) to (?:a |an |my |the )?(?:email|e-mail)",
    r"(?:take|capture|make) (?:a )?(?:screenshot|screen shot)",
    r"(?:change|adjust|set) (?:the |my )?(?:screen |display )?brightness",
    r"(?:empty|clear) (?:the |my )?recycle bin",
)


def topic(goal: str) -> Optional[int]:
    """Only for normalized goals. A match is a reason to ask, never consent."""
    for i, pattern in enumerate(_PATTERNS):
        if re.fullmatch(pattern, goal):
            return i
    return None
