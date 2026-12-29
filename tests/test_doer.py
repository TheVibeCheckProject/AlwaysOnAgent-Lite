"""The bar's do mode: go to / click / type / press, and resolving a site name to a URL.

Nothing here touches the real screen, mouse, keyboard, or browser: the mouse/keys,
the browser window, webbrowser.open, point_me.find and the LLM are all fakes.
"""
import pytest

from core import doer
from core import profile_questions
from core.screen_read import Item, Snapshot


class FakeAuto:
    """Records what the real mouse and keyboard would have done."""

    def __init__(self):
        self.clicks = []
        self.moves = []
        self.keys = []
        self.events = []  # every action in order, for asserting the sequence
        self.wheels = []

    def Click(self, x, y, waitTime=0.5):
        self.clicks.append((x, y))
        self.events.append(("click", (x, y)))

    def MoveTo(self, x, y, moveSpeed=1, waitTime=0.5):
        self.moves.append((x, y))
        self.events.append(("move", (x, y)))

    def SendKeys(self, text, interval=0.01, waitTime=0.5, charMode=True, debug=False):
        self.keys.append(text)
        self.events.append(("keys", text))

    def WheelDown(self, wheelTimes=1, interval=0.05, waitTime=0.5):
        self.wheels.append(("down", wheelTimes))
        self.events.append(("wheel", ("down", wheelTimes)))

    def WheelUp(self, wheelTimes=1, interval=0.05, waitTime=0.5):
        self.wheels.append(("up", wheelTimes))
        self.events.append(("wheel", ("up", wheelTimes)))


class FakeOverlay:
    def __init__(self):
        self.plays = []
        self.moves = []

    def play(self, origin, target):
        self.plays.append((origin, target))

    def move_to(self, origin, point):
        self.moves.append((origin, point))


class FakeBar:
    def __init__(self):
        self.lines = []

    def status(self, text, kind=""):
        self.lines.append((text, kind))


class FakeLLM:
    def __init__(self, reply="https://www.example.com", fail=False):
        self.reply, self.fail = reply, fail
        self.asked = []

    def complete(self, messages, max_tokens=0, temperature=0, **kw):
        self.asked.append(messages[-1]["content"])
        if self.fail:
            raise RuntimeError("no network")
        return {"content": self.reply}, "fake"


class FakeBrowser:
    def __init__(self):
        self.focused = 0
        self.edits = {}  # label -> FakeCtrl, for the targeted element search

    def SetFocus(self):
        self.focused += 1

    def EditControl(self, Name=None, **kw):
        return self.edits.get(Name)


class _FakeRect:
    """A BoundingRectangle: left/top/right/bottom attributes."""

    def __init__(self, left, top, right, bottom):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class FakeScrollItemPattern:
    """A ScrollItemPattern: ScrollIntoView moves its element to its visible rect."""

    def __init__(self, ctrl):
        self.ctrl = ctrl
        self.calls = 0

    def ScrollIntoView(self, waitTime=0.1):
        self.calls += 1
        if self.ctrl.visible_rect is not None:
            self.ctrl.rect = self.ctrl.visible_rect
        return True


class FakeValuePattern:
    """A Value pattern: .Value is the text currently in the box."""

    def __init__(self, value):
        self.Value = value


class FakeCtrl:
    """A UIA element: a live BoundingRectangle and an optional ScrollItem pattern."""

    def __init__(self, rect, visible_rect=None, pattern=True, value=None):
        self.rect = rect                  # current rect (tuple)
        self.visible_rect = visible_rect  # where ScrollIntoView leaves it (None: never moves)
        self._has_pattern = pattern
        self.pattern = FakeScrollItemPattern(self) if pattern else None
        self.value = value  # what the Value pattern reports (None: no Value pattern)

    @property
    def BoundingRectangle(self):
        left, top, right, bottom = self.rect
        return _FakeRect(left, top, right, bottom)

    def Exists(self, maxSearchSeconds=10.0, searchIntervalSeconds=0.5, raiseException=True):
        return True  # the targeted search finds it at once

    def GetPattern(self, pattern_id):
        if pattern_id == 10017 and self._has_pattern:
            return self.pattern
        if pattern_id == 10002 and self.value is not None:
            return FakeValuePattern(self.value)
        return None


@pytest.fixture
def fakes(monkeypatch):
    """The mouse/keys and the plane waits, faked for every test."""
    auto = FakeAuto()
    monkeypatch.setattr(doer, "auto", auto)
    monkeypatch.setattr(doer, "_sleep", lambda s: None)
    # The mouse stays where Lite put it (nobody takes over), unless a test moves it
    monkeypatch.setattr(doer, "_mouse_at", None)
    monkeypatch.setattr(doer, "_cursor", lambda: doer._mouse_at)
    # An ordinary app in front (not a browser, not a command window), whatever is on the real screen
    monkeypatch.setattr(doer, "_front_window", lambda: {"title": "Some app", "process": "someapp.exe", "rect": None})
    # An ordinary screen, whatever the real one is: clicks are kept on it (GitHub's test computer has a small one)
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 1919, 1079))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 1919, 1031))
    return {"auto": auto, "overlay": FakeOverlay(), "bar": FakeBar()}


def test_parse_goto():
    assert doer.parse_action("go to Amazon") == {"kind": "goto", "target": "Amazon"}
    assert doer.parse_action("Go To YouTube!") == {"kind": "goto", "target": "YouTube"}
    assert doer.parse_action("go to amazon.com") == {"kind": "goto", "target": "amazon.com"}
    assert doer.parse_action("go amazon.com.") == {"kind": "goto", "target": "amazon.com"}
    assert doer.parse_action("open https://example.com") == {"kind": "goto", "target": "https://example.com"}
    assert doer.parse_action("go to amazon.com and fill out the form") == {"kind": "goto", "target": "amazon.com"}
    assert doer.parse_action("go to Profile-Test-Form.html and fill out the form") == {"kind": "goto", "target": "Profile-Test-Form.html"}


def test_parse_click_type_press():
    assert doer.parse_action("click the print button") == {"kind": "click", "what": "the print button"}
    assert doer.parse_action("click on Print") == {"kind": "click", "what": "Print"}
    assert doer.parse_action("type hello world") == {"kind": "type", "text": "hello world"}
    assert doer.parse_action("type hello in the search box") == {"kind": "type_in", "text": "hello", "field": "the search box"}
    assert doer.parse_action("type hello into the search box") == {"kind": "type_in", "text": "hello", "field": "the search box"}
    assert doer.parse_action("press enter") == {"kind": "press", "key": "enter"}
    assert doer.parse_action("press page up") == {"kind": "press", "key": "page up"}
    assert doer.parse_action("press esc") == {"kind": "press", "key": "esc"}


def test_parse_not_a_do():
    assert doer.parse_action("where is the clock") is None
    assert doer.parse_action("") is None
    assert doer.parse_action("   ") is None
    assert doer.parse_action("go to") is None
    assert doer.parse_action("click") is None
    assert doer.parse_action("type") is None
    assert doer.parse_action("press f5") is None  # not a key it knows


def test_resolve_map_and_dot_rule():
    assert doer._resolve_url("Amazon") == ("https://www.amazon.com", "Amazon")
    assert doer._resolve_url("the Amazon website") == ("https://www.amazon.com", "the Amazon website")
    assert doer._resolve_url("Wells Fargo") == ("https://www.wellsfargo.com", "Wells Fargo")
    assert doer._resolve_url("amazon.com") == ("https://amazon.com", "amazon.com")
    assert doer._resolve_url("https://example.com") == ("https://example.com", "https://example.com")
    assert doer._resolve_url("x") == ("https://x.com", "x")
    assert doer._resolve_url("my bank") == (None, "my bank")               # never an address the AI guessed
    assert all(u.startswith("https://") for u in (*doer.SITES.values(), *doer.MORE_SITES.values()))


@pytest.mark.parametrize("browser_open", [True, False])
def test_an_unknown_site_is_looked_up_and_they_pick(monkeypatch, fakes, browser_open):
    opened, llm = [], FakeLLM(reply="https://my-bank.scam.example")
    monkeypatch.setattr(doer, "_find_browser", lambda: FakeBrowser() if browser_open else None)
    monkeypatch.setattr(doer, "_address_bar", lambda b: (100, 10, 900, 40))
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: opened.append(url) or True)
    steps = [{"kind": "goto", "target": "my bank"}, {"kind": "click", "what": "Sign in"}]
    message, ok = doer.run(steps, Snapshot(), llm, fakes["overlay"], fakes["bar"], (0, 0), read_screen=Snapshot)
    assert message == "Looked up my bank. Pick the right one from the list, then ask me for the rest." and not ok
    assert llm.asked == [] and fakes["auto"].clicks == []                  # nothing clicked among the results
    if browser_open:
        assert fakes["auto"].keys == ["{Ctrl}t", "{Ctrl}l", "? my bank", "{Enter}"]
    else:
        assert opened == ["https://www.google.com/search?q=my+bank"]


def test_goto_browser_open_new_tab(monkeypatch, fakes):
    browser = FakeBrowser()
    monkeypatch.setattr(doer, "_find_browser", lambda: browser)
    monkeypatch.setattr(doer, "_address_bar", lambda b: (100, 10, 900, 40))
    msg = doer.do({"kind": "goto", "target": "Amazon"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Went to Amazon"
    assert browser.focused == 1  # brought to the front
    assert fakes["auto"].keys == ["{Ctrl}t", "{Ctrl}l", "https://www.amazon.com", "{Enter}"]
    assert fakes["overlay"].plays == [((0, 0), [(100, 10, 900, 40)])]  # plane to the address bar
    assert fakes["auto"].moves == [(500, 25)]  # real mouse to its centre


def test_goto_no_browser_opens_it(monkeypatch, fakes):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    opened = []
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: opened.append(url) or True)
    msg = doer.do({"kind": "goto", "target": "Amazon"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Went to Amazon"
    assert opened == ["https://www.amazon.com"]
    assert "{Ctrl}t" not in fakes["auto"].keys  # no tab: the browser wasn't open
    assert "{Enter}" not in fakes["auto"].keys  # the URL went straight to the browser
    assert fakes["overlay"].plays == []  # no window to fly to yet


def test_goto_no_browser_installed(monkeypatch, fakes):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: False)
    msg = doer.do({"kind": "goto", "target": "Amazon"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg.startswith("I couldn't")


def _fake_find(rect, label, found=True, message=""):
    def _find(ask, snap, llm, **kw):
        return {"found": found, "rects": [rect] if found else [], "rect": rect if found else None,
                "labels": [label] if found else [], "label": label if found else "",
                "how": "text" if found else "", "message": message}
    return _find


def test_click(monkeypatch, fakes):
    monkeypatch.setattr(doer.point_me, "find", _fake_find((100, 100, 200, 140), "Print"))
    msg = doer.do({"kind": "click", "what": "Print"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Clicked Print"
    assert fakes["auto"].moves == [(150, 120)]
    assert fakes["auto"].clicks == [(150, 120)]
    assert fakes["overlay"].plays == [((0, 0), [(100, 100, 200, 140)])]


def test_click_not_found_does_not_click(monkeypatch, fakes):
    monkeypatch.setattr(doer.point_me, "find",
                        _fake_find(None, "", found=False, message="I couldn't find Print on your screen. Try other words."))
    msg = doer.do({"kind": "click", "what": "Print"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "couldn't find" in msg
    assert fakes["auto"].clicks == [] and fakes["auto"].moves == [] and fakes["overlay"].plays == []


def test_type_and_press(fakes):
    msg = doer.do({"kind": "type", "text": "hello world"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Typed it"
    assert fakes["auto"].keys == ["hello world"]
    msg = doer.do({"kind": "press", "key": "enter"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Pressed enter"
    assert fakes["auto"].keys[-1] == "{Enter}"
    assert fakes["auto"].clicks == []  # typing and pressing never click


def test_type_in_clicks_the_field_first(monkeypatch, fakes):
    monkeypatch.setattr(doer.point_me, "find", _fake_find((50, 50, 300, 80), "Search"))
    msg = doer.do({"kind": "type_in", "text": "hello", "field": "the search box"},
                  Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Typed it into the search box"
    assert fakes["auto"].clicks == [(175, 65)]
    assert fakes["auto"].keys == ["hello"]


def test_do_never_raises(fakes):
    assert doer.do({"kind": "bogus"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0)).startswith("I couldn't")
    assert doer.do({"kind": "press", "key": "f5"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0)).startswith("I couldn't")


def _form_snapshot():
    return Snapshot(items=[
        Item("Edit", "Email address", (100, 100, 400, 130)),
        Item("Edit", "Password", (100, 150, 400, 180)),
        Item("Edit", "Favourite colour", (100, 200, 400, 230)),
    ])


@pytest.fixture
def clear_pending():
    """The pending-questions file, empty before and after (it lives in the test settings dir)."""
    profile_questions.save([])
    yield
    profile_questions.save([])


def test_parse_fill_form():
    assert doer.parse_action("fill in the form") == {"kind": "fill_form"}
    assert doer.parse_action("fill out this form") == {"kind": "fill_form"}
    assert doer.parse_action("fill this form") == {"kind": "fill_form"}
    assert doer.parse_action("Fill In This Form.") == {"kind": "fill_form"}
    assert doer.parse_action("fill in the form and submit it") is None  # no submit, ever
    # trailing filler words are fine
    assert doer.parse_action("fill in the form on my screen") == {"kind": "fill_form"}
    assert doer.parse_action("fill in the form on the screen") == {"kind": "fill_form"}
    assert doer.parse_action("fill out the form here") == {"kind": "fill_form"}
    assert doer.parse_action("fill in the form please") == {"kind": "fill_form"}


def test_fill_form(monkeypatch, fakes, clear_pending):
    monkeypatch.setattr(doer.screen_read, "snapshot", lambda: Snapshot(items=[]))
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "full_name": "Test Person"})
    msg = doer.do({"kind": "fill_form"}, _form_snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 1 field: email" in msg
    assert "Skipped 1 password field" in msg
    assert "didn't submit" in msg.lower()
    assert fakes["auto"].clicks == [(250, 115)]  # only the email box
    assert fakes["auto"].moves == [(250, 115)]
    assert fakes["auto"].keys == ["{Ctrl}a", "test@example.com", "{Esc}"]  # select all, type, dismiss the dropdown
    assert fakes["overlay"].plays == []  # a fill never draws the ring
    assert fakes["overlay"].moves == [((0, 0), (250, 115))]  # the plane just moves to the box
    assert (250, 165) not in fakes["auto"].clicks  # the password box
    assert (250, 215) not in fakes["auto"].clicks  # the box it doesn't know
    pending = profile_questions.load()
    assert len(pending) == 1 and pending[0]["label"] == "Favourite colour"
    assert "password" not in [p["label"].lower() for p in pending]


def test_fill_form_empty_profile_skips(monkeypatch, fakes, clear_pending):
    monkeypatch.setattr(doer, "_profile", lambda: {})
    msg = doer.do({"kind": "fill_form"}, _form_snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert fakes["auto"].clicks == [] and fakes["auto"].keys == []
    assert "Filled in" not in msg
    labels = [p["label"] for p in profile_questions.load()]
    assert "Email address" in labels  # known field, no value yet: still a question
    assert "Favourite colour" in labels
    assert "Password" not in labels


def test_pending_questions_dedup_and_no_password(tmp_path, monkeypatch):
    monkeypatch.setattr(profile_questions, "get_data_dir", lambda: tmp_path)
    assert profile_questions.add("Favourite colour", "What should I put in the 'Favourite colour' box?", "favourite_colour") is True
    assert profile_questions.add("Favourite colour", "What should I put in the 'Favourite colour' box?", "favourite_colour") is False
    assert profile_questions.add("Password", "What is your password?", "password") is False
    assert profile_questions.add("PIN", "What is your PIN?", "pin") is False
    assert len(profile_questions.load()) == 1


def test_looks_like_answer_and_extract():
    assert profile_questions.looks_like_answer("James") is True
    assert profile_questions.looks_like_answer("my middle name is James") is True
    assert profile_questions.looks_like_answer("where is the clock") is False
    assert profile_questions.looks_like_answer("go to Amazon") is False
    assert profile_questions.looks_like_answer("what is my middle name?") is False
    assert profile_questions.looks_like_answer("hi") is False
    assert profile_questions.extract_answer("my middle name is James", "Middle name", "middle_name") == "James"
    assert profile_questions.extract_answer("it's James", "Middle name", "middle_name") == "James"
    assert profile_questions.extract_answer("James", "Middle name", "middle_name") == "James"




class FakeWindow:
    """A top-level window, for the browser check: class + process id."""

    def __init__(self, cls="", pid=None):
        self.ClassName = cls
        self.ProcessId = pid
        self.focused = 0

    def GetTopLevelControl(self):
        return self

    def SetFocus(self):
        self.focused += 1


def _fake_psutil(monkeypatch, names):
    """Fake psutil: Process(pid).name() returns names[pid] ('' when unknown)."""
    class _Proc:
        def __init__(self, pid):
            self._name = names.get(pid, "")
        def name(self):
            return self._name
    monkeypatch.setattr(doer.psutil, "Process", _Proc)


def test_is_browser_only_by_process(monkeypatch):
    # A browser is its process, NOT its window class: every Electron app
    # (Antigravity, VS Code, Discord, Slack) shares the Chrome_WidgetWin_1
    # class, so the class alone would call an Electron app a browser and
    # circle its title bar. The real check reads the process name from the
    # window's ProcessId (psutil); the test fakes that lookup.
    _fake_psutil(monkeypatch, {
        1: "Antigravity.exe", 2: "Code.exe", 3: "",
        4: "msedge.exe", 5: "chrome.exe", 6: "firefox.exe",
    })
    # Electron apps share the browser's window class but are not browsers.
    assert doer._is_browser(FakeWindow("Chrome_WidgetWin_1", pid=1)) is False
    assert doer._is_browser(FakeWindow("Chrome_WidgetWin_1", pid=2)) is False
    assert doer._is_browser(FakeWindow("Chrome_WidgetWin_1", pid=3)) is False
    assert doer._is_browser(FakeWindow("MozillaWindowClass", pid=1)) is False
    # A real browser, by process.
    assert doer._is_browser(FakeWindow("Chrome_WidgetWin_1", pid=4)) is True
    assert doer._is_browser(FakeWindow("Chrome_WidgetWin_1", pid=5)) is True
    assert doer._is_browser(FakeWindow("MozillaWindowClass", pid=6)) is True
    # No process id at all: not a browser.
    assert doer._is_browser(FakeWindow("Chrome_WidgetWin_1")) is False


def test_goto_electron_in_front_opens_browser(monkeypatch, fakes):
    # Antigravity in front (Electron: Chrome_WidgetWin_1, Antigravity.exe) and no
    # real browser anywhere: goto must open the browser, not act on Antigravity.
    _fake_psutil(monkeypatch, {1: "Antigravity.exe"})
    electron = FakeWindow("Chrome_WidgetWin_1", pid=1)
    fakes["auto"].GetForegroundControl = lambda: electron
    fakes["auto"].GetRootControl = lambda: object()
    fakes["auto"].WalkControl = lambda root, maxDepth=1: [(electron, 1)]
    opened = []
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: opened.append(url) or True)
    msg = doer.do({"kind": "goto", "target": "Facebook.com"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Went to Facebook.com"
    assert opened == ["https://Facebook.com"]
    assert fakes["auto"].keys == []  # no Ctrl+T / Ctrl+L / typing at Antigravity
    assert fakes["auto"].moves == [] and fakes["auto"].clicks == []
    assert fakes["overlay"].plays == []  # no circling Antigravity's title bar
    assert electron.focused == 0  # never brought to the front as a browser


def test_goto_real_browser_in_front_new_tab(monkeypatch, fakes):
    # Edge in front (Chrome_WidgetWin_1, msedge.exe): it IS a browser, so goto
    # opens a new tab in it instead of opening another browser window.
    _fake_psutil(monkeypatch, {4: "msedge.exe"})
    edge = FakeWindow("Chrome_WidgetWin_1", pid=4)
    fakes["auto"].GetForegroundControl = lambda: edge
    fakes["auto"].GetRootControl = lambda: object()
    fakes["auto"].WalkControl = lambda root, maxDepth=1: [(edge, 1)]
    monkeypatch.setattr(doer, "_address_bar", lambda b: (100, 10, 900, 40))
    opened = []
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: opened.append(url) or True)
    msg = doer.do({"kind": "goto", "target": "Facebook.com"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Went to Facebook.com"
    assert opened == []  # the browser was already open: no new window
    assert edge.focused == 1
    assert fakes["auto"].keys == ["{Ctrl}t", "{Ctrl}l", "https://Facebook.com", "{Enter}"]
    assert fakes["auto"].moves == [(500, 25)]
    assert fakes["overlay"].plays == [((0, 0), [(100, 10, 900, 40)])]


def test_fill_form_uses_the_snapshot_it_is_given(monkeypatch, fakes, clear_pending):
    """When no browser window is found, fill_form reads the snapshot passed
    to do() for the boxes in view and works with the UIA elements injected
    in it: it never takes a fresh full snapshot. (A fresh read before any
    scroll would see the bar itself, which has no form boxes; the bulk
    cached read is used instead when a browser window is present.)"""
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com"})
    snap_calls = {"n": 0}

    def counting_snapshot():
        snap_calls["n"] += 1
        return Snapshot(items=[])

    monkeypatch.setattr(doer.screen_read, "snapshot", counting_snapshot)
    first = Snapshot(items=[Item("Edit", "Email address", (100, 100, 400, 130))])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 1 field: email" in msg
    assert snap_calls["n"] == 0  # no fresh full snapshot: the given one is used
    assert fakes["auto"].clicks == [(250, 115)]
    assert fakes["auto"].keys == ["{Ctrl}a", "test@example.com", "{Esc}"]


def test_fill_form_skips_address_bar_and_oversized_boxes(monkeypatch, fakes, clear_pending):
    """The browser's address bar (named like an address) and any box the size of
    the screen are not form fields: only the real boxes are filled."""
    monkeypatch.setattr(doer.screen_read, "snapshot", lambda: Snapshot(items=[]))
    snap = Snapshot(items=[
        Item("Edit", "Address and search bar", (148, 51, 1557, 75)),
        Item("Edit", "Email address", (100, 100, 400, 130)),
        Item("Edit", "Street address", (100, 150, 400, 180)),
        Item("Edit", "Whole page", (0, 121, 1920, 1032)),
        Item("Edit", "Password", (100, 200, 400, 230)),
    ])
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "address": "1 Test Street"})
    msg = doer.do({"kind": "fill_form"}, snap, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 2 fields" in msg
    assert "email" in msg and "address" in msg
    assert "not a form field" in msg
    assert fakes["auto"].clicks == [(250, 115), (250, 165)]
    assert fakes["auto"].keys == ["{Ctrl}a", "test@example.com", "{Esc}", "{Ctrl}a", "1 Test Street", "{Esc}"]
    assert (852, 63) not in fakes["auto"].clicks  # the address bar's centre
    assert (960, 576) not in fakes["auto"].clicks  # the whole-page box's centre
    assert (250, 215) not in fakes["auto"].clicks  # the password box
    assert fakes["overlay"].plays == []  # no ring for a fill
    assert fakes["overlay"].moves == [((0, 0), (250, 115)), ((250, 115), (250, 165))]  # the plane moves box to box


def test_fill_form_escapes_dropdown_between_fields(monkeypatch, fakes, clear_pending):
    """After typing a value, Escape dismisses the autocomplete dropdown before the mouse moves to the next box, so a click never lands on a suggestion."""
    snap = Snapshot(items=[
        Item("Edit", "Email address", (100, 100, 400, 130)),
        Item("Edit", "Street address", (100, 150, 400, 180)),
    ])
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "address": "1 Test Street"})
    msg = doer.do({"kind": "fill_form"}, snap, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 2 fields" in msg
    assert fakes["auto"].events == [
        ("move", (250, 115)), ("click", (250, 115)),
        ("keys", "{Ctrl}a"), ("keys", "test@example.com"), ("keys", "{Esc}"),
        ("move", (250, 165)), ("click", (250, 165)),
        ("keys", "{Ctrl}a"), ("keys", "1 Test Street"), ("keys", "{Esc}"),
    ]


def test_fill_form_moves_without_ring(monkeypatch, fakes, clear_pending):
    """A fill moves the plane to each box but never draws the ring around it."""
    monkeypatch.setattr(doer.screen_read, "snapshot", lambda: Snapshot(items=[]))
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "full_name": "Test Person"})
    msg = doer.do({"kind": "fill_form"}, _form_snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 1 field: email" in msg
    assert fakes["overlay"].plays == []  # no ring tour for a fill
    assert fakes["overlay"].moves == [((0, 0), (250, 115))]  # the plane just moves to the box

def test_parse_check_form():
    assert doer.parse_action("check the form") == {"kind": "check_form"}
    assert doer.parse_action("check the form and make sure it's accurate") == {"kind": "check_form"}
    assert doer.parse_action("check that the form") == {"kind": "check_form"}
    assert doer.parse_action("verify the form") == {"kind": "check_form"}
    assert doer.parse_action("make sure the form is accurate") == {"kind": "check_form"}
    assert doer.parse_action("is the form accurate") == {"kind": "check_form"}
    assert doer.parse_action("is the form right") == {"kind": "check_form"}
    assert doer.parse_action("make sure it's accurate") == {"kind": "check_form"}
    assert doer.parse_action("check the form please") == {"kind": "check_form"}
    # The owner's live phrasings, 2026-11-12 13:55 — all four fell through to find
    assert doer.parse_action("check this form") == {"kind": "check_form"}
    assert doer.parse_action("Check this form to make sure its accurate") == {"kind": "check_form"}
    assert doer.parse_action("look at this form and make sure its accurate") == {"kind": "check_form"}
    assert doer.parse_action("is this form accurate") == {"kind": "check_form"}
    # variants of the same intent
    assert doer.parse_action("check the form to make sure it's accurate") == {"kind": "check_form"}
    assert doer.parse_action("double-check the form") == {"kind": "check_form"}
    assert doer.parse_action("is this form right?") == {"kind": "check_form"}
    assert doer.parse_action("verify this form for me") == {"kind": "check_form"}
    assert doer.parse_action("make sure its accurate") == {"kind": "check_form"}
    # bare "look at this form" is still a find, not a check
    assert doer.parse_action("look at this form") is None
    assert doer.parse_action("check the form and submit it") is None  # no submit, ever
    assert doer.parse_action("fill in the form") == {"kind": "fill_form"}  # fill stays fill


def test_parse_fill_this_form_out_for_me():
    assert doer.parse_action("fill this form out for me") == {"kind": "fill_form"}


def test_parse_fill_this_form_out_on_my_screen():
    assert doer.parse_action("fill this form out on my screen") == {"kind": "fill_form"}


def test_check_form_names_wrong_and_empty_and_never_touches_mouse_or_keyboard(monkeypatch, fakes):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "first_name": "Sam", "state": "AR"})
    snap = Snapshot(items=[
        Item("Edit", "Email address", (100, 100, 400, 130), value="test@example.com"),
        Item("Edit", "First name", (100, 150, 400, 180), value="Rivera"),
        Item("Edit", "State", (100, 200, 400, 230), value=""),
        Item("Edit", "Password", (100, 250, 400, 280), value="secret"),
    ])
    msg = doer.do({"kind": "check_form"}, snap, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "1 right" in msg
    assert "1 wrong" in msg
    assert "First name says 'Rivera' but should say 'Sam'" in msg
    assert "State is empty but should say 'AR'" in msg
    # A check only reads: no mouse, no keyboard, no plane.
    assert fakes["auto"].clicks == [] and fakes["auto"].moves == [] and fakes["auto"].keys == []
    assert fakes["overlay"].plays == [] and fakes["overlay"].moves == []


def test_check_form_bulk_read_reads_live_value_and_scrolls(monkeypatch, fakes):
    """Live check 2026-11-12 14:09: the snapshot OCR read the email as
    'samrivera12345 @example.com' (phantom space) and Last name / Date of
    birth as empty, because OCR joins words with spaces and cannot see
    off-screen boxes. With a browser window present the check must use the
    bulk read + ScrollIntoView + live ValuePattern instead, so all three
    read as right — and the real mouse must never move, nothing typed or
    clicked; only the plane follows the check."""
    monkeypatch.setattr(doer, "_profile", lambda: {
        "email": "samrivera12345@example.com", "last_name": "Rivera",
        "dob": "01/02/1990",
    })
    browser = FakeBrowser()
    monkeypatch.setattr(doer, "_find_browser", lambda: browser)
    email_ctrl = FakeCtrl((100, 900, 400, 930), visible_rect=(100, 100, 400, 130),
                          value="samrivera12345@example.com")
    last_ctrl = FakeCtrl((100, 950, 400, 980), visible_rect=(100, 150, 400, 180),
                         value="Rivera")
    dob_ctrl = FakeCtrl((100, 1000, 400, 1030), visible_rect=(100, 200, 400, 230),
                        value="01/02/1990")

    def fake_bulk(b):
        assert b is browser
        return [
            Item("Edit", "Email address", (100, 900, 400, 930), ctrl=email_ctrl),
            Item("Edit", "Last name", (100, 950, 400, 980), ctrl=last_ctrl),
            Item("Edit", "Date of birth", (100, 1000, 400, 1030), ctrl=dob_ctrl),
        ]

    monkeypatch.setattr(doer.screen_read, "read_form_fields", fake_bulk)
    # The snapshot OCR says the opposite: phantom space in the email, the
    # other two empty. If the check used it, all three would be mis-reported.
    snap = Snapshot(items=[
        Item("Edit", "Email address", (100, 900, 400, 930), value="samrivera12345 @example.com"),
        Item("Edit", "Last name", (100, 950, 400, 980), value=""),
        Item("Edit", "Date of birth", (100, 1000, 400, 1030), value=""),
    ])
    msg = doer.do({"kind": "check_form"}, snap, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert msg == "Checked the form: all 3 boxes are right."
    assert email_ctrl.pattern.calls == 1  # scrolled into view
    assert last_ctrl.pattern.calls == 1
    assert dob_ctrl.pattern.calls == 1
    assert fakes["auto"].moves == [] and fakes["auto"].clicks == [] and fakes["auto"].keys == []
    assert len(fakes["overlay"].moves) == 3  # plane follows; real mouse never moved
    assert fakes["overlay"].plays == []


def test_check_form_live_value_unavailable_is_unreadable(monkeypatch, fakes):
    """A bulk-read field whose Value pattern is unavailable cannot be read:
    it is reported as unreadable, not as empty, and the check does not crash."""
    monkeypatch.setattr(doer, "_find_browser", lambda: FakeBrowser())
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com"})
    ctrl = FakeCtrl((100, 100, 400, 130), value=None)  # no Value pattern
    monkeypatch.setattr(doer.screen_read, "read_form_fields",
                        lambda b: [Item("Edit", "Email address", (100, 100, 400, 130), ctrl=ctrl)])
    msg = doer.do({"kind": "check_form"}, Snapshot(items=[]), FakeLLM(),
                  fakes["overlay"], fakes["bar"], (0, 0))
    assert "1 I couldn't read" in msg
    assert "for Email address I couldn't read the value" in msg
    assert fakes["auto"].moves == [] and fakes["auto"].clicks == [] and fakes["auto"].keys == []


def test_fill_form_scrolls_to_field_below_the_fold(monkeypatch, fakes, clear_pending):
    """A box below the screen is scrolled into view through its own UIA element
    (ScrollIntoView) and clicked at that element's current rect -- no full
    snapshot is taken to re-find it, and no blind wheel step is needed."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com"})
    ctrl = FakeCtrl((100, 700, 400, 730), visible_rect=(100, 100, 400, 130))
    first = Snapshot(items=[Item("Edit", "Email address", (100, 700, 400, 730), ctrl=ctrl)])
    snap_calls = {"n": 0}

    def counting_snapshot():
        snap_calls["n"] += 1
        return Snapshot(items=[])

    monkeypatch.setattr(doer.screen_read, "snapshot", counting_snapshot)
    monkeypatch.setattr(doer.screen_read, "ocr_screen", lambda: [])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 1 field: email" in msg
    assert snap_calls["n"] == 0  # no full re-snapshot to re-find the field
    assert ctrl.pattern.calls == 1  # the element scrolled itself into view
    assert fakes["auto"].wheels == []  # no blind wheel for a field with an element
    assert fakes["auto"].clicks == [(250, 115)]  # the element's NEW centre, after the scroll
    assert fakes["auto"].keys == ["{Ctrl}a", "test@example.com", "{Esc}"]


def test_fill_form_field_never_appears_is_reported_not_spun_on(monkeypatch, fakes, clear_pending):
    """A box whose element never scrolls into view is reported as 'Couldn't reach'
    and the fill does not spin and does not click it: one ScrollIntoView, one
    wheel fallback, then it moves on (the discovery scrolls are bounded too)."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com"})
    # ScrollIntoView never moves it: it stays below the fold.
    ctrl = FakeCtrl((100, 700, 400, 730), visible_rect=None)
    first = Snapshot(items=[Item("Edit", "Email address", (100, 700, 400, 730), ctrl=ctrl)])
    monkeypatch.setattr(doer.screen_read, "snapshot", lambda: Snapshot(items=[]))
    monkeypatch.setattr(doer.screen_read, "ocr_screen", lambda: [])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Couldn't reach" in msg
    assert fakes["auto"].clicks == []  # never clicked a box it could not see
    assert ctrl.pattern.calls == 1  # one ScrollIntoView, not a retry loop
    assert len(fakes["auto"].wheels) <= 4  # one wheel fallback plus bounded discovery scrolls


def test_fill_form_below_fold_field_unreachable_after_max_scrolls(monkeypatch, fakes, clear_pending):
    """A box below the fold whose element never scrolls into view is reported as
    'Couldn't reach', and the summary is produced once, after the last attempt:
    one ScrollIntoView, one wheel fallback, then the fill moves on."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "company": "Test Co"})
    ctrl = FakeCtrl((100, 700, 400, 730), visible_rect=None)  # never comes into view
    first = Snapshot(items=[
        Item("Edit", "Email address", (100, 100, 400, 130)),
        Item("Edit", "Company", (100, 700, 400, 730), ctrl=ctrl),
    ])
    monkeypatch.setattr(doer.screen_read, "snapshot", lambda: Snapshot(items=[]))
    monkeypatch.setattr(doer.screen_read, "ocr_screen", lambda: [])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 1 field: email" in msg
    assert "Couldn't reach" in msg and "Company" in msg
    assert fakes["auto"].clicks == [(250, 115)]  # only the visible box was clicked
    assert ctrl.pattern.calls == 1  # one ScrollIntoView, not a retry loop
    assert len(fakes["auto"].wheels) <= 4  # one wheel fallback plus bounded discovery scrolls


def test_fill_form_half_visible_field_is_scrolled_into_view_before_clicking(monkeypatch, fakes, clear_pending):
    """A box only half visible at the bottom -- its bottom below the work area
    (the taskbar) but its centre still inside the full screen -- is NOT clicked
    at its centre (that would click the taskbar). The fill scrolls it into view
    through its own UIA element (ScrollIntoView) and clicks that element's
    current rect, with NO full snapshot taken to re-find it. This is the live
    failure: Date of birth showed its placeholder after the fill, yet was
    counted as filled."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 560))  # taskbar: y 560..600
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com"})
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    # Half visible: bottom 590 is below the work area, but the centre (250, 565)
    # is inside the full screen, so clicking its centre would click the taskbar.
    ctrl = FakeCtrl((100, 540, 400, 590), visible_rect=(100, 100, 400, 130))
    first = Snapshot(items=[Item("Edit", "Email address", (100, 540, 400, 590), ctrl=ctrl)])
    snap_calls = {"n": 0}

    def counting_snapshot():
        snap_calls["n"] += 1
        return Snapshot(items=[])

    monkeypatch.setattr(doer.screen_read, "snapshot", counting_snapshot)
    monkeypatch.setattr(doer.screen_read, "ocr_screen", lambda: [])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 1 field: email" in msg
    assert snap_calls["n"] == 0  # NO full re-snapshot to re-find the field
    assert ctrl.pattern.calls == 1  # the element scrolled itself into view
    assert fakes["auto"].wheels == []  # no blind wheel: the element's own scroll
    assert fakes["auto"].clicks == [(250, 115)]  # the element's NEW centre, fully in view
    assert 115 < 560  # the click is inside the visible area, above the taskbar
    assert all(e[0] != "wheel" for e in fakes["auto"].events)  # no wheel event at all


def test_fill_form_fully_visible_field_is_clicked_without_scrolling(monkeypatch, fakes, clear_pending):
    """A box fully inside the work area is clicked directly, with no scroll."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 560))
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com"})
    first = Snapshot(items=[Item("Edit", "Email address", (100, 100, 400, 130))])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 1 field: email" in msg
    assert fakes["auto"].wheels == []  # no scroll for a box already in view
    assert fakes["auto"].clicks == [(250, 115)]


def test_fill_form_tall_form_complete_run(monkeypatch, fakes, clear_pending):
    """The whole test form in one run: visible fields, a half-visible Date of
    birth at the bottom (taskbar), a below-fold Password, and Company and
    Nickname below the fold -- all in the ONE read, so there is no discover
    pass and no OCR re-read. Every field with a profile value gets the right
    value in the right box; the three with no value become questions, not
    guesses; the password is never typed; nothing is submitted; the UIA
    snapshot is read once."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 560))  # taskbar: y 560..600
    monkeypatch.setattr(doer, "_profile", lambda: {
        "full_name": "Sam Taylor Rivera",
        "first_name": "Sam",
        "last_name": "Rivera",
        "email": "test@example.com",
        "phone": "(870) 761-2820",
        "address": "2111 County Road 655",
        "city": "Springfield",
        "state": "AR",
        "zip": "12345",
        "country": "United States",
        "dob": "01/02/1990",
    })
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    # Date of birth is half visible at the bottom (bottom 570 below the work
    # area); ScrollIntoView brings it to (100, 200, 400, 230), and its Value
    # pattern reports the value that landed.
    dob = FakeCtrl((100, 540, 400, 570), visible_rect=(100, 200, 400, 230), value="01/02/1990")
    # Company and Nickname are below the fold, but in the ONE read already:
    # they have no profile value, so they become questions -- and are never
    # scrolled to, since only a field about to be clicked needs to be visible.
    company = FakeCtrl((100, 580, 400, 610), visible_rect=(100, 240, 400, 270))
    nickname = FakeCtrl((100, 620, 400, 650), visible_rect=(100, 280, 400, 310))
    snap_calls = {"n": 0}

    def counting_snapshot():
        snap_calls["n"] += 1
        return Snapshot(items=[])

    monkeypatch.setattr(doer.screen_read, "snapshot", counting_snapshot)
    ocr_calls = {"n": 0}

    def counting_ocr():
        ocr_calls["n"] += 1
        return []

    monkeypatch.setattr(doer.screen_read, "ocr_screen", counting_ocr)
    first = Snapshot(items=[
        Item("Edit", "Full name", (100, 20, 400, 50)),
        Item("Edit", "First name", (100, 60, 400, 90)),
        Item("Edit", "Last name", (100, 100, 400, 130)),
        Item("Edit", "Middle name", (100, 140, 400, 170)),
        Item("Edit", "Email address", (100, 180, 400, 210)),
        Item("Edit", "Phone number", (100, 220, 400, 250)),
        Item("Edit", "Street address", (100, 260, 400, 290)),
        Item("Edit", "City", (100, 300, 400, 330)),
        Item("Edit", "State", (100, 340, 400, 370)),
        Item("Edit", "ZIP code", (100, 380, 400, 410)),
        Item("Edit", "Country", (100, 420, 400, 450)),
        Item("Edit", "Date of birth", (100, 540, 400, 570), ctrl=dob),
        Item("Edit", "Company", (100, 580, 400, 610), ctrl=company),
        Item("Edit", "Nickname", (100, 620, 400, 650), ctrl=nickname),
        Item("Edit", "Password", (100, 660, 400, 690)),
    ])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert snap_calls["n"] == 0  # UIA read once and injected; no full re-snapshot
    assert ocr_calls["n"] == 0  # no OCR re-read: the below-fold fields were already read
    assert "Filled in 11 fields" in msg
    assert "first name" in msg and "last name" in msg and "city" in msg and "state" in msg
    assert "Skipped 1 password field" in msg
    assert "Didn't know 3" in msg and "Middle name" in msg and "Company" in msg and "Nickname" in msg
    assert "I didn't submit it" in msg
    # Right value in the right box: the clicks land on each box's own centre
    # (Date of birth at its scrolled-into-view spot), in field order.
    assert fakes["auto"].clicks == [
        (250, 35), (250, 75), (250, 115),  # full, first, last
        (250, 195), (250, 235), (250, 275), (250, 315), (250, 355), (250, 395), (250, 435),  # email..country
        (250, 215),  # date of birth, at its new rect after ScrollIntoView
    ]
    keys = fakes["auto"].keys
    assert len(keys) == 11 * 3  # select-all + value + Escape, per filled field
    assert keys.count("{Esc}") == 11  # one per filled field (dismiss the dropdown)
    assert "Sam Taylor Rivera" in keys and "Sam" in keys and "Rivera" in keys
    assert "Springfield" in keys and "AR" in keys and "01/02/1990" in keys
    # The values landed in the right boxes: each typed value follows the click
    # on its own box, and "Rivera" (last name) never lands after the First-name click.
    assert keys.index("Sam") < keys.index("Rivera")
    # Bounded: one ScrollIntoView for the half-visible box; the unknown
    # below-fold fields were never scrolled to, and no blind wheel was used.
    assert dob.pattern.calls == 1
    assert company.pattern.calls == 0
    assert nickname.pattern.calls == 0
    assert fakes["auto"].wheels == []


def test_fill_form_value_that_did_not_stick_is_not_counted_filled(monkeypatch, fakes, clear_pending):
    """A field whose Value pattern still reads empty after typing is not
    counted as filled: the summary says it didn't stick, instead of claiming
    a value landed that did not. A field whose pattern reports the value is
    counted; one with no Value pattern at all is trusted."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "city": "Springfield", "state": "AR"})
    email_ctrl = FakeCtrl((100, 100, 400, 130), value="")  # typed into, but the box stays empty
    city_ctrl = FakeCtrl((100, 140, 400, 170), value="Springfield")  # the value landed
    first = Snapshot(items=[
        Item("Edit", "Email address", (100, 100, 400, 130), ctrl=email_ctrl),
        Item("Edit", "City", (100, 140, 400, 170), ctrl=city_ctrl),
        Item("Edit", "State", (100, 180, 400, 210)),  # no element: no Value pattern, so trusted
    ])
    monkeypatch.setattr(doer.screen_read, "snapshot", lambda: Snapshot(items=[]))
    monkeypatch.setattr(doer.screen_read, "ocr_screen", lambda: [])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 2 fields: city, state" in msg
    assert "Didn't stick 1: 'Email address'" in msg
    assert "test@example.com" in fakes["auto"].keys  # it was typed, it just did not land


def test_fill_form_unreachable_field_is_skipped_and_next_is_filled(monkeypatch, fakes, clear_pending):
    """A field that cannot be brought into view is reported and the fill moves
    on: the next field after it is still filled and the fill returns."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 560))  # taskbar: y 560..600
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "city": "Springfield", "state": "AR"})
    # A City box hanging past the right edge of the work area (a normal size,
    # so it is a form field, not chrome), whose element never scrolls it into view.
    bad = FakeCtrl((500, 140, 900, 170), visible_rect=None)
    first = Snapshot(items=[
        Item("Edit", "Email address", (100, 100, 400, 130)),
        Item("Edit", "City", (500, 140, 900, 170), ctrl=bad),
        Item("Edit", "State", (100, 180, 400, 210)),
    ])
    monkeypatch.setattr(doer.screen_read, "snapshot", lambda: Snapshot(items=[]))
    monkeypatch.setattr(doer.screen_read, "ocr_screen", lambda: [])
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 2 fields: email, state" in msg
    assert "Couldn't reach 1: 'City'" in msg
    assert fakes["auto"].clicks == [(250, 115), (250, 195)]  # email, then state: city skipped, fill moved on
    assert bad.pattern.calls == 1  # one ScrollIntoView, then it stopped trying
    assert len(fakes["auto"].wheels) <= 4


def test_fill_form_bulk_read_is_the_one_read(monkeypatch, fakes, clear_pending):
    """With a browser window present, the fill's ONE read is the bulk cached
    read of that window (read_form_fields): the snapshot passed to do() is
    not used, and no fresh full snapshot is taken. Below-fold fields come
    back in that one read, so there is no discover pass and no OCR re-read."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 560))
    monkeypatch.setattr(doer, "_profile", lambda: {
        "full_name": "Sam Taylor Rivera", "email": "test@example.com",
        "company": "Test Co",
    })
    browser = FakeBrowser()
    monkeypatch.setattr(doer, "_find_browser", lambda: browser)
    bulk = {"n": 0, "browser": None}
    company = FakeCtrl((100, 700, 400, 730), visible_rect=(100, 100, 400, 130))

    def fake_bulk(b):
        bulk["n"] += 1
        bulk["browser"] = b
        return [
            Item("Edit", "Full name", (100, 20, 400, 50)),
            Item("Edit", "Email address", (100, 60, 400, 90)),
            Item("Edit", "Company", (100, 700, 400, 730), ctrl=company),
        ]

    monkeypatch.setattr(doer.screen_read, "read_form_fields", fake_bulk)
    snap_calls = {"n": 0}

    def counting_snapshot():
        snap_calls["n"] += 1
        return Snapshot(items=[])

    monkeypatch.setattr(doer.screen_read, "snapshot", counting_snapshot)
    ocr_calls = {"n": 0}

    def counting_ocr():
        ocr_calls["n"] += 1
        return []

    monkeypatch.setattr(doer.screen_read, "ocr_screen", counting_ocr)
    # The passed snapshot is empty: if the fill used it, nothing would fill.
    msg = doer.do({"kind": "fill_form"}, Snapshot(items=[]), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert bulk["n"] == 1  # one bulk read
    assert bulk["browser"] is browser  # scoped to the browser window
    assert snap_calls["n"] == 0  # no fresh full snapshot
    assert ocr_calls["n"] == 0  # no OCR re-read: the below-fold field was already read
    assert "Filled in 3 fields" in msg
    assert fakes["auto"].clicks == [(250, 35), (250, 75), (250, 115)]  # company, scrolled into view
    assert company.pattern.calls == 1  # one ScrollIntoView, not a retry loop


def test_fill_form_below_fold_field_in_first_snapshot_is_filled(monkeypatch, fakes, clear_pending):
    """A below-fold field that is already in the one read is filled in the
    same pass: there is no discover loop, no OCR re-read, and no fresh
    snapshot. The field is scrolled into view through its own element."""
    monkeypatch.setattr(doer, "_screen_bounds", lambda: (0, 0, 800, 600))
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 800, 560))
    monkeypatch.setattr(doer, "_profile", lambda: {"email": "test@example.com", "company": "Test Co"})
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    company = FakeCtrl((100, 700, 400, 730), visible_rect=(100, 200, 400, 230))
    first = Snapshot(items=[
        Item("Edit", "Email address", (100, 100, 400, 130)),
        Item("Edit", "Company", (100, 700, 400, 730), ctrl=company),
    ])
    snap_calls = {"n": 0}

    def counting_snapshot():
        snap_calls["n"] += 1
        return Snapshot(items=[])

    monkeypatch.setattr(doer.screen_read, "snapshot", counting_snapshot)
    ocr_calls = {"n": 0}

    def counting_ocr():
        ocr_calls["n"] += 1
        return []

    monkeypatch.setattr(doer.screen_read, "ocr_screen", counting_ocr)
    msg = doer.do({"kind": "fill_form"}, first, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert "Filled in 2 fields: email, company" in msg
    assert snap_calls["n"] == 0
    assert ocr_calls["n"] == 0
    assert company.pattern.calls == 1  # one ScrollIntoView for the below-fold box
    assert fakes["auto"].wheels == []  # no blind wheel
    assert fakes["auto"].clicks == [(250, 115), (250, 215)]  # email, then company scrolled into view


def test_parse_fill_form_phrasings():
    """Every fill phrasing parses as fill_form; anything with 'submit' is refused."""
    for text in (
        "fill in the form",
        "fill this form out",
        "fill this form out for me",
        "fill this form out on my screen",
        "fill out this form",
    ):
        assert doer.parse_action(text) == {"kind": "fill_form"}, text
    assert doer.parse_action("fill in the form and submit it") is None
    assert doer.parse_action("submit the form") is None


# ---------------- "press enter" never sends anything ----------------

def _where(monkeypatch, process, **focus):
    monkeypatch.setattr(doer, "_front_window", lambda: {"title": "", "process": process, "rect": None})
    f = {"kind": "Edit", "name": "", "value": "", "text": None, "read_only": False, "password": False, **focus}
    monkeypatch.setattr(doer, "_focused", lambda: f if focus else None)


@pytest.mark.parametrize("key, process, focus", [
    ("enter", "msedge.exe", {"name": "Email address"}),                        # Enter sends most web forms
    ("enter", "msedge.exe", {"kind": "Document", "name": "Message"}),          # a web chat's box
    ("enter", "msedge.exe", {"kind": "Group", "name": "Type a message"}),
    ("enter", "chrome.exe", {"kind": "CheckBox", "name": "I agree"}),
    ("enter", "chrome.exe", {}),                                               # can't tell where the keyboard is
    ("return", "discord.exe", {"name": "Message #general"}),
    ("enter", "outlook.exe", {"kind": "Button", "name": "Send"}),
    ("space", "msedge.exe", {"kind": "Button", "name": "Place your order"}),
    ("enter", "cmd.exe", {"kind": "Document"}),                                # runs what's typed there
    ("delete", "explorer.exe", {"kind": "ListItem", "name": "Holiday photos"}),
])
def test_keys_that_send_run_or_delete_are_left_to_them(monkeypatch, fakes, key, process, focus):
    _where(monkeypatch, process, **focus)
    message, ok = doer.run([{"kind": "press", "key": key}], Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert not ok and "yours" in message and fakes["auto"].keys == []


@pytest.mark.parametrize("key, process, focus", [
    ("enter", "msedge.exe", {"name": "Search Amazon"}),
    ("enter", "msedge.exe", {"name": "Address and search bar"}),
    ("enter", "msedge.exe", {"kind": "Hyperlink", "name": "Read more"}),
    ("enter", "notepad.exe", {"kind": "Document", "name": "Text editor"}),
    ("enter", "explorer.exe", {"kind": "ListItem", "name": "Holiday photos"}),
    ("space", "msedge.exe", {"name": "Message"}),
    ("space", "msedge.exe", {"kind": "Document", "read_only": True}),          # moves down the page
    ("delete", "msedge.exe", {"name": "Email address"}),
    ("tab", "msedge.exe", {"name": "Email address"}),
])
def test_other_keys_are_pressed(monkeypatch, fakes, key, process, focus):
    _where(monkeypatch, process, **focus)
    _message, ok = doer.run([{"kind": "press", "key": key}], Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert ok and fakes["auto"].keys == [doer.KEYS[key]]


# ---------------- the right details in the right boxes ----------------

@pytest.mark.parametrize("label, key", [
    ("First name *", "first_name"), ("firstName", "first_name"), ("Name (First)", "first_name"), ("Last", "last_name"),
    ("Your full legal name", "full_name"), ("Name", "full_name"), ("First and last name", "full_name"),
    ("What is your name?", "full_name"), ("What's your e-mail address?", "email"), ("E-mail (required)", "email"),
    ("Email e.g. jane@example.com", "email"), ("Email or phone", "email"), ("Confirm your email", "email"),
    ("Phone number (555) 555-5555", "phone"), ("Mobile", "phone"), ("Cell phone", "phone"), ("Home Telephone", "phone"),
    ("Street address", "address"), ("Address line 1", "address"), ("Shipping address", "address"),
    ("billing_city", "city"), ("City / Town", "city"), ("State/Province/Region", "state"), ("Select your state", "state"),
    ("ZIP / Postal code", "zip"), ("Postcode", "zip"), ("Country/Region", "country"),
    ("Date of birth (MM/DD/YYYY)", "dob"), ("Birthday", "dob"), ("Company name", "company"), ("Nickname", "nickname"),
])
def test_boxes_that_ask_for_theirs(label, key):
    assert doer._match_field(label) == key


@pytest.mark.parametrize("label", [
    "Ethnicity", "Statement date", "Name of school", "Emergency contact phone", "Address line 2", "Mother's maiden name",
    "Username", "User name", "Spouse's first name", "Pet name", "File name", "Country code", "Country of birth",
    "City of birth", "Phone type", "Phone extension", "Email subject", "Employer address", "Work phone", "County",
    "Name on card", "Previous address", "City, State, ZIP", "Excellent", "Capacity", "Real estate", "Cellar", "",
    "How did you hear about us?", "Reference name", "Doctor's phone number", "Landlord name", "State your reason",
])
def test_boxes_that_ask_for_something_else(label):
    assert doer._match_field(label) is None


def _filled(monkeypatch, fakes, profile, *labels):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer, "_profile", lambda: profile)
    monkeypatch.setattr(doer, "_work_area", lambda: (0, 0, 1919, 1039))
    items = [Item("Edit", label, (100, 100 + 40 * i, 400, 130 + 40 * i)) for i, label in enumerate(labels)]
    said = doer.do({"kind": "fill_form"}, Snapshot(items=items), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    return said, [k for k in fakes["auto"].keys if not k.startswith("{")]


def test_other_peoples_boxes_stay_empty(monkeypatch, fakes, clear_pending):
    me = {"full_name": "Sam Rivera", "phone": "555-0100", "address": "1 Elm St", "city": "Memphis", "state": "TN"}
    said, typed = _filled(monkeypatch, fakes, me, "Name", "Ethnicity", "Statement date", "Emergency contact phone",
                          "Address", "Address line 2", "Card number", "CVV")
    assert typed == ["Sam Rivera", "1 Elm St"]
    assert "Left 'Card number', 'CVV' to you" in said and "Didn't know 3" in said
    asked = {q["label"] for q in profile_questions.load()}
    assert asked == {"Ethnicity", "Statement date", "Emergency contact phone"}      # never a card, nor line 2


def test_an_answer_given_in_the_chat_is_used_next_time(monkeypatch, fakes, clear_pending):
    """It said "I'll put 'Green' in the 'Favourite colour' box next time", then asked again."""
    _filled(monkeypatch, fakes, {}, "Favourite colour")
    [question] = profile_questions.load()
    said, typed = _filled(monkeypatch, fakes, {question["profile_key"]: "Green"}, "Favourite colour")
    assert typed == ["Green"] and "Filled in 1 field: Favourite colour" in said
