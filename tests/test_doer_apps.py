"""Opening apps, writing notes, and asking which one when a request could mean more than one thing. The Start menu,
the windows, the bar's chooser, the mouse and keys are all fakes."""
import pytest

from core import apps, doer
from core.apps import App
from core.screen_read import Snapshot
from test_doer import FakeBar, FakeLLM, fakes  # noqa: F401  (fakes is a fixture)

NOTEPAD = App("Notepad", "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App")
STICKY = App("Sticky Notes", "Microsoft.MicrosoftStickyNotes_8wekyb3d8bbwe!App")
CALC = App("Calculator", "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App")
NETFLIX = App("Netflix", "4DF9E0F8.Netflix_mcm4njqhnhss8!Netflix.App")
START_MENU = [NOTEPAD, STICKY, CALC, NETFLIX, App("Word", "Microsoft.Office.WINWORD.EXE.15"),
              App("Paint", "Microsoft.Paint_8wekyb3d8bbwe!App"), App("Paint 3D", "Microsoft.MSPaint_8wekyb3d8bbwe!App"),
              App("Microsoft Teams", "MSTeams_8wekyb3d8bbwe!MSTeams"),
              App("Microsoft Teams (work or school)", "Teams.Work")]


class ChoosingBar(FakeBar):
    """The bar, answering choose() with `pick` and remembering what it was asked."""

    def __init__(self, pick=0):
        super().__init__()
        self.pick, self.asked = pick, []

    def choose(self, question, options, timeout=60):
        self.asked.append((question, list(options)))
        return self.pick


@pytest.fixture
def desktop(monkeypatch):
    """The Start menu, and the window that comes to the front when an app is opened."""
    # Two windows already open (an editor, and one more); a launched app's window is new (handle 500)
    state = {"opened": [], "front": {"hwnd": 1, "pid": 10, "title": "Some app", "process": "someapp.exe",
                                     "rect": None}}
    monkeypatch.setattr(apps, "installed", lambda refresh=False: list(START_MENU))
    monkeypatch.setattr(doer, "_window_handles", lambda: {1, 2})

    def open_app(app):
        state["opened"].append(app.name)
        title = {"Notepad": "Untitled - Notepad", "Sticky Notes": "Sticky Notes"}.get(app.name, app.name)
        proc = {"Notepad": "notepad.exe", "Sticky Notes": "applicationframehost.exe"}.get(app.name, "app.exe")
        state["front"] = {"hwnd": 500, "pid": 50, "title": title, "process": proc, "rect": (100, 100, 900, 700)}
        return True
    monkeypatch.setattr(apps, "open_app", open_app)
    monkeypatch.setattr(doer, "_front_window", lambda: state["front"])
    return state


def _do(action, fakes, bar=None):
    return doer.do(action, Snapshot(), FakeLLM(), fakes["overlay"], bar or fakes["bar"], (0, 0))


# ---------------- understanding it ----------------

@pytest.mark.parametrize("text, action", [
    ("open Notepad", {"kind": "open", "target": "Notepad"}),
    ("launch the calculator", {"kind": "open", "target": "the calculator"}),
    ("start Word", {"kind": "open", "target": "Word"}),
    ("open amazon.com", {"kind": "goto", "target": "amazon.com"}),          # an address is a website
    ("open https://example.com", {"kind": "goto", "target": "https://example.com"}),
    ("go to Notepad", {"kind": "goto", "target": "Notepad"}),               # "go to" means a website
    ("write a note saying call mum at 5", {"kind": "note", "text": "call mum at 5"}),
    ("Write a note sayng balank blank", {"kind": "note", "text": "balank blank"}),     # typed in a hurry
    ("write a note sayin hi", {"kind": "note", "text": "hi"}),
    ("make a note: buy milk", {"kind": "note", "text": "buy milk"}),
    ("jot down the wifi code is 4412", {"kind": "note", "text": "the wifi code is 4412"}),
    ("take a note that says \"pick up Sam\"", {"kind": "note", "text": "pick up Sam"}),
    ("make a note", {"kind": "note", "text": ""}),
    ("write buy milk in Notepad", {"kind": "note", "text": "buy milk", "app": "Notepad"}),
    ("type hello into a sticky note", {"kind": "note", "text": "hello", "app": "Sticky Notes"}),
    ("type hello in the search box", {"kind": "type_in", "text": "hello", "field": "the search box"}),
])
def test_parse(text, action):
    assert doer.parse_action(text) == action


def test_where_is_notepad_is_still_a_find():
    assert doer.parse_action("where is notepad") is None


def test_open_and_type_is_a_chain():
    assert doer.parse_steps("open Notepad and type hello") == [
        {"kind": "open", "target": "Notepad"}, {"kind": "type", "text": "hello"}]


# ---------------- finding the app ----------------

@pytest.mark.parametrize("name, found", [
    ("notepad", ["Notepad"]),
    ("the calculator app", ["Calculator"]),
    ("Paint", ["Paint"]),                                  # exact beats "Paint 3D"
    ("teams", ["Microsoft Teams", "Microsoft Teams (work or school)"]),
    ("spotify", []),
])
def test_find(name, found):
    assert [a.name for a in apps.find(name, START_MENU)] == found


@pytest.mark.parametrize("entry", ["Uninstall Zoom", "Zoom Help", "Readme", "Zoom Website"])
def test_start_menu_entries_that_arent_apps(entry):
    assert apps.NOT_THE_APP.search(entry)


# ---------------- opening it ----------------

def test_open_an_app(fakes, desktop):
    assert _do({"kind": "open", "target": "notepad"}, fakes) == "Opened Notepad"
    assert desktop["opened"] == ["Notepad"]
    assert fakes["overlay"].plays == [((0, 0), [(100, 100, 900, 140)])]       # the plane rings its title bar


def test_open_something_thats_not_an_app_goes_to_the_website(monkeypatch, fakes, desktop):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    opened = []
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: opened.append(url) or True)
    assert _do({"kind": "open", "target": "Amazon"}, fakes) == "Went to Amazon"
    assert opened == ["https://www.amazon.com"] and desktop["opened"] == []


def test_an_app_that_is_also_a_website_asks_which(monkeypatch, fakes, desktop):
    bar = ChoosingBar(pick=0)
    assert _do({"kind": "open", "target": "Netflix"}, fakes, bar) == "Opened Netflix"
    assert bar.asked == [("Open Netflix: the app, or the website?", ["The Netflix app", "Netflix website"])]

    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    opened = []
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: opened.append(url) or True)
    assert _do({"kind": "open", "target": "Netflix"}, fakes, ChoosingBar(pick=1)) == "Went to Netflix"
    assert opened == ["https://www.netflix.com"]


def test_a_name_that_could_be_several_apps_asks_which(fakes, desktop):
    bar = ChoosingBar(pick=1)
    assert _do({"kind": "open", "target": "teams"}, fakes, bar) == "Opened Microsoft Teams (work or school)"
    assert bar.asked[0][1] == ["Microsoft Teams", "Microsoft Teams (work or school)"]


def test_esc_on_the_choice_opens_nothing(fakes, desktop):
    assert _do({"kind": "open", "target": "Netflix"}, fakes, ChoosingBar(pick=None)) == "Okay, I didn't open anything."
    assert desktop["opened"] == []


def test_an_app_that_never_appears_stops_a_chain(monkeypatch, fakes, desktop):
    monkeypatch.setattr(apps, "open_app", lambda app: True)                    # opened, but no window comes
    message, ok = doer.run([{"kind": "open", "target": "Calculator"}, {"kind": "type", "text": "12"}],
                           Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0), read_screen=Snapshot)
    assert not ok and message == "I couldn't see Calculator come up. It may still be opening."
    assert fakes["auto"].keys == []


# ---------------- writing a note ----------------

def test_a_note_asks_where_and_remembers(fakes, desktop):
    bar = ChoosingBar(pick=0)
    assert _do({"kind": "note", "text": "call mum at 5"}, fakes, bar) == "Wrote it in a new Notepad tab"
    assert bar.asked == [("Where should I write it?", ["Notepad", "Sticky Notes", "Lite's notes"])]
    assert fakes["auto"].keys == ["{Ctrl}n", "call mum at 5"]                 # a fresh tab, then the words

    bar = ChoosingBar(pick=0)
    desktop["front"] = {"title": "Some app", "process": "someapp.exe", "rect": None}
    _do({"kind": "note", "text": "x"}, fakes, bar)
    assert bar.asked[0][1][0] == "Notepad"                                      # last time's pick comes first


def test_a_note_in_lites_notes_needs_no_app(fakes, desktop):
    from core.memory import MemoryDB

    bar = ChoosingBar(pick=2)
    assert _do({"kind": "note", "text": "the wifi code is 4412 for the guest network"}, fakes, bar) == \
        "Saved it to Lite's notes"
    note = [n for n in MemoryDB().list_notes() if n["content"] == "the wifi code is 4412 for the guest network"]
    assert note and note[0]["title"] == "the wifi code is 4412 for…"
    assert desktop["opened"] == [] and fakes["auto"].keys == []


def test_saying_the_app_skips_the_question(fakes, desktop):
    bar = ChoosingBar(pick=None)                                                # would cancel if asked
    assert _do(doer.parse_action("write buy milk in a sticky note"), fakes, bar) == "Wrote it in a new sticky note"
    assert bar.asked == [] and desktop["opened"] == ["Sticky Notes"]


def test_an_empty_note_opens_one_for_them_to_type(fakes, desktop):
    assert _do({"kind": "note", "text": "", "app": "Notepad"}, fakes) == "Opened a new Notepad tab for you"
    assert fakes["auto"].keys == ["{Ctrl}n"]


def test_never_types_a_note_into_whatever_else_came_to_the_front(monkeypatch, fakes, desktop):
    real_open = apps.open_app

    def open_then_lose_focus(app):
        real_open(app)
        # Notepad comes up, then Gmail takes the front before the typing (a notification clicked, say)
        fronts = iter([desktop["front"]] + [{"title": "Inbox - Gmail", "process": "chrome.exe", "rect": None}] * 5)
        monkeypatch.setattr(doer, "_front_window", lambda: next(fronts))
        return True
    monkeypatch.setattr(apps, "open_app", open_then_lose_focus)
    message = _do({"kind": "note", "text": "#delete-me", "app": "Notepad"}, fakes)
    assert message == "I opened Notepad, but it isn't in front any more, so I didn't type."
    assert "#delete-me" not in fakes["auto"].keys


# ---------------- typing: command windows and web pages ----------------

@pytest.mark.parametrize("process", ["powershell.exe", "cmd.exe", "windowsterminal.exe"])
def test_never_types_into_a_command_window(monkeypatch, fakes, process):
    monkeypatch.setattr(doer, "_focused", lambda: {"kind": "Edit", "name": "", "value": None, "read_only": False,
                                                   "password": False})
    monkeypatch.setattr(doer, "_front_window", lambda: {"title": "Terminal", "process": process, "rect": None})
    assert _do({"kind": "type", "text": "del *"}, fakes).startswith("That's a command window. I don't type there")
    assert fakes["auto"].keys == []


@pytest.mark.parametrize("process, typed", [("chrome.exe", False), ("notepad.exe", True)])
def test_a_document_that_doesnt_say_is_typed_into_outside_a_browser(monkeypatch, fakes, process, typed):
    monkeypatch.setattr(doer, "_focused", lambda: {"kind": "Document", "name": "", "value": None, "read_only": None,
                                                   "password": False})
    monkeypatch.setattr(doer, "_front_window", lambda: {"title": "x", "process": process, "rect": None})
    _do({"kind": "type", "text": "hello"}, fakes)
    assert (fakes["auto"].keys == ["hello"]) is typed


# ---------------- the bar's chooser ----------------

def test_the_bar_handles_messages_sent_while_its_window_is_being_made(caplog):
    """Windows sends WM_ACTIVATE and friends during CreateWindowExW, before the bar's _reset() has run. Before the
    fix, each one logged "'NeonBar' object has no attribute 'choices'" at startup."""
    from core.neon_bar import WM_ACTIVATE, WM_CHAR, WM_LBUTTONDOWN, NeonBar

    class User32:
        def DefWindowProcW(self, *a):
            return 0

    bar = NeonBar(lambda *a: None, lambda: True, lambda: None)
    bar._u32 = User32()
    for msg in (WM_ACTIVATE, WM_CHAR, WM_LBUTTONDOWN):
        bar._wndproc(1, msg, 0, 0)
    assert "Bar input failed" not in caplog.text


def test_picking_a_chip_answers_the_question():
    import threading

    from core.neon_bar import NeonBar

    bar = NeonBar(lambda *a: None, lambda: True, lambda: None)
    done, box = threading.Event(), {"pick": None}
    bar.choices = {"question": "Where?", "options": ["Notepad", "Lite's notes"], "done": done, "box": box}
    bar._pick(1)
    assert done.is_set() and box["pick"] == 1 and bar.choices is None


def test_the_window_that_was_already_behind_the_bar_isnt_the_new_app(monkeypatch, fakes, desktop):
    """2026-11-16: "open notepad" ringed Antigravity's title bar. The bar hiding hands the front back to the editor
    behind it, and that counted as "a different window came up". Only the app's own window counts."""
    editor = {"hwnd": 2, "pid": 20, "title": "core/doer.py - Antigravity", "process": "antigravity.exe",
              "rect": (0, 0, 1900, 1000)}
    notepad = {"hwnd": 500, "pid": 50, "title": "Untitled - Notepad", "process": "notepad.exe",
               "rect": (100, 100, 900, 700)}
    import os
    the_bar = {"hwnd": 900, "pid": os.getpid(), "title": "Where is", "process": "python.exe", "rect": None}
    fronts = iter([the_bar, editor, editor, notepad])    # the bar, then it hides, then Notepad comes up
    monkeypatch.setattr(doer, "_front_window", lambda: next(fronts))
    assert _do({"kind": "open", "target": "notepad"}, fakes) == "Opened Notepad"
    assert fakes["overlay"].plays == [((0, 0), [(100, 100, 900, 140)])]       # Notepad's title bar, not the editor's


def test_lites_own_windows_never_count_as_the_app(monkeypatch, fakes, desktop):
    import os
    bar = {"hwnd": 900, "pid": os.getpid(), "title": "Where is", "process": "python.exe", "rect": (0, 0, 10, 10)}
    monkeypatch.setattr(doer, "_front_window", lambda: bar)
    monkeypatch.setattr(apps, "open_app", lambda app: True)
    assert _do({"kind": "open", "target": "calculator"}, fakes).startswith("I couldn't see Calculator come up")
    assert fakes["overlay"].plays == []


# ---------------- live-run fixes (2026-11-16, the owner's first try) ----------------

class LaunchingBar(ChoosingBar):
    """Records the order of questions and the lift-off."""

    def __init__(self, pick=0):
        super().__init__(pick)
        self.events = []

    def choose(self, question, options, timeout=60):
        self.events.append("ask")
        return super().choose(question, options, timeout)

    def launch(self):
        self.events.append("lift off")


def test_the_question_comes_before_the_bar_lifts_off(fakes, desktop):
    """The lift-off hides the bar: started first, it hid the note question ("Okay, I didn't write it anywhere"), and
    a question re-shown after it wouldn't have the keyboard (a "2" would be typed into their app)."""
    bar = LaunchingBar(pick=2)
    message, ok = doer.run([{"kind": "note", "text": "call mom at 5"}], Snapshot(), FakeLLM(), fakes["overlay"],
                           bar, (0, 0))
    assert ok and bar.events == ["ask", "lift off"]


def test_typing_waits_for_the_keyboard_to_come_back_from_the_bar(monkeypatch, fakes):
    """Enter is pressed in the bar, so for a moment Lite's own bar has the focus: "type hello" checked the bar, and
    refused, every time (in Notepad)."""
    import os
    fronts = iter([{"hwnd": 9, "pid": os.getpid(), "title": "Where is", "process": "python.exe", "rect": None}] * 3
                  + [{"hwnd": 5, "pid": 77, "title": "Untitled - Notepad", "process": "notepad.exe", "rect": None}] * 9)
    current = {"front": None}

    def front():
        current["front"] = next(fronts)
        return current["front"]
    monkeypatch.setattr(doer, "_front_window", front)
    monkeypatch.setattr(doer, "_focused", lambda: {          # the bar is a window, Notepad's page is a document
        "kind": "Pane" if current["front"]["pid"] == os.getpid() else "Document", "name": "", "value": None,
        "read_only": None, "password": False})
    bar = LaunchingBar()
    message, ok = doer.run([{"kind": "type", "text": "hello"}], Snapshot(), FakeLLM(), fakes["overlay"], bar, (0, 0))
    assert ok and message == "Typed it" and fakes["auto"].keys == ["hello"]
    assert bar.events == ["lift off"]


def test_the_bar_keeps_a_question_up_through_the_lift_off():
    import threading
    from core.neon_bar import NeonBar

    class User32:
        def ShowWindow(self, *a):
            return 1

        def SetForegroundWindow(self, *a):
            return 1

    bar = NeonBar(lambda *a: None, lambda: True, lambda: None)
    bar._u32, bar._hwnd, bar.visible = User32(), 1, True
    bar.launch_at = 123.0                                  # Enter started the lift-off
    first, second = threading.Event(), threading.Event()
    bar._cmds.put(("choose", "Where?", ["Notepad", "Lite's notes"], first, {"pick": None}))
    bar._commands()
    assert bar.launch_at is None and bar.choices is not None   # it stays up for the answer
    bar._cmds.put(("choose", "Which?", ["A", "B"], second, {"pick": None}))
    bar._commands()
    assert first.is_set() and not second.is_set()          # a newer question answers the older one "none"
    bar._cmds.put(("unchoose", first))                     # the older one's timeout...
    bar._commands()
    assert bar.choices is not None and not second.is_set()  # ...doesn't cancel the newer one
    bar._pick(1)
    assert second.is_set() and bar.launch_at is not None    # picked: now the plane lifts off


# ---------------- typing speed and the read-back (measured live, 2026-11-16) ----------------

def test_typing_goes_at_a_speed_notepad_keeps_up_with(monkeypatch, fakes):
    speeds = []
    monkeypatch.setattr(fakes["auto"], "SendKeys", lambda text, interval=0.01, **kw: speeds.append(interval))
    doer._type_literally("hello")
    assert speeds == [doer.TYPE_INTERVAL_S] and doer.TYPE_INTERVAL_S >= 0.03     # 0.01 garbled Notepad


def _notepad_reads(monkeypatch, *texts):
    """What Notepad's page reads back after each typing: a document with no Value, only Text."""
    def shown():                                           # the next text once the note was cleared and typed again
        return texts[doer.auto.keys.count("{Ctrl}a{Delete}")]
    monkeypatch.setattr(doer, "_focused", lambda: {"kind": "Document", "name": "Text editor", "value": None,
                                                   "text": shown(), "read_only": None, "password": False})


def test_a_garbled_note_is_typed_again_slower(monkeypatch, fakes, desktop):
    _notepad_reads(monkeypatch, "call um at 5", "call mum at 5")
    assert _do({"kind": "note", "text": "call mum at 5", "app": "Notepad"}, fakes) == "Wrote it in a new Notepad tab"
    assert fakes["auto"].keys == ["{Ctrl}n", "call mum at 5", "{Ctrl}a{Delete}", "call mum at 5"]


def test_a_note_still_wrong_after_the_second_try_says_so(monkeypatch, fakes, desktop):
    _notepad_reads(monkeypatch, "call um at 5", "call 55555555")
    assert _do({"kind": "note", "text": "call mum at 5", "app": "Notepad"}, fakes) == \
        "I typed it, but it doesn't show right in the Notepad note. Have a look before going on."


def test_typing_into_someone_elses_document_is_checked_but_never_retyped(monkeypatch, fakes):
    """Outside a note Lite made itself, a wrong read-back stops: clearing would wipe the person's own text."""
    monkeypatch.setattr(doer, "_focused", lambda: {"kind": "Document", "name": "Text editor", "value": None,
                                                   "text": "Dear Sam, thanks for hte", "read_only": None,
                                                   "password": False})
    assert _do({"kind": "type", "text": "thanks for the"}, fakes).startswith("I typed it, but it doesn't show right")
    assert "{Ctrl}a{Delete}" not in fakes["auto"].keys


def test_a_long_question_stays_inside_the_bar():
    """2026-12-29: past about 60 letters the words ran under the plane and out of the bar."""
    import time

    from core import neon_bar
    bar = neon_bar.NeonBar(lambda *a: None, lambda: True, lambda: None)
    bar.scale, bar.opened_at, bar.launch_at, bar.busy = 1.0, time.perf_counter() - 1.4, None, False
    bar.msg = bar.msg_kind = bar.given = ""
    bar.opens, bar.offers = 0, []
    bar.font, bar.small = neon_bar.ImageFont.truetype(str(neon_bar.FONT), 29), neon_bar.ImageFont.truetype(str(neon_bar.FONT), 19)
    bar.sprite, bar.width = neon_bar.Image.new("RGBA", (4, 4)), float(neon_bar.MAX_W)
    w, h = neon_bar.MAX_W + 2 * neon_bar.GLOW, neon_bar.PILL_H + neon_bar.BELOW + 2 * neon_bar.GLOW

    def words(text):
        bar.text = text
        im = bar._render(w, h, bar.opened_at + 1.4, text).convert("RGB")
        row = im.crop((0, neon_bar.GLOW + 8, w, neon_bar.GLOW + neon_bar.PILL_H - 20))
        px = row.load()
        return [x for x in range(row.width) if any(min(px[x, y]) > 200 for y in range(row.height))]     # white ink
    short, long = words("where's the Wi-Fi?"), words("write a short thank-you note to my neighbor for feeding my cat all week")
    plane = bar._plane_x() - neon_bar.PLANE_W / 2
    assert max(short) < plane and max(long) < plane
    assert max(long) > plane - 60                       # the end of it, where they're typing, is what shows
