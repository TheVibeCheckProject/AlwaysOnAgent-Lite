"""The onboarding's "how to get a free key" clips: each step's page is captured in a real browser (Edge), the button
to press is found by what it says, and EditStudio (../EditStudio) turns the capture into a short clip: the whole
page, a zoom in, a ring around the button, a caption. Output: static/img/walkthrough/<step>.mp4 and .png (the last
frame, the video's poster).

    python scripts/walkthrough.py                    every step
    python scripts/walkthrough.py --only groq_1      some steps (comma-separated)
    python scripts/walkthrough.py --list             the steps

Made here, with no account at all: the sign-in pages anyone sees first (gemini_1, groq_1). The `local:` step kind
captures a page of this folder (Lite's own screens) the same way, with a made-up key put in a box first.

The signed-in steps (gemini_2-4, groq_2-4: create the key, copy it) are NOT made here. A script never signs in to a
real account: Google blocks it and can lock the account (2026-10-28). They were captured by AgentComputerUse's
observe/act in the owner's own already-signed-in Edge, with the email, avatar and key covered by EditStudio's
`cover` edit and the test key deleted afterwards. Redo them the same way when Google or Groq change those pages.

A button that can't be found stops the run with its name: the clip is never made with a ring in the wrong place.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from playwright.sync_api import Page, TimeoutError as PWTimeout, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "static" / "img" / "walkthrough"
RAW_DIR = ROOT / ".walkthrough_raw"              # the unedited captures: never committed
STUDIO = Path(os.environ.get("EDITSTUDIO_DIR", ROOT.parent / "EditStudio")) / "studio.py"

VIEWPORT = {"width": 1280, "height": 800}
SCALE = 2                                         # captured at 2x, so the zoom stays sharp
FAKE_KEY = "AIzaSyD-made-up-for-the-walkthrough-0000"

# Lite's setup screen without the app behind it: the splash hidden, the wizard shown
SHOW_SETUP_JS = """() => {
  const splash = document.getElementById("app-splash");
  if (splash) splash.style.display = "none";
  const wizard = document.getElementById("onboarding-modal");
  if (wizard) wizard.style.display = "flex";
}"""


@dataclass
class Step:
    name: str
    url: str            # a web address, or local:<path> for a page of this folder
    role: str           # the button's role and the text on it, or role "css" and a CSS selector
    label: str
    caption: str
    where: str = "bottom"   # the caption's place: top when something to click sits at the bottom
    to_role: str = ""       # ring everything from the first element down to this one (a set of choices)
    to_label: str = ""
    fill: float = 0.4       # how close the zoom gets (lower shows more of the page around the button)
    paste: str = ""         # CSS selector of a box to put FAKE_KEY in first


STEPS = [
    Step("gemini_1", "https://aistudio.google.com/app/apikey", "textbox", "email or phone",
         "Type your email, then click Next", where="top", fill=0.3),
    Step("groq_1", "https://console.groq.com/login", "button", "google",
         "Sign in any way you like: Google, GitHub or email", where="top", fill=0.42,
         to_role="button", to_label="continue with email"),
]


def serve_folder() -> str:
    """This folder over http on a free local port, for the local: steps. Returns the base address."""
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):         # the page's own API calls 404 here; that's expected
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def settle(page: Page) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except PWTimeout:
        pass                                      # some pages never go quiet: what's loaded by now is enough
    time.sleep(1.2)                               # fonts and the page's own entrance animations


def locate(page: Page, role: str, label: str):
    return page.locator(label).first if role == "css" else page.get_by_role(role, name=re.compile(label, re.I)).first


def find(page: Page, step: Step, role: str, label: str) -> List[float]:
    """The element's box in the capture's pixels, or the run stops naming what's missing."""
    loc = locate(page, role, label)
    try:
        loc.wait_for(state="visible", timeout=15000)
    except PWTimeout:
        raise SystemExit(f"{step.name}: couldn't find the {role} '{label}' on {page.url}. "
                         "The page changed: update STEPS") from None
    loc.scroll_into_view_if_needed()
    b = loc.bounding_box()
    if not b or b["width"] < 2 or b["height"] < 2:
        raise SystemExit(f"{step.name}: the {role} '{label}' is on the page but has no size (hidden?)")
    return [b["x"] * SCALE, b["y"] * SCALE, (b["x"] + b["width"]) * SCALE, (b["y"] + b["height"]) * SCALE]


def capture(page: Page, step: Step, local: Optional[str]) -> Tuple[Path, List[float]]:
    url = f"{local}/{step.url[len('local:'):]}" if step.url.startswith("local:") else step.url
    page.goto(url, wait_until="domcontentloaded")
    settle(page)
    if step.url.startswith("local:"):
        page.evaluate(SHOW_SETUP_JS)
        time.sleep(0.5)
    if step.paste:
        locate(page, "css", step.paste).fill(FAKE_KEY)
    box = find(page, step, step.role, step.label)
    if step.to_role:
        end = find(page, step, step.to_role, step.to_label)
        box = [min(box[0], end[0]), min(box[1], end[1]), max(box[2], end[2]), max(box[3], end[3])]
    page.mouse.move(0, 0)                         # no hover effects on the capture
    time.sleep(0.4)
    RAW_DIR.mkdir(exist_ok=True)
    raw = RAW_DIR / f"{step.name}.png"
    page.screenshot(path=str(raw))
    return raw, box


def render(step: Step, raw: Path, box: List[float]) -> dict:
    cmd = [sys.executable, str(STUDIO), "clip", "--image", str(raw), "--box", ",".join(f"{v:.0f}" for v in box),
           "--caption", step.caption, "--out", str(OUT_DIR / f"{step.name}.mp4"),
           "--still", str(OUT_DIR / f"{step.name}.png"), "--width", "1280", "--where", step.where,
           "--fill", str(step.fill)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    events = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.startswith("{")]
    last = events[-1] if events else {"event": "error", "message": proc.stderr.strip()[-300:]}
    if last["event"] != "done":
        raise SystemExit(f"{step.name}: EditStudio couldn't make the clip: {last.get('message')}")
    return last


def main() -> int:
    parser = argparse.ArgumentParser(description="Makes the onboarding's key walkthrough clips.")
    parser.add_argument("--only", help="step names, comma-separated")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for s in STEPS:
            print(f"{s.name:10} {s.caption}")
        return 0
    wanted = set(args.only.split(",")) if args.only else None
    steps = [s for s in STEPS if not wanted or s.name in wanted]
    if wanted and len(steps) != len(wanted):
        raise SystemExit(f"no step named {', '.join(sorted(wanted - {s.name for s in steps}))}; see --list")
    if not STUDIO.exists():
        raise SystemExit(f"EditStudio isn't at {STUDIO.parent} (set EDITSTUDIO_DIR)")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    local = serve_folder() if any(s.url.startswith("local:") for s in steps) else None

    with sync_playwright() as p:
        # A fresh browser with nothing remembered, so every page is what a new person sees. Headed: Google treats
        # headless browsers as bots
        browser = p.chromium.launch(channel="msedge", headless=False)
        page = browser.new_context(viewport=VIEWPORT, device_scale_factor=SCALE).new_page()
        for step in steps:
            made = render(step, *capture(page, step, local))
            print(f"{step.name}: {made['video']} ({made['bytes'] // 1024} KB)")
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
