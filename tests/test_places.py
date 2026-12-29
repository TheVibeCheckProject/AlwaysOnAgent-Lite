"""Telling the bar to show a place ("show me the desktop") goes there; asking how ("how do I see my desktop?") teaches
it; asking where circles it. Windows' shell, the Start menu, the windows, mouse and keys are all fakes."""
import json

import pytest

from core import doer, places, semantic, windows
from core.screen_read import Item, Snapshot
from core.teach import lesson_goal
from test_doer import FakeLLM, fakes  # noqa: F401  (fakes is a fixture)
from test_doer_apps import ChoosingBar, desktop  # noqa: F401  (desktop is a fixture)


def never_asked(part):
    raise AssertionError(f"the AI was asked about {part!r}")


@pytest.fixture
def went(monkeypatch):
    """Where Windows was sent."""
    out = []
    monkeypatch.setattr(places, "go", lambda place: out.append(place.key) or place.said)
    return out


def _steps(text):
    return doer.parse_steps(places.tidy(text), resolve_part=never_asked)


@pytest.mark.parametrize("text, place", [
    ("show me the desktop", "desktop"),
    ("Show me my desktop.....", "desktop"),
    ("go to my desktop", "desktop"),                       # 2026-12-29: searched the web for "my desktop"
    ("take me to the desktop please", "desktop"),
    ("can you show me my desktop", "desktop"),
    ("i want to see my desktop", "desktop"),
    ("let me see what's on my desktop", "desktop"),
    ("desktop", "desktop"),
    ("shwo me teh dekstop", "desktop"),                    # typed in a hurry
    ("minimize everything", "desktop"),
    ("get all these windows out of the way", "desktop"),
    ("bring my windows back", "windows back"),
    ("show me my windows again", "windows back"),
    ("open my downloads", "downloads"),
    ("show me the downloads folder", "downloads"),
    ("show me my photos", "pictures"),
    ("open pictures", "pictures"),
    ("show me the recycle bin", "recycle bin"),
    ("show me everything i have open", "open windows"),
    ("open settings", "settings"),
    ("show me the wi-fi settings", "wifi"),
    ("open the date and time settings", "time"),           # one place, not two steps at the "and"
    ("take me to the printers & scanners settings", "printers"),
])
def test_telling_it_goes_there(text, place):
    assert lesson_goal(places.tidy(text)) is None
    assert _steps(text) == [{"kind": "place", "place": place}]


@pytest.mark.parametrize("text, goal", [
    ("how do i see my desktop.....", "see my desktop"),
    ("How do I get to the desktop?", "get to the desktop"),
    ("hwo do ii see my desktop", "see my desktop"),
    ("show me how to see my desktop", "see my desktop"),
    ("can you show me how to open my downloads", "open my downloads"),
])
def test_asking_how_is_a_lesson(text, goal):
    assert lesson_goal(places.tidy(text)) == goal


@pytest.mark.parametrize("text", [
    "where is my desktop", "find my downloads", "show me where the desktop is", "show me the pictures", "show me the picture",
    "show me the wifi", "show me the bin", "show me the desktop version", "show me the settings icon", "show me the print button",
])
def test_what_could_be_on_the_screen_is_still_circled(text):
    assert _steps(text) is None


@pytest.mark.parametrize("text", ["close everything", "close all windows", "delete my downloads", "empty the recycle bin",
                                  "turn off the wifi", "search for desktop backgrounds", "type desktop", "go to Amazon",
                                  "go to Target", "open docker desktop", "open Remote Desktop Connection", "click desktop"])
def test_never_mistaken_for_a_place(text):
    assert places.parse(text) is None


def test_in_a_chain():
    assert _steps("show me the desktop and open Paint") == [
        {"kind": "place", "place": "desktop"}, {"kind": "open", "target": "Paint"}]
    assert _steps("show me the cart and click checkout") is None
    # Just a place's name isn't a step of its own there: this is one search
    assert _steps("search for cats and downloads") == [{"kind": "search", "text": "cats and downloads"}]


def test_only_the_first_words_are_put_right():
    assert places.tidy("type teh ii hwo") == "type teh ii hwo"
    assert places.tidy("go to my page and please type teh ii") == "go to my page and please type teh ii"
    assert places.tidy("shwo me teh desktop") == "show me the desktop"


def _screen(*names):
    return Snapshot(items=[Item(n=n, name=name, kind="Button", rect=(100, 100 * n, 200, 100 * n + 40), source="uia")
                           for n, name in enumerate(names, 1)], window_rect=(0, 0, 1000, 1000))


def _run(text, fakes, bar, snap=None):
    return doer.run(_steps(text), snap or Snapshot(), FakeLLM(), fakes["overlay"], bar, (0, 0))


def test_settings_asks_only_when_the_screen_has_some_too(fakes, desktop, went):
    bar = ChoosingBar(0)
    assert _run("show me the settings", fakes, bar, _screen("Home")) == ("Here are the settings", True)
    assert bar.asked == [] and went == ["settings"]
    assert _run("show me the settings", fakes, ChoosingBar(1), _screen("Home", "Settings"))[1]
    assert went == ["settings"] and fakes["overlay"].plays[-1][1] == [(100, 200, 200, 240)]
    assert _run("show me the settings", fakes, ChoosingBar(None), _screen("Settings")) == ("Okay, I left it.", False)


def test_it_says_so_when_windows_wont(fakes, desktop, monkeypatch):
    monkeypatch.setattr(places, "go", lambda place: None)
    message, ok = _run("open my downloads", fakes, ChoosingBar())
    assert not ok and "how do I open downloads?" in message


class Shell:
    def __init__(self):
        self.did = []

    def ToggleDesktop(self):
        self.did.append("toggle")

    def UndoMinimizeALL(self):
        self.did.append("undo")


@pytest.mark.parametrize("already, place, did", [
    (False, "desktop", ["toggle"]), (True, "desktop", []),         # asked twice: it doesn't bring the windows back
    (True, "windows back", ["toggle"]), (False, "windows back", ["undo"]),
])
def test_the_desktop_and_back(monkeypatch, already, place, did):
    shell = Shell()
    monkeypatch.setattr(places, "_shell", lambda: shell)
    monkeypatch.setattr(places, "on_desktop", lambda: already)
    assert places.go(places.BY_KEY[place]) and shell.did == did


def test_an_app_thats_open_comes_to_the_front(fakes, desktop, monkeypatch):
    front = []
    monkeypatch.setattr(doer, "_window_of", lambda name: 7 if name == "Word" else 0)
    monkeypatch.setattr(doer, "_bring_to_front", lambda hwnd: front.append(hwnd) or True)
    assert _run("switch to word", fakes, ChoosingBar()) == ("Here's Word", True)
    assert front == [7] and desktop["opened"] == []
    assert _run("show me Notepad", fakes, ChoosingBar()) == ("Opened Notepad", True)        # not open yet
    assert desktop["opened"] == ["Notepad"]


def test_the_calculator_or_one_on_the_screen(fakes, desktop, monkeypatch):
    monkeypatch.setattr(doer, "_window_of", lambda name: 0)
    bar = ChoosingBar(0)
    assert _run("show me the calculator", fakes, bar) == ("Opened Calculator", True)
    assert bar.asked[0][1] == ["Open Calculator", "Point to it"]
    asked = []
    monkeypatch.setattr(doer.point_me, "find", lambda what, *a, **k: asked.append(what) or {
        "found": True, "rects": [(1, 2, 3, 4)], "label": "Calculator"})
    assert _run("show me the calculator", fakes, ChoosingBar(1)) == ("There's Calculator", True)
    assert asked == ["calculator"] and desktop["opened"] == ["Calculator"]


def test_the_ai_can_only_name_a_real_place():
    def says(**action):
        llm = FakeLLM(json.dumps(action))
        return semantic.parse_action("all this clutter is annoying me", llm, embed_fn=lambda t: None)
    assert says(kind="place", place="desktop") == {"kind": "place", "place": "desktop"}
    assert says(kind="place", place="shutdown") is None
    assert says(kind="place", place=None) is None


def test_every_name_leads_somewhere_and_no_app_is_hidden_by_one():
    assert all(p.how for p in places.PLACES)
    for app in ("Notepad", "Clock", "Photos", "Calendar", "Mail", "Sound Recorder", "Terminal", "Outlook", "Paint",
                "Microsoft Store", "Camera", "Phone Link", "Weather", "Maps", "Excel", "Notion", "Themes Studio"):
        assert places.parse(f"open {app}") is None, app


@pytest.mark.parametrize("title,yes", [
    ("new tab - personal - microsoft edge", True), ("new tab - personal - microsoft edge beta", True),
    ("microsoft edge", True), ("how to use microsoft edge - google chrome", False), ("microsoft edge tips", False),
])
def test_a_window_is_known_by_its_title(title, yes):
    assert bool(windows.title_of("Microsoft Edge").search(title)) is yes
