"""The list that ships with Lite of the open source it's made with: every library, its license, and the license's words.

Libraries are found from requirements.txt and what those need in turn, as installed here, so the list is right for the
build it goes into. A library whose license isn't a known open source one stops the build: everything in Lite has to be."""
from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path
from typing import Dict, List

BASE_DIR = Path(__file__).resolve().parent.parent
OPEN = re.compile(r"\b(MIT|BSD|Apache|ISC|MPL|Mozilla Public|LGPL|Lesser General|PSF|Python Software Foundation|Unlicense|HPND|CMU|Zlib|0BSD)\b", re.I)
# These leave the license out of their details, or name an extra one that isn't about their code. Read by hand:
READ = {"clr-loader": "MIT", "clr_loader": "MIT", "qrcode": "BSD-3-Clause", "proxy-tools": "MIT", "proxy_tools": "MIT"}
OUR_OWN = [("Gochi Hand, the handwriting", "SIL Open Font License 1.1", "static/fonts/OFL_gochi_hand.txt"),
           ("Inter, the lettering", "SIL Open Font License 1.1", "static/fonts/OFL_inter.txt")]


def _key(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _wanted(line: str) -> str:
    """The library a requirement line asks for on this computer, or ""."""
    line = line.split("#")[0].strip()
    if not line or line.startswith("-"):
        return ""
    need, _, only = line.partition(";")
    if only and ("extra" in only or not _holds(only)):
        return ""
    return re.match(r"[\w.-]+", need.strip())[0]


def _holds(marker: str) -> bool:
    try:
        from packaging.markers import Marker
    except ImportError:
        from pip._vendor.packaging.markers import Marker
    return Marker(marker.strip()).evaluate({"extra": ""})


def libraries() -> Dict[str, metadata.Distribution]:
    todo = [_wanted(x) for x in (BASE_DIR / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    found: Dict[str, metadata.Distribution] = {}
    while todo:
        name = todo.pop()
        if name and _key(name) not in found:
            found[_key(name)] = d = metadata.distribution(name)
            todo += [_wanted(r) for r in d.requires or []]
    return dict(sorted(found.items()))


def license_of(d: metadata.Distribution) -> str:
    md = d.metadata
    kinds = [c.split("::")[-1].strip() for c in md.get_all("Classifier") or [] if c.startswith("License ::")]
    named = md.get("License-Expression") or "; ".join(kinds) or (md.get("License") or "").strip().splitlines()[:1]
    return READ.get(md["Name"]) or READ.get(_key(md["Name"])) or (named if isinstance(named, str) else "".join(named)) or "unknown"


def _words_of(d: metadata.Distribution) -> str:
    texts: List[str] = []
    for f in d.files or []:
        if re.match(r"(?i)(licen[cs]e|copying|notice|copyright)", Path(str(f)).name) and Path(str(f)).suffix.lower() in ("", ".txt", ".md", ".rst"):
            try:
                texts.append(f.locate().read_text(encoding="utf-8", errors="replace").strip())
            except OSError:
                continue
    return "\n\n".join(dict.fromkeys(texts))


def write(to: Path) -> int:
    parts, closed = [], []
    for d in libraries().values():
        kind = license_of(d)
        if not OPEN.search(kind):
            closed.append(f"{d.metadata['Name']}: {kind}")
        home = d.metadata.get("Home-page") or next((u.split(",", 1)[1].strip() for u in d.metadata.get_all("Project-URL") or []), "")
        parts.append((f"{d.metadata['Name']} {d.version}", kind, home, _words_of(d)))
    if closed:
        raise SystemExit("Not known to be open source, so not allowed in Lite: " + "; ".join(closed))
    py = Path(sys.base_prefix) / "LICENSE.txt"
    parts.append((f"Python {sys.version.split()[0]}", "Python Software Foundation License", "https://www.python.org",
                  py.read_text(encoding="utf-8", errors="replace").strip() if py.exists() else ""))
    parts += [(name, kind, "", (BASE_DIR / f).read_text(encoding="utf-8").strip()) for name, kind, f in OUR_OWN]
    line = "=" * 78
    text = ["AlwaysOnAgent Lite is open source (MIT License, by The Vibe Check Project).",
            "It's made with these open source parts. Thank you to everyone who made them.", ""]
    text += [f"  {name}  ({kind})" for name, kind, _, _ in parts]
    for name, kind, home, words in parts:
        text += ["", line, f"{name}", f"License: {kind}"] + ([home] if home else []) + ["", words or "(The license's words are at the address above.)"]
    to.write_text("\n".join(text) + "\n", encoding="utf-8")
    return len(parts)


if __name__ == "__main__":
    print(write(Path(sys.argv[1] if len(sys.argv) > 1 else "OPEN-SOURCE-PARTS.txt")), "parts")
