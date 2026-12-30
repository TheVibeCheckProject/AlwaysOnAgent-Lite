"""Lessons ("how do I…?", core/teach.py), noticing what someone did (core/watch_hands.py), "what's this?"
(core/explain.py), and how the plane draws them (core/lesson_frames.py, core/plane_art.py).

The screen, the AI, the mouse and the overlay are faked. No real screen is read and nothing is clicked."""
import sys
import ctypes
import dataclasses
import json
import socket
import threading
import time
import urllib.error
from pathlib import Path

import pytest
from PIL import Image

from core import eyes as eyes_module
from core import explain, lesson_frames, overlay, plane_art, point_me_ui, screen_read, teach, watch_hands
from core.eyes import Eyes, _widened, whereabouts
from core.llm import LLMUnavailable, explain_failure
from core.screen_read import Item, Snapshot
from core.teach import Teacher, lesson_goal, looks_same, parse_next
from core.watch_hands import Hands, Sample

SCREEN = (0, 0, 1920, 1080)


def snap(*names, window="Settings", image=None):
    items = [Item("Button", n, (100, 100 + 60 * i, 260, 140 + 60 * i), n=i + 1) for i, n in enumerate(names)]
    return Snapshot(items=items, window=window, image=image)


class FakeLLM:
    gemini_key = "x"

    def __init__(self, *replies, seen="", before=None):
        self.replies, self.asked, self.seen, self.looked = list(replies), [], seen, 0
        self.before = before                                     # called before each reply, like time passing

    def complete(self, messages, **_):
        self.asked.append(messages[-1]["content"])
        if self.before:
            self.before(len(self.asked))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return {"content": reply if isinstance(reply, str) else json.dumps(reply)}, "fake"

    def look(self, png, prompt, models=None):
        self.looked += 1
        return self.seen


class FakeOverlay:
    def __init__(self):
        self.log = []

    def lesson(self, origin, rect, say, step="", warn="", close="", panel=None, hint="", keys=(), dim=True):
        self.keys = keys
        self.hint = hint
        self.log.append(("lesson", rect, say, step, warn))

    def waiting(self, at, say=""):
        self.log.append(("waiting",))

    def finish(self, at, say):
        self.log.append(("finish", say))

    def clear(self):
        self.log.append(("clear",))

    def notes(self):
        return [e[2] for e in self.log if e[0] == "lesson"]


class FakeBar:
    def __init__(self):
        self.said, self.launched, self.visible = [], 0, True

    def status(self, text, kind=""):
        self.said.append((text, kind))

    def launch(self):
        self.launched += 1


class FakeHands:
    def __init__(self, *does):
        self.does, self.waited, self.pressed_esc = list(does), [], False

    def begin(self):
        pass

    def esc(self):
        return self.pressed_esc

    meanwhile, judge = (), staticmethod(Hands.judge)

    def during(self, work):
        return work(), self.meanwhile.pop(0) if self.meanwhile else None

    def wait(self, do, rect, stop, seconds):
        self.waited.append((do, rect))
        return self.does.pop(0) if self.does else "timeout"


class FakeEyes:
    def __init__(self, hidden=(), gone=(), panel=None):
        self.big = []
        self.hidden, self.gone, self.panel, self.settled = hidden, list(gone), panel, []

    def settle(self, least, stop=None):
        self.settled.append(least)

    def still_there(self, snap, rect):
        return not (self.gone and self.gone.pop(0))

    def showing(self, item):
        return item.name not in self.hidden

    def make_big(self, hwnd):
        self.big.append(hwnd)
        return True

    def panel_over(self, rect):
        return self.panel and (self.panel, "Look near the top.")


def lesson(llm, hands, *screens, first=None, eyes=None):
    screens = list(screens)
    o, bar = FakeOverlay(), FakeBar()
    t = Teacher(o, lambda: screens.pop(0), hands=hands, eyes=eyes or FakeEyes(), sleep=lambda s: None)
    how = t.run("change my wallpaper", first or snap("Start", "Edge", window="Desktop"), llm, (900, 300), bar)
    return how, o, bar


# ---------------------------------------------------------------- which questions are lessons

@pytest.mark.parametrize("text,goal", [
    ("how do I change my wallpaper?", "change my wallpaper"),
    ("How can i make the text bigger", "make the text bigger"),
    ("show me how to print this", "print this"),
    ("can you teach me to zip a folder", "zip a folder"),
    ("where do i click to turn on bluetooth?", "turn on bluetooth"),
    ("how to take a screenshot", "take a screenshot"),
])
def test_how_to_questions_are_lessons(text, goal):
    assert lesson_goal(text) == goal


@pytest.mark.parametrize("text", ["where is the print button", "show me the cart", "open Notepad", "how much is this",
                                  "go to Amazon and search for headphones", "how do i?", "fill in the form", ""])
def test_other_questions_are_not(text):
    assert lesson_goal(text) is None


# ---------------------------------------------------------------- the AI can only point at what's there

def test_a_step_must_be_at_something_on_the_list():
    items = snap("Start", "Edge").items
    assert parse_next('{"do": "click", "n": 2, "say": "Click Edge"}', items).item is items[1]
    for bad in ('{"do": "click", "n": 9, "say": "Click Edge"}', '{"do": "click", "say": "Click Edge"}',
                '{"do": "run", "n": 1, "say": "x"}', "Click the Start button", '{"do": "press", "say": ""}'):
        assert parse_next(bad, items) is None
    page = [Item("Document", "My page", (0, 0, 900, 900), n=1)]
    assert parse_next('{"do": "click", "n": 1, "say": "Click the page"}', page) is None


def test_a_step_never_ends_the_lesson_with_esc_or_asks_for_a_password():
    assert parse_next('{"do": "press", "say": "Press Esc"}', []) is None
    box = [Item("Edit", "Password", (0, 0, 90, 20), n=1)]
    assert parse_next('{"do": "type", "n": 1, "say": "Tell me your password"}', box).say.startswith("Type your password")


def test_only_the_app_s_name_is_opened():
    for say in ("Settings", "Open Settings.", "Open the Settings app"):
        assert parse_next(json.dumps({"do": "open", "say": say}), []).say == "Settings"


def test_a_button_on_the_screen_is_clicked_not_opened_as_an_app():
    items = snap("Back", "Settings and more (Alt+F)", "Settings").items
    step = parse_next('{"do": "open", "say": "Settings and more"}', items)
    assert (step.do, step.item, step.say) == ("click", items[1], "Click Settings and more")
    assert parse_next('{"do": "open", "say": "Settings"}', items).do == "open"         # the app


def test_no_internet_is_said_plainly():
    e = explain_failure([("gemini", urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")))])
    assert e.kind == "offline" and "internet" in str(e) and "urlopen" not in str(e)


def test_the_words_are_kept_short_and_plain():
    step = parse_next(json.dumps({"do": "click", "n": 1, "say": "**Click** " + "very " * 60}), snap("Go").items)
    assert step.say.startswith("Click very") and len(step.say) <= teach.SAY_MAX + 1


# ---------------------------------------------------------------- a whole lesson

def test_a_lesson_from_first_step_to_done():
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "press", "say": "Type wallpaper"},
                  {"do": "click", "n": 2, "say": "Click Background"}, {"do": "done", "say": "Pick any picture."})
    hands = FakeHands("done", "keys", "done")
    how, o, bar = lesson(llm, hands, snap("Search"), snap("Search", "Background"), snap("Picture 1"))
    assert how == "done" and bar.launched == 1
    assert o.notes() == ["Click Start", "Type wallpaper", "Click Background"]
    assert [e[3] for e in o.log if e[0] == "lesson"] == ["Step 1", "Step 2", "Step 3"]
    assert o.log[-1] == ("finish", "Pick any picture.")
    assert 'You said "Click Start". They did it.' in llm.asked[1]              # it knows what's been done
    assert "Background" in llm.asked[2] and "Edge" not in llm.asked[2]         # and sees the screen as it is now
    assert hands.waited[0] == ("click", (100, 100, 260, 140)) and hands.waited[1] == ("press", None)


def test_a_stray_click_that_changes_nothing_costs_nothing():
    first = snap("Start", "Edge", window="Desktop")
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "done", "say": "There."})
    hands = FakeHands("elsewhere", "keys", "done")
    how, o, _ = lesson(llm, hands, first, first, snap("Search"), first=first)
    assert how == "done" and len(llm.asked) == 2 and len(hands.waited) == 3
    assert o.notes() == ["Click Start"] * 2 and "Not that one" in o.hint        # and it says that wasn't it


def test_a_key_that_did_nothing_is_said_so():
    first = snap("Start", window="Desktop")
    llm = FakeLLM({"do": "press", "say": "Press Enter"}, {"do": "done", "say": "There."})
    lesson(llm, FakeHands("keys"), first, first=first)
    assert "didn't work" in llm.asked[1]


def test_a_wrong_turn_is_worked_from():
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "click", "n": 1, "say": "Close this window"},
                  {"do": "done", "say": "There."})
    how, _, _ = lesson(llm, FakeHands("elsewhere", "done"), snap("Close", window="Edge"), snap("Search"))
    assert how == "done" and "They clicked something else." in llm.asked[1] and '"Edge"' not in llm.asked[2]


def test_a_button_that_isn_t_showing_is_asked_for_again():
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "click", "n": 1, "say": "Click Hidden"},
                  {"do": "click", "n": 1, "say": "Click Shown"}, {"do": "done", "say": "There."})
    how, o, _ = lesson(llm, FakeHands("done", "done"), snap("Hidden", "Shown"), snap("X"),
                       eyes=FakeEyes(hidden=["Hidden"]))
    assert how == "done" and o.notes() == ["Click Start", "Click Shown"]
    assert "Hidden" not in llm.asked[2].split("On screen:")[1]


def test_a_menu_that_was_closing_is_looked_at_again():
    """Live, 2026-12-27: the Start menu's "Settings" was read as the menu slid away, and the plane circled the desktop."""
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "click", "n": 1, "say": "Click the old one"},
                  {"do": "click", "n": 1, "say": "Click Personalization"}, {"do": "done", "say": "There."})
    how, o, _ = lesson(llm, FakeHands("done", "done"), snap("Settings"), snap("Personalization"), snap("X"),
                       eyes=FakeEyes(gone=[True]))
    assert how == "done" and o.notes() == ["Click Start", "Click Personalization"]


def test_in_the_start_menu_the_note_says_where_to_look():
    eyes = FakeEyes(panel=(0, 90, 800, 1000))
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Settings"}, {"do": "done", "say": "There."})
    _, o, _ = lesson(llm, FakeHands("done"), snap("X"), eyes=eyes)
    assert o.hint == "Look near the top." and eyes.settled == [teach.LAUNCH_S]


def test_a_menu_s_neighbour_counts_as_part_of_it():
    """Live, 2026-12-27: Start says it ends at 858, but its phone panel (after a small gap) goes on to 1126."""
    covered = lambda x, y: 0 <= x <= 858 or 866 <= x <= 1126
    l, _, r, _ = _widened((0, 142, 858, 1032), 400, covered)
    assert l == 0 and 1110 <= r <= 1126


def test_the_page_s_own_title_isn_t_the_next_step():
    page = snap("Personalization", "Background")
    page.items[0].kind = "Text"
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Personalization"},
                  {"do": "click", "n": 1, "say": "Click Personalization"},
                  {"do": "click", "n": 1, "say": "Click Background"}, {"do": "done", "say": "There."})
    how, o, _ = lesson(llm, FakeHands("done", "done"), page, snap("X"), first=snap("Personalization"))
    assert how == "done" and o.notes() == ["Click Personalization", "Click Background"]


def test_only_what_the_lesson_needs_is_sent():
    items = [Item("Button", "Start", (0, 1040, 40, 1080)), Item("Text", "Signed in as sam.p@mail.example.com", (10, 10, 90, 20)),
             Item("Text", "Call 0800 555 0199 11", (10, 30, 90, 40), "ocr"),
             Item("Text", "divorce papers.pdf", (700, 700, 800, 720), "ocr")]
    s = Snapshot(items, window="Settings", window_rect=(0, 0, 400, 400))
    llm = FakeLLM({"do": "done", "say": "There."})
    lesson(llm, FakeHands(), first=s)
    sent = llm.asked[0]
    assert "Start" in sent and "(an email address)" in sent and "(a number)" in sent
    assert "sam.p" not in sent and "0199" not in sent and "divorce" not in sent
    assert len(teach.without_private(s, everywhere=True).items) == 4             # a right-click's menu can be outside


def test_steps_the_ai_foresaw_need_no_asking():
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Home", "then": ["Settings", "Personalization", "Background"]},
                  {"do": "done", "say": "There."})
    how, o, _ = lesson(llm, FakeHands("done", "done", "done", "done"), snap("Settings", "Word"),
                       snap("System", "Personalization"), snap("Background", "Colors"), snap("Picture"), first=snap("Home"))
    assert how == "done" and len(llm.asked) == 2
    assert o.notes() == ["Click Home", "Click Settings", "Click Personalization", "Click Background"]


def test_what_was_foreseen_is_dropped_when_it_s_not_so():
    first = {"do": "click", "n": 1, "say": "Click Home", "then": ["Mail"]}
    for hands, screen in ((FakeHands("elsewhere", "done"), snap("Mail", window="Odd")),        # a wrong turn
                          (FakeHands("done", "done"), snap("Mail", "Mail")),               # which one?
                          (FakeHands("done", "done"), snap("Other"))):                             # not there
        llm = FakeLLM(first, {"do": "click", "n": 1, "say": "Asked"}, {"do": "done", "say": "There."})
        _, o, _ = lesson(llm, hands, screen, snap("X"), first=snap("Home"))
        assert o.notes() == ["Click Home", "Asked"]
    assert teach.foreseen(["Delete"], snap("Delete")) is None                    # one that counts is always asked about


def test_lessons_never_go_through_the_start_menu():
    """The owner, 2026-12-27: "the main issue is the start menu. Covering up everything." """
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start", "then": ["Settings", "Personalization"]},
                  {"do": "done", "say": "There."})
    opened = []
    screens = [snap("System", "Personalization"), snap("Background")]
    o, bar = FakeOverlay(), FakeBar()
    t = Teacher(o, lambda: screens.pop(0), hands=FakeHands("done"), eyes=FakeEyes(), opener=lambda n: opened.append(n) or 0)
    assert t.run("change my wallpaper", snap("Start"), llm, (0, 0), bar) == "done"
    assert opened == ["Settings"] and o.notes() == ["Click Personalization"]
    assert "Settings was opened for them" in llm.asked[1]
    for step in (teach.Step("press", "Press the Windows key", None, ["Word"]),
                 teach.Step("click", "Click Search", snap("Search").items[0], ["Word"])):
        assert teach.without_start(step) == teach.Step("open", "Word")
    keep = teach.Step("press", "Press the Windows key and D", None, ["Word"])
    assert teach.without_start(keep) is keep


def test_an_app_that_can_t_be_found_is_not_opened(monkeypatch):
    App = teach.apps.App
    made = lambda *names: [App(name=n, **{f.name: "" for f in dataclasses.fields(App) if f.name != "name"}) for n in names]
    started = []
    monkeypatch.setattr(teach.doer, "_open_and_wait", lambda app, *a: started.append(app.name) or {"hwnd": 5})
    monkeypatch.setattr(teach.apps, "find", lambda name: made("Word", "WordPad") if name == "word" else made("Paint A", "Paint B"))
    assert teach.open_for_them("word") == 5 and started == ["Word"]
    assert teach.open_for_them("paint") is None and started == ["Word"]               # two could be meant: don't guess


def test_a_wide_row_is_circled_at_its_words():
    row = Item("Button", "Background", (480, 180, 1860, 262), words=[("Background", (520, 205, 650, 235))])
    assert teach.spot(row) == (520, 205, 650, 235)
    assert teach.spot(Item("Button", "Go", (0, 0, 90, 30), words=[("Go", (30, 5, 60, 25))])) == (0, 0, 90, 30)


def test_keys_are_drawn_on_the_note():
    keys = lambda say: teach.keys_in(teach.Step("press", say))
    assert keys("Hold the Windows key and press D") == ["Win", "D"] and keys("Press Enter") == ["Enter"]
    assert keys("Press Ctrl and P") == ["Ctrl", "P"] and keys("Press Ctrl + P") == ["Ctrl", "P"]
    plain, drawn = plane_art.card("Press Enter"), plane_art.card("Press Enter", keys=["Enter"])
    assert drawn.height > plain.height


def test_plus_and_minus_are_keys_too():
    keys = lambda say: teach.keys_in(teach.Step("press", say))
    assert keys("Press the Ctrl key and the plus key together to zoom in") == ["Ctrl", "+"]
    assert keys("Hold Ctrl and press the plus key") == ["Ctrl", "+"] and keys("Press Ctrl and +") == ["Ctrl", "+"]
    assert keys("Press Ctrl + +") == ["Ctrl", "+"] and keys("Hold Ctrl and press the minus key") == ["Ctrl", "-"]
    assert keys("Press Ctrl plus P")[0] == "Ctrl" and "+" not in keys("Press Ctrl plus P")


def text_size(at="at 0%", off=True):
    return Snapshot([Item("Slider", "Text size", (400, 350, 540, 380), n=1, value=at),
                     Item("Button", "Apply", (560, 350, 690, 380), n=2, off=off)], window="Settings")


def test_a_slider_is_dragged_before_apply():
    """2026-12-28, live: "Click Apply", with the slider not moved and Apply greyed out."""
    llm = FakeLLM({"do": "click", "n": 2, "say": "Click Apply"}, {"do": "click", "n": 1, "say": "Drag the dot right"},
                  {"do": "click", "n": 2, "say": "Click Apply"}, {"do": "done", "say": "Bigger."})
    hands = FakeHands("done", "done")
    _, over, _ = lesson(llm, hands, text_size("at 40%", off=False), snap("Text size"), first=text_size())
    assert "Text size (at 0%)" in llm.asked[0] and "Apply (greyed out)" in llm.asked[0]
    assert "Apply" not in llm.asked[1]                                # it can't be clicked: asked again without it
    assert [d for d, _ in hands.waited] == ["drag", "click"]
    assert over.notes()[:2] == ["Drag the dot right", "Click Apply"]
    assert "Nothing on screen changed" not in llm.asked[2]


def test_a_drag_that_moved_nothing_says_to_hold_the_button():
    llm = FakeLLM({"do": "drag", "n": 1, "say": "Drag the dot right"}, {"do": "done", "say": "Bigger."})
    how, over, _ = lesson(llm, FakeHands("done", "done"), text_size(), text_size("at 40%", off=False), first=text_size())
    assert how == "done" and over.notes() == ["Drag the dot right"] * 2 and "held down" in over.hint
    assert len(llm.asked) == 2                                    # the same step still stands: nothing to ask


def test_the_page_stays_bright_while_they_drag(monkeypatch):
    monkeypatch.setattr(lesson_frames, "monitor_box", lambda p, part="work": SCREEN)
    rest = lesson_frames.step_scenes((900, 300), (400, 500, 500, 530), "Drag it", "", "", "", SCREEN, dim=False)[1]
    img = rest.render(2.0)
    assert img.getpixel((img.width - 3, 3))[3] == 0


def test_the_waiting_note_is_in_the_middle_of_the_screen(monkeypatch):
    """The owner, 2026-12-28: beside the last button, it covered what had to be clicked next."""
    monkeypatch.setattr(lesson_frames, "monitor_box", lambda p, part="work": SCREEN)
    wait = lesson_frames.WaitFrames((60, 90), SCREEN, 1.0, "Good. Finding the next step")
    x, y = wait.note_at
    assert abs(x + wait.note.width / 2 - 960) < 2 and 400 < y < 700
    assert wait.at == lesson_frames.wait_spot((60, 90)) and wait.start == (60, 90)
    assert lesson_frames.WaitFrames((60, 90), SCREEN).at == (60, 90)        # nothing to say: it stays put


def test_a_finished_lesson_gets_a_gold_tick(monkeypatch):
    """Lite's logo is a paper plane with a gold tick: the plane writes one, and leaves it there with the last words."""
    monkeypatch.setattr(lesson_frames, "monitor_box", lambda p, part="work": SCREEN)
    end = lesson_frames.FinishFrames((960, 475), "You made a new folder.", SCREEN)
    assert end.intro < 2.5 and end.still(end.intro + 0.5)                       # quick, then nothing moves
    (l, t, _, _), (mx, my) = end.region, end.mid
    corner = (int(mx + plane_art.TICK[1][0] - l), int(my + plane_art.TICK[1][1] - t - 4))
    assert end.render(0.3).getpixel(corner)[3] < 40 and end.render(3.0).getpixel(corner)[:3] == plane_art.GOLD
    assert my + 56 < end.note_at[1] + 40                                        # above the words, not over them
    for at in ((0, 0), (1919, 1079)):                                           # and it fits in a corner too
        assert lesson_frames.FinishFrames(at, "Done", SCREEN, 2.0).render(1.0).getbbox()


def test_the_box_with_the_cursor_is_pointed_out():
    from core import point_me
    items = [Item("Edit", "New folder", (0, 0, 90, 20), n=1, cursor=True), Item("Edit", "Search", (0, 40, 90, 60), n=2)]
    assert point_me.describe(items) == "1. Edit: New folder (the cursor is in it)\n2. Edit: Search"


def test_nobody_is_told_to_turn_their_wifi_off():
    """2026-12-28, live: asked how to connect, it said "Click Wi-Fi", the switch, and the internet was gone."""
    s = snap("Wi-Fi", "Manage Wi-Fi connections")
    s.items[0].value = "on"
    wrong, right = {"do": "click", "n": 1, "say": "Click Wi-Fi"}, {"do": "click", "n": 1, "say": "Click the arrow"}
    llm = FakeLLM(wrong, right, {"do": "done", "say": "There."})
    _, o, _ = lesson(llm, FakeHands("done"), snap("X"), first=s)
    assert o.notes() == ["Click the arrow"] and "Wi-Fi (on)" in llm.asked[0] and "Wi-Fi (on)" not in llm.asked[1]
    assert teach.foreseen(["Wi-Fi"], s) is None
    assert all(teach._WANTS_OFF.search(g) for g in ("turn off the wifi", "stop the narrator", "disconnect bluetooth"))
    assert not any(teach._WANTS_OFF.search(g) for g in ("connect to the wifi", "know if bluetooth is on", "find another network"))


def test_an_icon_s_letter_isn_t_its_name():
    assert screen_read._clean("\ue994") == "" and screen_read._clean("\ue994 Volume") == "Volume"


def test_only_sliders_are_dragged():
    items = text_size().items
    assert parse_next('{"do":"drag","n":2,"say":"Drag it"}', items) is None
    assert teach.foreseen(["Apply"], text_size()) is None and teach.foreseen(["Apply"], text_size(off=False))


def test_a_picture_with_no_words_is_said_so():
    wifi = Item("Button", "Manage Wi-Fi connections", (100, 100, 130, 130))
    assert teach.wordless(wifi, [wifi, Item("Text", "Available", (90, 140, 140, 150), "ocr")])
    assert not teach.wordless(wifi, [Item("Text", "Wi-Fi", (105, 105, 125, 125), "ocr")])


def test_the_name_of_their_wifi_stays_here():
    s = Snapshot([Item("Button", "Network Smith Family 5G Internet access Tailscale No internet access", (0, 0, 9, 9))])
    assert teach.without_private(s).items[0].name == "Network, Internet access"


def test_one_bad_element_doesn_t_cost_the_whole_list(monkeypatch):
    class C:
        ControlTypeName, Name, IsOffscreen, IsEnabled = "ButtonControl", "Folder", False, False
        BoundingRectangle = type("R", (), {"left": 0, "top": 0, "right": 50, "bottom": 20})

    def walk(root, maxDepth):
        yield C(), 1
        raise OSError("The parameter is incorrect.")
    import uiautomation
    monkeypatch.setattr(uiautomation, "WalkControl", walk)
    assert [(i.name, i.off) for i in screen_read._walk(None)] == [("Folder", True)]


def test_a_thread_keeps_its_line_to_windows_open(monkeypatch):
    """Closed after each reading, with the last one still in use, it left File Explorer half read from the second step of
    every lesson on (2026-12-30, live)."""
    import uiautomation
    opened = []

    class Line:
        def __init__(self):
            opened.append(threading.get_ident())

        def Uninitialize(self):
            pytest.fail("closed while a reading may still be in use")
    monkeypatch.setattr(uiautomation, "UIAutomationInitializerInThread", Line)

    def reads():
        for _ in range(3):
            screen_read.connect()
    for _ in range(2):
        t = threading.Thread(target=reads)
        t.start()
        t.join()
    assert len(opened) == 2                                      # one for each thread, however often it reads
    source = "".join(p.read_text(encoding="utf-8") for p in Path(screen_read.__file__).parent.glob("*.py"))
    assert "with auto.UIAutomationInitializerInThread" not in source


def test_a_list_that_breaks_off_is_read_once_more(monkeypatch):
    full, tries = [Item("Button", str(i), (0, 0, 9, 9)) for i in range(9)], []

    def walk(root, *a, broke=None, **k):
        tries.append(root)
        if len(tries) == 1:
            broke.append(True)
            return full[:2]
        return full
    monkeypatch.setattr(screen_read, "_walk", walk)
    monkeypatch.setattr(screen_read.time, "sleep", lambda s: None)
    assert screen_read._walk_well("window") == full and len(tries) == 2
    assert screen_read._walk_well("window") == full and len(tries) == 3           # whole the first time: once is enough


def test_everything_but_the_thing_is_dimmed(monkeypatch):
    monkeypatch.setattr(lesson_frames, "monitor_box", lambda p, part="work": SCREEN)
    rest = lesson_frames.step_scenes((900, 300), (400, 500, 500, 530), "Click it", "", "", "", SCREEN)[1]
    img = rest.render(2.0)
    assert rest.size == (1920, 1079) and img.getpixel((450, 515))[3] < 8 and img.getpixel((1500, 200))[3] > 100


def test_a_slow_answer_is_explained(monkeypatch):
    monkeypatch.setattr(teach, "SLOW_S", 0.01)
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "done", "say": "There."},
                  before=lambda n: n == 2 and time.sleep(0.15))
    o, said = FakeOverlay(), []
    o.waiting = lambda at, say="": said.append(say)
    Teacher(o, lambda: snap("X"), hands=FakeHands("done"), eyes=FakeEyes()).run("print", snap("Start"), llm, (0, 0), FakeBar())
    time.sleep(0.05)
    assert said[0].startswith("Good") and "slow" in said[1] and len(said) == 2


def in_window(s, hwnd=7, rect=(0, 0, 500, 500)):
    s.window_rect, s.hwnd = rect, hwnd
    return s


def test_a_small_window_is_made_big_for_them(monkeypatch):
    """The owner, 2026-12-27: Settings kept opening tiny, with its buttons folded into a menu."""
    eyes = FakeEyes()
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Home"}, {"do": "click", "n": 1, "say": "Click Open Navigation"},
                  {"do": "click", "n": 1, "say": "Click Personalization"}, {"do": "done", "say": "There."})
    how, o, _ = lesson(llm, FakeHands("done", "done"), in_window(snap("Open Navigation")),
                       in_window(snap("Personalization")), in_window(snap("X")), first=snap("Home"), eyes=eyes)
    assert how == "done" and eyes.big == [7]                                     # once, not at every step
    assert o.notes() == ["Click Home", "Click Personalization"]                  # and never a step for the person


def test_the_ai_isn_t_asked_again_when_its_button_is_still_there_in_the_big_window():
    """2026-12-29, filmed: "Attach" was right; asked again once the window was big, it sent them to their browser."""
    attach, there = {"do": "click", "n": 2, "say": "Click Attach"}, {"do": "done", "say": "There."}
    small, big, eyes = in_window(snap("Emoji", "Attach")), in_window(snap("Browser", "Emoji", "Attach")), FakeEyes()
    how, o, _ = lesson(FakeLLM(attach, there), FakeHands("done"), big, in_window(snap("X")), first=small, eyes=eyes)
    assert how == "done" and o.notes() == ["Click Attach"] and eyes.big == [7]
    # the same when it's a later step that needs the window big
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Mail"}, attach, there)
    how, o, _ = lesson(llm, FakeHands("done", "done"), small, big, in_window(snap("X")), first=snap("Mail"), eyes=FakeEyes())
    assert how == "done" and o.notes() == ["Click Mail", "Click Attach"]


def test_an_app_lite_opens_is_made_big_at_once(monkeypatch):
    monkeypatch.setattr(teach, "FULL", 1)
    eyes, o = FakeEyes(), FakeOverlay()
    llm = FakeLLM({"do": "open", "say": "Settings", "then": ["Personalization"]}, {"do": "done", "say": "There."})
    screens = [in_window(snap("Personalization"), hwnd=42), in_window(snap("X"), hwnd=42)]
    Teacher(o, lambda: screens.pop(0), hands=FakeHands("done"), eyes=eyes, opener=lambda n: 42, sleep=lambda s: None).run(
        "x", snap("Start"), llm, (0, 0), FakeBar())
    assert eyes.big == [42] and o.notes() == ["Click Personalization"]


def test_an_empty_window_is_given_time_to_load():
    box = lambda n: dataclasses.replace(snap(*[f"Thing {i}" for i in range(n)]), window_rect=SCREEN, hwnd=7)
    screens, waited = [box(3), box(3), box(12)], []
    t = Teacher(FakeOverlay(), lambda: screens.pop(0), hands=FakeHands(), eyes=FakeEyes(), sleep=waited.append)
    assert len(t._loaded(teach.Lesson("x")).items) == 12 and len(waited) == 2
    screens[:] = [box(2)] * 9                                    # a tiny app: not waited for forever
    assert len(t._loaded(teach.Lesson("x")).items) == 2 and len(screens) == 9 - teach.LOAD_LOOKS


def test_a_page_the_ai_calls_an_app_is_clicked():
    llm = FakeLLM({"do": "open", "say": "Accessibility"}, {"do": "done", "say": "There."})
    o = FakeOverlay()
    screens = [snap("Accessibility"), snap("Text size")]
    t = Teacher(o, lambda: screens.pop(0), hands=FakeHands("done"), eyes=FakeEyes(), opener=lambda n: None, sleep=lambda s: None)
    t.run("make the text bigger", snap("Accessibility"), llm, (900, 300), FakeBar())
    assert o.notes() == ["Click Accessibility"]


def test_an_app_that_s_already_in_front_isn_t_opened_twice(monkeypatch):
    monkeypatch.setattr(teach, "FULL", 1)
    opened, o = [], FakeOverlay()
    again = {"do": "open", "say": "Settings", "then": ["Personalization"]}
    llm = FakeLLM({"do": "open", "say": "Settings"}, again, {"do": "done", "say": "There."})
    screens = [in_window(snap("Personalization")), in_window(snap("Personalization")), in_window(snap("X"))]
    Teacher(o, lambda: screens.pop(0), hands=FakeHands("done"), eyes=FakeEyes(), opener=lambda n: opened.append(n) or 7,
            sleep=lambda s: None).run("x", snap("Start"), llm, (0, 0), FakeBar())
    assert opened == ["Settings"] and o.notes() == ["Click Personalization"]


def test_a_small_window_that_isn_t_in_the_way_is_left_alone():
    eyes = FakeEyes()
    first = in_window(snap("Mail", window="Edge"), rect=(900, 500, 1200, 800))      # Mail isn't in it
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Mail"}, {"do": "done", "say": "There."})
    lesson(llm, FakeHands("done"), snap("X"), first=first, eyes=eyes)
    assert eyes.big == []


def test_the_taskbar_button_that_would_hide_the_window_is_never_offered():
    s = in_window(Snapshot([Item("Button", "Settings - 1 running window", (600, 1040, 640, 1080)),
                            Item("Button", "Mail - 1 running window", (650, 1040, 690, 1080)),
                            Item("Text", "Settings", (10, 10, 90, 30))], window="Settings"))
    assert [i.name for i in teach.without_private(s).items] == ["Mail - 1 running window", "Settings"]


def test_whereabouts():
    panel = (0, 0, 900, 900)
    assert whereabouts((400, 420, 500, 480), panel) == "level with the plane, in the middle"
    assert whereabouts((800, 850, 890, 890), panel) == "level with the plane, on the right"


def test_eyes_notice_a_spot_that_changed(monkeypatch):
    before = Image.new("RGB", (400, 300), "white")
    before.paste((0, 60, 200), (100, 100, 200, 140))
    now = [before.copy()]
    e = Eyes()
    monkeypatch.setattr(e, "_grab", lambda: now[0])
    s = Snapshot([], image=before)
    assert e.still_there(s, (100, 100, 200, 140)) and e.still_there(s, (900, 900, 950, 950))
    now[0] = Image.new("RGB", (400, 300), "white")
    assert not e.still_there(s, (100, 100, 200, 140))


def test_eyes_wait_until_the_screen_stops_changing(monkeypatch):
    shots = [Image.new("RGB", (400, 300), c) for c in ("black", "white", "black", "white")]
    looks = []
    e = Eyes()
    monkeypatch.setattr(eyes_module.time, "sleep", lambda s: None)
    monkeypatch.setattr(e, "_grab", lambda: looks.append(1) or shots[min(len(looks), len(shots)) - 1])
    e.settle(0)
    assert len(looks) == 5                                       # the fifth look was the same as the fourth


def test_a_button_that_counts_carries_a_warning():
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Delete"}, {"do": "done", "say": "Gone."})
    _, o, _ = lesson(llm, FakeHands("done"), snap("X"), first=snap("Delete"))
    assert "sure" in o.log[0][4]


def test_going_round_in_circles_ends():
    same = {"do": "click", "n": 1, "say": "Click Start"}
    how, o, _ = lesson(FakeLLM(*[same] * 9), FakeHands(*["done"] * 9), *[snap("Start")] * 9)
    assert how == "stuck" and len(o.notes()) == teach.MAX_REPEATS + 1 and "another way" in o.notes()[-1]


def test_a_page_that_never_loads_ends():
    wait = {"do": "wait", "say": ""}
    how, o, _ = lesson(FakeLLM(*[wait] * 9), FakeHands(), *[snap("Loading")] * 9)
    assert how == "stuck" and "load" in o.notes()[-1]


def test_nothing_to_go_on_says_so_in_the_bar():
    how, o, bar = lesson(FakeLLM("no idea", "still none"), FakeHands())
    assert how == "stuck" and bar.said[-1][1] == "bad" and not o.log and not bar.launched
    how, o, bar = lesson(FakeLLM(LLMUnavailable("limit", "Today's free limit is used up.")), FakeHands())
    assert how == "failed" and bar.said[-1] == ("Today's free limit is used up.", "bad") and not o.log


def test_running_out_half_way_says_why():
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, LLMUnavailable("limit", "Today's free limit is used up."))
    how, o, _ = lesson(llm, FakeHands("done"), snap("Search"))
    assert how == "failed" and o.notes()[-1] == "Today's free limit is used up."


def test_esc_ends_it_while_waiting_and_while_thinking():
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "click", "n": 1, "say": "Click Search"})
    how, o, _ = lesson(llm, FakeHands("esc"))
    assert how == "stopped" and o.log[-1] == ("clear",)
    hands = FakeHands("done")
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "click", "n": 1, "say": "Click Search"},
                  before=lambda n: setattr(hands, "pressed_esc", n == 2))
    how, o, _ = lesson(llm, hands, snap("Search"))
    assert how == "stopped" and o.notes() == ["Click Start"] and o.log[-1] == ("clear",)


def test_closing_the_bar_while_it_thinks_starts_nothing():
    o, bar = FakeOverlay(), FakeBar()
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, before=lambda n: setattr(bar, "visible", False))
    how = Teacher(o, snap, hands=FakeHands(), eyes=FakeEyes(), sleep=lambda s: None).run("print", snap("Start"), llm, (0, 0), bar)
    assert how == "stopped" and not o.log


def test_an_old_lesson_can_t_wake_up_over_a_new_one():
    """The AI's answer for the first lesson arrives after they've asked something else."""
    o, bar = FakeOverlay(), FakeBar()
    t = Teacher(o, lambda: snap("Search"), hands=FakeHands("done", "esc"), eyes=FakeEyes(), sleep=lambda s: None)

    def meanwhile(n):
        if n == 2:                                               # thinking about step 2: a new question comes in
            t.show((1, 1, 50, 50), "The new note", (0, 0))
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Start"}, {"do": "click", "n": 1, "say": "Old news"},
                  before=meanwhile)
    assert t.run("print", snap("Start"), llm, (0, 0), bar) == "stopped"
    assert o.notes() == ["Click Start", "The new note"]


def test_the_clock_ticking_over_is_not_a_change():
    assert looks_same(snap("Start", "Clock 10:41"), snap("Start", "Clock 10:42"))
    assert not looks_same(snap("Start"), snap("Start", "Search"))
    assert not looks_same(snap("Start"), snap("Start", window="Other"))
    words = lambda t: Snapshot([Item("Text", w, (0, 0, 9, 9), "ocr") for w in t.split()], window="Game")
    assert not looks_same(words("new game options"), words("sound video back"))         # an app with no named buttons


# ---------------------------------------------------------------- noticing what they did

def hands(*samples):
    """Hands that sees these moments, a second apart unless said otherwise: Sample, or (seconds, Sample)."""
    clock, todo = [0.0], list(samples)

    def sample():
        s = todo.pop(0) if todo else Sample((0, 0)) if clock[0] < 1000 else pytest.fail("still waiting at the end")
        clock[0] += s[0] if isinstance(s, tuple) else 0.03
        return s[1] if isinstance(s, tuple) else s
    return Hands(lambda: sample, lambda: clock[0])


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(watch_hands, "LOOK_EVERY_S", 0)


BOX, IN, OUT = (100, 100, 200, 140), (150, 120), (600, 600)


@pytest.mark.parametrize("do,sample,what", [
    ("click", Sample(IN, left=True), "done"),
    ("click", Sample((206, 120), left=True), "done"),                          # just outside its edge
    ("click", Sample(OUT, left=True), "elsewhere"),
    ("right_click", Sample(IN, right=True), "done"),
    ("press", Sample(OUT, left=True), "elsewhere"),
    ("note", Sample(OUT, left=True), "done"),
    ("click", Sample(IN, esc=True), "esc"),
])
def test_clicks(do, sample, what):
    rect = None if do in ("press", "note") else BOX
    assert hands(Sample(IN), sample).wait(do, rect, threading.Event(), 60) == what


def test_the_wrong_button_on_the_right_thing_isn_t_it():
    h = hands(Sample(IN), Sample(IN, left=True), Sample(IN), Sample(IN, right=True))
    assert h.wait("right_click", BOX, threading.Event(), 60) == "done"


def test_typing_counts_once_they_pause():
    typing = [Sample(IN, last_input=i) for i in range(1, 30)]
    h = hands(Sample(IN), Sample(IN, left=True, last_input=0), Sample(IN, last_input=1), *typing,
              (1.0, Sample(IN, last_input=29)), (1.5, Sample(IN, last_input=29)))
    assert h.wait("type", BOX, threading.Event(), 60) == "keys"


def test_a_drag_is_over_when_they_let_go():
    seen = []
    slide = [Sample((150 + i, 120), left=True) for i in range(20)] + [Sample((170, 120))]
    h = hands(Sample(IN), *slide)
    real = h._sampler()
    h._sampler = lambda: lambda: seen.append(real()) or seen[-1]
    assert h.wait("click", BOX, threading.Event(), 60) == "done" and seen[-1] == slide[-1]


def test_moving_the_mouse_is_not_typing():
    moves = [(1.0, Sample((i, i), last_input=i)) for i in range(1, 6)]
    h = hands(Sample((0, 0)), *moves, (61, Sample((5, 5), last_input=5)))
    assert h.wait("press", None, threading.Event(), 60) == "timeout"


def test_an_esc_from_before_is_forgotten_and_one_while_thinking_isn_t():
    h = hands(Sample(IN, esc=True), Sample(IN), Sample(IN, left=True))
    h.begin()
    assert h.wait("click", BOX, threading.Event(), 60) == "done"
    assert hands(Sample(IN, esc=True)).wait("click", BOX, threading.Event(), 60) == "esc"


def test_a_click_made_while_lite_was_reading_the_screen_counts():
    """2026-12-28, live: the right click came while Lite was still busy with the Enter key before it, and was lost."""
    seen = threading.Event()
    samples = [Sample(IN), Sample(IN), Sample(IN, left=True)]

    def sample():
        if len(samples) == 1:
            seen.set()
        return samples.pop(0) if len(samples) > 1 else samples[0]
    h = Hands(lambda: sample)
    result, click = h.during(lambda: seen.wait(2) and time.sleep(0.1) or "the screen")
    assert result == "the screen" and h.judge("click", BOX, click) == "done"
    assert h.judge("click", BOX, Sample((900, 900), left=True)) == "elsewhere" and h.judge("type", BOX, click) == ""
    # In a lesson: the keys were nothing, the click during the reading was the step
    fast = FakeHands("keys")
    fast.meanwhile = [Sample((180, 120), left=True)]
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click New"}, {"do": "done", "say": "There."})
    how, o, _ = lesson(llm, fast, snap("New"), snap("Folder"), first=snap("New"))
    assert how == "done" and "They did it." in llm.asked[1]


def test_stop_ends_the_wait():
    stop = threading.Event()
    stop.set()
    assert hands(Sample(IN)).wait("click", BOX, stop, 60) == "stopped"


# ---------------------------------------------------------------- "what's this?"

@pytest.mark.parametrize("text,yes", [
    ("what's this?", True), ("what is this button", True), ("what does this mean", True), ("explain this", True),
    ("can you tell me what this does", True), ("what happens if i click this", True), ("what are these", True),
    ("where is this file", False), ("what time is it", False), ("what does it say", False), ("check this form", False),
])
def test_questions_about_this(text, yes):
    assert explain.about_this(text) is yes


def test_explains_the_smallest_thing_under_the_mouse():
    bar = Item("ToolBar", "Tools", (0, 0, 500, 50), n=1)
    save = Item("Button", "Save", (10, 10, 40, 40), n=2)
    llm = FakeLLM({"n": 2, "say": "Saves your work."})
    rect, say = explain.explain("what's this?", Snapshot([bar, save]), (20, 20), llm)
    assert rect == save.rect and say == "Saves your work." and "mouse is on number 2" in llm.asked[0]


def test_a_nameless_picture_is_looked_at_and_a_message_isn_t():
    s = snap("Close", image=Image.new("RGB", (1920, 1080)))
    llm = FakeLLM(seen="The volume icon.")
    rect, say = explain.explain("what's this?", s, (1000, 900), llm)
    assert say == "The volume icon." and rect == (976, 876, 1024, 924) and llm.looked == 1 and not llm.asked
    llm = FakeLLM({"n": 1, "say": "It closes the window."})
    explain.explain("what does this message mean?", s, (1000, 900), llm)
    assert llm.looked == 0                                                     # its words are on the list: no picture


# ---------------------------------------------------------------- the bar sends each question the right way

def test_the_bar_routes_lessons_and_explanations(monkeypatch):
    ui = point_me_ui.PointMeUI()
    went = []
    ui.bar, ui._mouse = FakeBar(), (5, 5)
    ui.hotkey = type("K", (), {"combo": "ctrl+alt+l"})()
    ui.overlay = ui.teacher.overlay = FakeOverlay()
    monkeypatch.setattr(point_me_ui, "load_config", lambda: {"gemini_api_key": "x"})
    monkeypatch.setattr(point_me_ui.screen_read, "snapshot", lambda *a: snap("Start"))
    monkeypatch.setattr(ui.teacher, "run", lambda goal, *a, **k: went.append(("lesson", goal)))
    monkeypatch.setattr(ui.teacher, "show", lambda rect, say, at: went.append(("note", say)))
    monkeypatch.setattr(point_me_ui.explain, "explain", lambda *a: (None, "A button."))
    monkeypatch.setattr(point_me_ui.doer, "run", lambda steps, *a, **k: went.append(("do", steps)) or ("ok", True))
    for text in ("how do I print two copies?", "what's this?", "open Notepad"):
        ui.ask(text, (0, 0))
    assert went == [("lesson", "print two copies"), ("note", "A button."), ("do", [{"kind": "open", "target": "Notepad"}])]
    # Asked with the plane button, the mouse is on the plane: they're told how to point at the thing instead
    ui._mouse = None
    ui.ask("what's this?", (0, 0))
    assert len(went) == 3 and ui.bar.said[-1][0].startswith("Rest the mouse on it, press Ctrl + Alt + L,")


# ---------------------------------------------------------------- how it looks

def test_a_note_stays_on_screen_and_off_the_circle():
    size = plane_art.card("Click Personalization", "Step 2", "Esc stops").size
    for rect in [(900, 500, 1000, 530), (0, 0, 60, 30), (1860, 0, 1920, 30), (0, 1040, 50, 1080), (1800, 1040, 1920, 1080)]:
        ring = overlay.ring_for(rect)
        x, y = plane_art.card_place(ring, size, SCREEN)
        assert 0 <= x and x + size[0] <= 1920 and 0 <= y and y + size[1] <= 1080
        assert x + size[0] <= rect[0] or x >= rect[2] or y + size[1] <= rect[1] or y >= rect[3], rect


def test_every_scene_draws_and_then_holds_still(monkeypatch):
    monkeypatch.setattr(lesson_frames, "monitor_box", lambda p, part="work": SCREEN)
    for scale in (1.0, 2.0):
        fly, rest = lesson_frames.step_scenes((900, 300), (100, 500, 200, 530), "Click it", "Step 1", "", "Esc stops",
                                              SCREEN, scale)
        assert fly.render(fly.total / 2).size == fly.size and fly.total < overlay.FLY_S + overlay.LOOP_S
        assert rest.render(1.0).getchannel("A").getextrema()[1] > 200
        assert not rest.still(0.5) and rest.still(5.0)
        for say in ("", "One moment."):                          # half off the screen
            assert lesson_frames.WaitFrames((5, 5), SCREEN, scale, say).render(1.0).getbbox()
        end = lesson_frames.FinishFrames((1900, 1070), "That's it!", SCREEN, scale)
        assert end.render(1.0).getbbox() and end.render(end.total - 0.001).getchannel("A").getextrema()[1] < 10


@pytest.mark.parametrize("panel", [(0, 142, 858, 1032), (531, 142, 1389, 1032), (1536, 0, 1920, 1032)])
def test_nothing_is_drawn_where_a_menu_would_hide_it(monkeypatch, panel):
    """The real boxes of Search on the left, Start in the middle, and Quick Settings (Windows 11, 1920x1080)."""
    monkeypatch.setattr(lesson_frames, "monitor_box", lambda p, part="work": (0, 0, 1920, 1032))
    rect = (panel[0] + 40, 200, panel[0] + 140, 240)
    [scene] = lesson_frames.step_scenes((30, 1050), rect, "Click Settings", "Step 2", "", "Esc stops", SCREEN,
                                        panel=panel, hint="Look near the top, on the left.")
    img = scene.render(scene.intro + 1.0)
    l, t = scene.region[:2]
    menu = tuple(int(v) for v in (max(0, panel[0] - l), max(0, panel[1] - t), panel[2] - l - 14, panel[3] - t))
    hidden = img.crop(menu).getchannel("A").point(lambda v: 255 if v > 90 else 0).getbbox() if menu[2] > menu[0] else None
    assert img.getchannel("A").getextrema()[1] > 200 and hidden is None
    assert scene.still(8) and not scene.still(scene.intro + 0.5)


def test_the_window_gets_exactly_the_frame():
    """Only the tiles that changed are copied: what's left in the window must still be the whole frame, every time."""
    frames = overlay.Frames((900, 300), [(100, 100, 140, 120), (600, 400, 700, 440)], SCREEN)
    size = frames.size[0] * frames.size[1] * 4
    window, painted = ctypes.create_string_buffer(size), set()
    for i in range(0, 60, 4):
        img = frames.render(i * 0.13)
        painted = overlay._copy_changed(img, ctypes.addressof(window), painted)
        assert window.raw[:size] == overlay._to_bgra_premultiplied(img)


def test_words_the_handwriting_has_no_letters_for():
    assert plane_art.font_for("Klikni Nastavení", 20) is not None
    assert plane_art.font_for("设置", 20) is plane_art.hand_font(20, plain=True)
    assert plane_art.wrap("one two three four", plane_art.hand_font(20), 60, lines=2)[-1].endswith("…")


def test_a_reading_while_the_bar_shows_is_of_the_window_behind_it(monkeypatch):
    """2026-12-29, filmed: the window was made big with the bar still in front, and what was read was the bar."""
    from types import SimpleNamespace as NS
    from core import neon_bar, screen_read
    import inspect
    control = lambda kind, hwnd, box: NS(ClassName=kind, NativeWindowHandle=hwnd, BoundingRectangle=NS(
        left=box[0], top=box[1], right=box[2], bottom=box[3]))
    mail, bar = control("Chrome_WidgetWin_1", 7, (0, 0, 900, 800)), control(screen_read._BAR, 8, (700, 300, 1100, 450))
    seen = {7: True}
    monkeypatch.setitem(sys.modules, "uiautomation", NS(ControlFromHandle={7: mail}.get))
    monkeypatch.setattr(screen_read.ctypes, "windll", NS(user32=NS(
        IsWindowVisible=lambda h: seen.get(h.value, False), IsIconic=lambda h: False)), raising=False)
    monkeypatch.setattr(screen_read, "_front", 0)
    assert screen_read._not_our_bar(bar) == (bar, (700, 300, 1100, 450))         # nothing read before: as it was
    assert screen_read._not_our_bar(mail) == (mail, None)
    assert screen_read._not_our_bar(bar) == (mail, (700, 300, 1100, 450))
    seen.clear()                                                                 # closed meanwhile
    assert screen_read._not_our_bar(bar)[0] is bar
    assert screen_read._not_our_bar(None) == (None, None)
    assert f'"{screen_read._BAR}"' in inspect.getsource(neon_bar)                # its window is still called that
