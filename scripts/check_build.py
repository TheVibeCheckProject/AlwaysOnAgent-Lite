"""Starts the app that was just built, as someone new would have it (no settings, no key), and checks its parts answer.
A library that didn't make it into the build shows up here instead of on someone's computer.

    python scripts/check_build.py [folder of the built app]"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

PORT = 8097


def ask(path: str, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        text = r.read().decode("utf-8")
        return json.loads(text) if "json" in r.headers.get("Content-Type", "") else text


def main() -> int:
    app = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "dist" / "AlwaysOnAgent-Lite")
    wrong = []

    def check(what: str, ok) -> None:
        print(("ok     " if ok else "WRONG  ") + what)
        if not ok:
            wrong.append(what)

    home = Path(tempfile.mkdtemp(prefix="lite-check-"))
    env = {k: v for k, v in os.environ.items() if k not in ("GEMINI_API_KEY", "GROQ_API_KEY")}
    run = subprocess.Popen([str(app / "AlwaysOnAgent-Lite.exe"), "--port", str(PORT), "--tray"], env={**env, "ALWAYSON_HOME": str(home)})
    try:
        status = None
        for _ in range(120):
            time.sleep(0.5)
            try:
                status = ask("/api/status")
                break
            except OSError:
                if run.poll() is not None:
                    break
        check("it starts and answers", status)
        if status:
            check(f"version {status['version']}", re.fullmatch(r"\d+\.\d+\.\d+\S*", status["version"]))
            for _ in range(40):                                   # the on-screen help comes up a little after
                if ask("/api/status").get("plane_keys"):
                    break
                time.sleep(0.5)
            check("the on-screen help is up", ask("/api/status").get("plane_keys"))
            page = ask("/?window=main")
            check("the page is there", "AlwaysOnAgent" in page)
            for part in set(re.findall(r'(?:src|href)="(/static/[^"?]+)', page)):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}{part}", timeout=10).close()
                except OSError:
                    check(f"the page's {part}", False)
            check("a report can be written", "What happened" in ask("/api/report")["text"])
            check("a note can be kept", ask("/api/notes", {"title": "Check", "content": "It works"}))
            check("and read back", "It works" in json.dumps(ask("/api/notes")))
            print("       voices here:", ask("/api/voice")["voices"])
        check("30 lessons came along", len(list((app / "_internal" / "core" / "starters").glob("*.json"))) == 30)
        check("the list of open source parts", (app / "OPEN-SOURCE-PARTS.txt").exists())
        log = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in home.glob("*.log"))
        bad = [x for x in log.splitlines() if re.search(r"ModuleNotFound|ImportError|No module named|Traceback|\[ERROR\]", x)]
        check("nothing is missing in its log" + ("".join("\n         " + x[:200] for x in bad[:8])), not bad)
    finally:
        run.kill()
        run.wait()
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
