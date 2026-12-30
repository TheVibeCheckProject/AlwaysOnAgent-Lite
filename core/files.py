"""Finding files on the computer: "find any mp4 files", "find my resume on my computer", "look in my downloads for the
tax pdf". File Explorer opens with the results, newest first.

Before it (2026-12-29), "find any mp4 files" looked for those words on the screen, and "search for mp4 files on my
computer" looked for a search box to type them into.

"Find" is mostly about the screen ("find the print button": core/point_me.py), so a request only counts as files when
it says so: a file type, "files", "called ...", "on my computer" or one of the folders.
Windows' own search does the looking, so nothing is sent anywhere, and nothing is opened, moved or deleted.
Windows-only.
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
import time
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import quoteattr

from core import places

logger = logging.getLogger("Files")

# What people call a sort of file: the endings it has, or Windows' own word for it ("kind:...")
_EXTENSIONS = ("mp4 mov avi mkv wmv webm m4v mp3 wav m4a flac aac ogg jpg jpeg png gif bmp webp heic svg psd ico pdf doc "
               "docx odt rtf txt md xls xlsx csv ppt pptx zip rar 7z exe msi iso apk epub json xml html py js blend "
               "stl obj fbx glb ttf otf").split()
_SAME = {"jpg": ("jpg", "jpeg"), "jpeg": ("jpg", "jpeg"), "doc": ("doc", "docx"), "xls": ("xls", "xlsx"),
         "ppt": ("ppt", "pptx"), "html": ("html", "htm")}
_SORTS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (r"word (?:documents?|docs?)|word(?= files?\b)", ("doc", "docx")),
    (r"(?:excel |google )?(?:spreadsheets?|spread sheets?)|excel(?= files?\b)", ("xls", "xlsx", "csv")),
    (r"power ?points?(?: presentations?)?|presentations?|slide ?shows?", ("ppt", "pptx")),
    (r"text(?= (?:files?|documents?)\b)", ("txt",)),
    (r"videos?|movies?|video clips?", ("kind:video",)),
    (r"pictures?|photos?|images?|pics?", ("kind:picture",)),
    (r"songs?|music|audio", ("kind:music",)),
    (r"documents?|docs", ("kind:document",)),
    (r"folders?", ("kind:folder",)),
)
_TYPES = [(re.compile(rf"(?<![\w.])(?:{words})(?!\w)"), kinds) for words, kinds in _SORTS]
_ENDING = re.compile(rf"(?<!\w)\.?({'|'.join(sorted(_EXTENSIONS, key=len, reverse=True))})(?:'?s)?(?!\w)")

_VERB = re.compile(
    r"^(?:(?P<search>(?:(?:do|run)\s+a\s+)?search(?:\s+(?:for|up))?|look(?:\s+(?:for|up))|hunt\s+for)|"
    r"(?:help\s+me\s+)?(?:find|locate)(?:\s+me)?|show(?:\s+me)?|list|get\s+me|give\s+me|see|"
    r"where(?:'s|\s+is|\s+are|\s+did\s+i\s+(?:put|save))|do\s+i\s+have|i\s+(?:can't|cannot|cant)\s+find|"
    r"(?:i'm|i\s+am|im)\s+looking\s+for|i\s+(?:lost|have\s+lost))\s+(?P<what>\S.*)$")
_COMPUTER = (r"(?:(?:my|the|this|our)\s+)?(?:(?:whole|entire)\s+)?"
             r"(?:computer|pc|laptop|machine|hard\s?drive|hard\s?disk|disk|drive|files|folders|file\s+explorer)")
_FOLDERS = {"download": "downloads", "document": "documents", "picture": "pictures", "photo": "pictures",
            "music": "music", "video": "videos", "desktop": "desktop"}
_FOLDER = rf"(?:(?:my|the|our)\s+)?(?P<folder>{'|'.join(_FOLDERS)})s?(?:\s+(?:folder|directory))?"
_IN = r"(?:somewhere\s+|anywhere\s+)?(?:on|in|inside|within|from|through|across)"
_WHERE_LAST = re.compile(rf"\s+{_IN}\s+(?:{_COMPUTER}|{_FOLDER})$")
# "search my downloads for pdfs", "look on my computer for the taxes"
_WHERE_FIRST = re.compile(rf"^(?:search|look|check|go)(?:\s+{_IN})?\s+(?:{_COMPUTER}|{_FOLDER})\s+(?:for|and\s+find)\s+"
                          r"(?P<what>\S.*)$")
_ON_SCREEN = re.compile(r"\b(?:on|in|from)\s+(?:(?:my|the|this)\s+)?(?:screen|page|web\s?page|website|web\s?site|site|tab|"
                        r"window|browser|internet|web|google|youtube|amazon)\b|"
                        r"\b(?:button|icon|symbol|logo|sign|tab|menu|link|box|bar|field|page|window|option|options|settings?|column|"
                        r"section|checkbox|toolbar|cursor|heading|version)$")
_CALLED = re.compile(r"^(?P<of>.*?)\b(?:called|named|titled|(?:with|that\s+(?:has|have|says?))\s+"
                     r"(?:the\s+(?:name|words?)\s+)?(?P<w>\S.*?)\s+in\s+(?:the|its|their)\s+names?$)\s*(?P<name>.*)$")
_WHEN = re.compile(r"\s+(?:from|i\s+(?:made|saved|had|took|got|downloaded))(?:\s+(?:from\s+)?(?:today|yesterday|"
                   r"(?:this|last)\s+(?:week|month|year)|recently|earlier|before))?$")
# Which come first: the newest, unless they say otherwise
_ORDERS = {"biggest": ("System.Size", "descending"), "smallest": ("System.Size", "ascending"),
           "oldest": ("System.DateModified", "ascending"), "newest": ("System.DateModified", "descending")}
_ORDER = re.compile(r"\b(?:(?P<biggest>biggest|largest|huge|hugest|big|large)|(?P<smallest>smallest)|(?P<oldest>oldest)|"
                    r"(?P<newest>newest|latest|most recent))\b")
# "my ..." one of these is a file, even without the word: "find my resume" (the AI circled a stray word instead)
_PAPERS = re.compile(r"^(?:my|our)\s+(?:\S+\s+){0,2}?(?:resumes?|r\u00e9sum\u00e9s?|cv|cover\s+letters?|tax(?:es)?|"
                     r"tax\s+returns?|invoices?|receipts?|homework|essays?|contracts?|lease|screenshots?|manuscript|"
                     r"book\s+report|budget|paystubs?|pay\s+stubs?|w-?2s?|scans?)$")
# Words that say nothing about which file. The newest come first anyway, so "latest" is taken care of
_FILLER = set("a an the this that these those my our your any all every each some of in on for from to and or with file "
              "files one ones it stuff thing things i have saved recent recently new last old please me "
              "called named titled there is are which type types kind kinds format".split())


def _clean(text: str) -> str:
    t = places.tidy(text).lower().replace("\u2019", "'")
    t = re.sub(r"[^\w\s'.\-]+", " ", t)
    t = re.sub(r"\.+(?=\s|$)", " ", t)
    t = places._POLITE.sub("", re.sub(r"\s+", " ", t).strip(), count=1)
    while (shorter := re.sub(r"\s+(?:please|for\s+me|now|again|quickly)$", "", t)) != t:
        t = shorter
    return t


def _sorts(what: str) -> Tuple[List[str], str]:
    """The sorts of file named in it, and what's left: "tax pdfs" -> (["pdf"], "tax")."""
    kinds: List[str] = []

    def take(these) -> str:
        kinds.extend(k for k in these if k not in kinds)
        return " "
    for pattern, these in _TYPES[:4]:                        # "word documents" before "documents"
        what = pattern.sub(lambda _m, these=these: take(these), what)
    what = _ENDING.sub(lambda m: take(_SAME.get(m.group(1), (m.group(1),))), what)
    if not kinds:
        for pattern, these in _TYPES[4:]:
            what = pattern.sub(lambda _m, these=these: take(these), what)
    else:                                                    # "mp4 videos": the ending already says it
        what = re.sub(r"\b(?:videos?|movies?|pictures?|photos?|images?|songs?|documents?|docs?)\b", " ", what)
    return kinds, what


def _words(name: str) -> List[str]:
    """The words to look for in a file's name. Without an "s" at the end: "taxes" also finds "Tax return"."""
    out = []
    for w in re.findall(r"[\w']+", name.replace("_", " ")):
        w = re.sub(r"'s?$|'", "", w)
        if not w or w in _FILLER:
            continue
        if len(w) > 4 and not w.endswith("ss"):
            w = re.sub(r"(?<=x|z)es$|(?<=ch|sh|ss)es$|s$", "", w) if not re.search(r"(?:ch|sh|ss)es$", w) else w[:-2]
        if w not in out:
            out.append(w)
    return out


def on_screen(what: str) -> bool:
    """Whether it's a thing on the screen ("the view button") rather than a file."""
    return bool(_ON_SCREEN.search(_clean(what)))


def looking_for(what: str, where: str = "") -> Optional[Dict[str, str]]:
    """The action for files like `what`, or None when that names nothing to look for. where: "" for the whole
    computer, or a folder's place key ("downloads")."""
    what = re.sub(r"\s+", " ", _clean(what)).strip()
    called, first = _CALLED.match(what), None
    if called is None and (first := _ORDER.search(what)):
        what = what[:first.start()] + what[first.end():]
    kinds, rest = _sorts(called.group("of") if called else what)
    words = _words((called.group("w") or called.group("name")) if called else rest)
    if not kinds and not words:
        return None
    out = {"kind": "files", "types": " ".join(kinds), "name": " ".join(words)}
    if first and first.lastgroup != "newest":
        out["first"] = first.lastgroup
    return {**out, "in": where} if where else out


def _taken_apart(text: str) -> Optional[Tuple[str, str, bool, bool]]:
    """(what they're after, the folder, whether they said where, whether it's "search for")."""
    t = _clean(text)
    m = _WHERE_FIRST.match(t)
    if m:
        return m.group("what"), _FOLDERS.get(m.group("folder") or "", ""), True, False
    m = _VERB.match(t)
    if m is None:
        return None
    what, search = m.group("what"), bool(m.group("search"))
    at = _WHERE_LAST.search(" " + what)
    if at is None:
        return what, "", False, search
    return (" " + what)[:at.start()].strip(), _FOLDERS.get(at.group("folder") or "", ""), True, search


def _is_place(what: str) -> bool:
    bare = re.sub(r"^(?:my|the)\s+", "", what)
    return places.named(bare) is not None and not _sorts(bare)[0]


def parse(text: str) -> Optional[Dict[str, str]]:
    """ "find any mp4 files" -> {"kind": "files", "types": "mp4", "name": ""}, or None when it isn't plainly about
    files on the computer."""
    asked = _taken_apart(text)
    if asked is None or not asked[0]:
        return None
    what, folder, said_where, search = asked
    if re.match(r"(?:how|when|why|who|where|what)\b", what) or _ON_SCREEN.search(what) or _ON_SCREEN.search(_clean(text)):
        return None
    what = _WHEN.sub("", what)
    if said_where:                                           # "where is the recycle bin on my computer": not a file
        return None if _is_place(what) else looking_for(what, folder)
    what = re.sub(rf"^the\s+(?={_ORDER.pattern})", "all ", what)
    if _CALLED.match(what) and re.search(r"\b(?:files?|folders?)\b", what.split(" called ")[0]) \
            or _CALLED.match(what) and _sorts(_CALLED.match(what).group("of"))[0]:
        return looking_for(what)
    if re.match(r"(?:the|this|that|these|those)\b", what):
        return None                                          # "show me the pdf files": the ones on the page
    if len(re.split(r"\s+and\s+", what)) > 1 and _words(_sorts(what)[1]):
        return None                                          # "find mp4 files and play the first one"
    kinds, rest = _sorts(what)
    files, loose = bool(re.search(r"\bfiles?$", what)), _words(rest)
    if search:                                               # may well be meant for the page's own search box
        return looking_for(what) if kinds and files and not loose else None
    mine = bool(re.match(r"(?:my|our|all|any|every|some)\b", what))
    ending = any(not k.startswith("kind:") for k in kinds)
    many = files and what.endswith("s") or bool(re.search(r"s$", what))
    if kinds and (files and many or mine or ending and many) or files and mine and loose or _PAPERS.match(what):
        return looking_for(what)
    return None


def maybe(text: str) -> Optional[Dict[str, str]]:
    """For a "find my resume" that isn't on the screen: the search to offer instead, or None."""
    asked = _taken_apart(text)
    if asked is None or _is_place(asked[0]) or _ON_SCREEN.search(_clean(text)) or re.match(r"(?:how|when|why|who|where|what)\b", asked[0]):
        return None
    found = looking_for(asked[0], asked[1])
    return found if found and len(found["name"].split()) <= 4 else None


def title(action: Dict[str, str]) -> str:
    """What the results are called, in the bar and on the window: "mp4 files", "files named tax, in Downloads"."""
    kinds = [k for k in action.get("types", "").split() if k]
    says = {"kind:video": "videos", "kind:picture": "pictures", "kind:music": "music", "kind:document": "documents",
            "kind:folder": "folders"}
    endings = [k for k in kinds if k not in says]
    what = " and ".join([says[k] for k in kinds if k in says] + ([f"{', '.join(endings)} files"] if endings else []))
    out = what or "files"
    if action.get("name"):
        out += f" named {action['name']}"
    return out + (f" in {action['in'].capitalize()}" if action.get("in") else "")


# ---------------- showing them ----------------

# Programs' own files, which nobody is looking for: they'd bury "resume" under 400 others
_JUNK = ("\\AppData\\", "\\node_modules\\", "\\.gradle\\", "\\site-packages\\", "\\.git\\", "\\__pycache__\\")
_NOT_THEIRS = re.compile(r"(?i)^(?:windows(?:\.old)?|program files(?: \(x86\))?|programdata|users|perflogs|recovery|intel|"
                         r"amd|nvidia|drivers|inetpub|te?mp|onedrivetemp|msocache|xboxgames|python\d*|"
                         r"documents and settings|system volume information|\$.*|config\.msi)$")
_HIDDEN = 0x2 | 0x4                                          # Windows' hidden and system marks
_KNOWN = {"downloads": "shell:Downloads", "documents": "shell:Personal", "pictures": "shell:My Pictures",
          "music": "shell:My Music", "videos": "shell:My Video", "desktop": "shell:Desktop"}

FOLDER_KEYS = tuple(_KNOWN)


def _folder_path(key: str) -> str:
    return str(places._shell().NameSpace(_KNOWN[key]).Self.Path)     # wherever OneDrive moved it


def _everywhere() -> List[str]:
    """Where someone's own files are: their user folder first (Windows has it indexed, so those show at once), then
    the other folders on the drives, the ones used last first."""
    import psutil
    home, more = os.path.expanduser("~"), []
    system = os.environ.get("SystemDrive", "C:").upper()
    for disk in psutil.disk_partitions():
        if "fixed" not in disk.opts:
            continue
        if not disk.device.upper().startswith(system):
            more.append((0.0, disk.device))
            continue
        with os.scandir(disk.device) as found:
            for f in found:
                try:
                    if f.is_dir() and not _NOT_THEIRS.match(f.name) and not f.stat().st_file_attributes & _HIDDEN:
                        more.append((f.stat().st_mtime, f.path))
                except OSError:
                    pass
    return [home] + [path for _t, path in sorted(more, reverse=True)]


def _is(prop: str, how: str, value: str) -> str:
    return (f'<condition type="leafCondition" property="{prop}" operator="{how}" propertyType="wstr" '
            f'value={quoteattr(value)} />')


def _group(how: str, parts: List[str]) -> str:
    return parts[0] if len(parts) == 1 else f'<condition type="{how}Condition">{"".join(parts)}</condition>'


def saved_search(action: Dict[str, str], where: List[str]) -> str:
    """Windows' own saved search, as Explorer writes it: it can look in several folders and put the newest first,
    which a search-ms: link can't."""
    by, way = _ORDERS[action.get("first") or "newest"]
    kinds = [_is("System.Kind", "eq", k[5:]) if k.startswith("kind:") else _is("System.FileExtension", "eq", "." + k)
             for k in action.get("types", "").split()]
    wanted = [_group("or", kinds)] if kinds else []
    wanted += [_is("System.FileName", "contains", w) for w in action.get("name", "").split()]
    if not action.get("in"):
        wanted += [f'<condition type="notCondition">{_is("System.ItemPathDisplay", "contains", j)}</condition>'
                   for j in _JUNK]
    return ('<?xml version="1.0" encoding="utf-8"?><persistedQuery version="1.0"><viewInfo viewMode="details" '
            f'iconSize="16"><sortList><sort viewField="{by}" direction="{way}"/></sortList></viewInfo>'
            f'<query><conditions>{_group("and", wanted)}</conditions><kindList><kind name="item"/></kindList><scope>'
            + "".join(f"<include path={quoteattr(p)} />" for p in where) + "</scope></query></persistedQuery>")


def _windows() -> Dict[int, object]:
    """The File Explorer windows open now."""
    out, all_of_them = {}, places._shell().Windows()
    for i in range(all_of_them.Count):
        try:
            window = all_of_them.Item(i)
            out[int(window.HWND)] = window
        except Exception:                                    # closed, or still opening
            pass
    return out


def _put_in_order(before: Dict[int, object], action: Dict[str, str], seconds: float = 5.0) -> bool:
    """Explorer sorts any search by how well it matches, whatever the saved search says: the window that just opened is
    told the order here. More files that turn up later land in their place."""
    by, way = _ORDERS[action.get("first") or "newest"]
    want = f"prop:{'-' if way == 'descending' else ''}{by};"
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        for hwnd, window in _windows().items():
            if hwnd in before:
                continue
            try:
                window.Document.SortColumns = want
                if window.Document.SortColumns == want:
                    return True
            except Exception:                                # not ready yet
                pass
        time.sleep(0.2)
    return False


def go(action: Dict[str, str]) -> Optional[str]:
    """Opens File Explorer with the files. What to tell them, or None when Windows wouldn't."""
    try:
        where = [_folder_path(action["in"])] if action.get("in") else _everywhere()
        folder = os.path.join(tempfile.gettempdir(), "AlwaysOnAgent Lite searches")
        os.makedirs(folder, exist_ok=True)
        name = title(action)
        file = re.sub(r"[^\w ,\-]", "", name[:1].upper() + name[1:])[:80].strip() or "Files"
        path = os.path.join(folder, f"{file}.search-ms")     # its name is the window's title
        with open(path, "w", encoding="utf-8") as f:
            f.write(saved_search(action, where))
        before = _windows()
        os.startfile(path)
        said = f"{'Here are the' if action.get('in') else 'Looking for'} {name}"
        return f"{said}, {action.get('first') or 'newest'} first" if _put_in_order(before, action) else said
    except Exception as e:
        logger.warning("Couldn't search for %s: %s", action, e)
        return None
