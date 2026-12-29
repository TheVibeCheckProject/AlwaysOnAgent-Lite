"""The app's page (static/): its parts fit together, it needs nothing from the internet, and what people read is plain."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from clients import local_client

import server.app as server_app

STATIC = Path(__file__).resolve().parent.parent / "static"
INDEX = (STATIC / "index.html").read_text(encoding="utf-8")
APP_JS = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
APP_CSS = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
STYLE_CSS = (STATIC / "css" / "style.css").read_text(encoding="utf-8")

# Made by app.js itself while it runs
MADE_LATER = {"welcome", "typing-row"}


def test_every_part_the_script_looks_for_is_on_the_page():
    on_page = set(re.findall(r'\bid="([^"$]+)"', INDEX))
    wanted = set(re.findall(r'getElementById\("([^"]+)"\)', APP_JS))
    assert wanted - on_page - MADE_LATER == set()


def test_ids_are_used_once():
    ids = re.findall(r'\bid="([^"]+)"', INDEX)
    assert len(ids) == len(set(ids))


def test_every_icon_is_drawn_somewhere():
    drawn = set(re.findall(r'<symbol id="i-([\w-]+)"', INDEX))
    page = re.sub(r"<!--.*?-->", "", INDEX, flags=re.S)
    used = set(re.findall(r'href="#i-([\w-]+)"', page)) | set(re.findall(r'\bicon\("([\w-]+)"\)', APP_JS))
    used |= set(re.findall(r': "([\w-]+)"', re.search(r"CONNECTION_ICONS = \{(.*?)\}", APP_JS)[1])) | {"link"}
    assert used <= drawn


def test_every_colour_and_size_the_styles_use_is_set():
    for name, css, others in (("app.css", APP_CSS, ""), ("style.css", STYLE_CSS, "")):
        known = set(re.findall(r"(--[\w-]+)\s*:", css + others))
        used = set(re.findall(r"var\((--[\w-]+)\)", css))
        assert used - known == set(), name


def test_every_screen_has_a_menu_button_and_the_other_way_round():
    screens = set(re.findall(r'<section class="tab-content[^"]*" id="([^"]+)"', INDEX))
    assert screens == set(re.findall(r'data-tab="([^"]+)"', INDEX)) and len(screens) == 6


def test_the_page_loads_nothing_from_the_internet():
    loaded = re.findall(r'<(?:link|script|img|source|video)\b[^>]*\b(?:href|src)="(https?:[^"]+)"', INDEX)
    assert loaded == []
    assert not re.search(r"url\([\"']?https?:", APP_CSS + STYLE_CSS)


def test_a_phone_can_zoom_the_page():
    assert "user-scalable=no" not in INDEX and "maximum-scale" not in INDEX


def test_connections_are_in_plain_words_and_use_the_assistants_name(monkeypatch):
    cfg = server_app.load_config()
    monkeypatch.setattr(server_app, "load_config", lambda: {**cfg, "assistant_name": "Pip", "use_semantic_memory": False})
    monkeypatch.setattr(server_app, "is_ollama_running", lambda: True)
    monkeypatch.setattr(server_app, "is_model_available", lambda model: True)
    found = {i["id"]: i for i in local_client().get("/api/integrations").json()["integrations"]}
    assert set(found) == server_app.INTEGRATIONS
    assert all("Pip" in i["description"] and "Nova" not in i["description"] for i in found.values())
    # Ollama being on this computer for something else doesn't make it "On"
    assert found["semantic_memory"]["status"] == "Off"


# ---------------- The script's own text handling, run in Node when it's here ----------------

node = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


def run_js(code: str):
    start, end = APP_JS.index("function escapeHtml("), APP_JS.index("// ---------------- SKYWRITING")
    due = APP_JS[APP_JS.index("function whenDue("):APP_JS.index("const NO_TASKS")]
    done = subprocess.run(["node", "-"], input=f"{APP_JS[start:end]}\n{due}\nconsole.log(JSON.stringify({code}))",
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def markdown(text: str) -> str:
    return run_js(f"parseMarkdown({json.dumps(text)})")


@node
def test_lists_headings_and_tables():
    assert markdown("Two things:\n\n1. **Call** Rosa\n\n2. Milk\n\nOK?") == (
        "<p>Two things:</p><ol><li><strong>Call</strong> Rosa</li><li>Milk</li></ol><p>OK?</p>")
    assert markdown("### Next\n* one\n  * deeper\n* two") == (
        '<h3>Next</h3><ul><li>one</li><li class="deep">deeper</li><li>two</li></ul>')
    assert "<th>Name</th>" in markdown("| Name | Cost |\n|---|---|\n| A | $1 |")
    assert markdown("3. third") == '<ol start="3"><li>third</li></ol>'


@node
def test_code_stays_as_it_was_written():
    assert markdown("Run `a*b*c` now") == "<p>Run <code>a*b*c</code> now</p>"
    assert markdown("```js\n# not a heading\n1. nor a list\n```") == "<pre><code># not a heading\n1. nor a list</code></pre>"


@node
@pytest.mark.parametrize("text", [
    "<img src=x onerror=alert(1)>", "# <script>alert(1)</script>", "- <b onclick=x>hi</b>", "`<script>`",
    "| <script> | b |\n|---|---|\n| <img> | c |", "```\n</code></pre><script>\n```", "\u00000\u0000<svg onload=x>",
])
def test_nothing_written_in_a_message_becomes_html(text):
    assert not re.search(r"<(?:img|script|svg|b)\b", markdown(text))


@node
def test_only_web_links_become_links():
    assert "<a " not in markdown("[press](javascript:alert(1)) [this](data:text/html,x)")
    assert 'href="https://example.com"' in markdown("[here](https://example.com)")
    assert "onmouseover=\"" not in markdown('[x](https://example.com" onmouseover="alert(1))')


@node
def test_to_dos_are_grouped_by_when_they_are_due():
    def group(due, status="pending"):
        return run_js(f"whenDue({json.dumps({'id': 1, 'status': status, 'due_date': due})}, new Date(2026, 11, 29, 23, 30))")

    assert [group(d)["group"] for d in ("2026-12-28", "2026-12-29", "2026-12-30", "2027-01-05", "2027-01-06", "", None)] == [
        "Overdue", "Today", "Tomorrow", "Next 7 days", "Later", "No set day", "No set day"]
    assert group("Friday evening")["label"] == "Friday evening"          # the AI's own words, shown as they are
    assert group("2026-12-28", "completed")["group"] == "Done"
