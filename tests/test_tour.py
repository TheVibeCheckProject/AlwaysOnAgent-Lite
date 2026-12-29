"""Meet your agent's plane: the pages, whose turn it is, and the windows coming back whatever happens."""
import queue
import threading
import time

import pytest

from core import tour as tour_module
from core.screen_read import Item
from core.tour import ON, Tour, clock_in, keys_said
from core.tour_frames import Line, WriteFrames

HOME = (0, 0, 1920, 1080)
PLANE, CLOCK = (1790, 620, 1848, 678), (1780, 1040, 1890, 1078)


# ---------------------------------------------------------------- the writing

def ink(img):
    return sum(img.getchannel("A").histogram()[60:])


def test_the_words_grow_until_they_re_all_there():
    line = Line("Hi Sam!", "title", 90)
    amounts = [ink(line.upto(k)) for k in (0.0, 0.25, 0.5, 0.75, 1.0)]
    assert amounts == sorted(amounts) and amounts[0] < 0.05 * amounts[-1] < amounts[1]
    assert line.upto(1.0) is line.img


def test_the_pen_goes_from_the_first_letter_to_the_last():
    line = Line("paper plane", "say", 54)
    xs = [line.pen_at(k / 10)[0] for k in range(11)]
    assert xs[0] < 0.15 * line.width and xs[-1] > 0.85 * line.width
    assert all(b > a - 0.12 * line.width for a, b in zip(xs, xs[1:]))        # back a little for a loop, never far


@pytest.mark.parametrize("name", ["Zoë", "Łukasz", "小明", "O'Brien-Featherstonehaugh the Third"])
def test_any_name_can_be_written(name):
    page = WriteFrames((1800, 600), [(f"Hi {name}!", "title")], HOME, home=HOME)
    assert len(page.lines) == 1 and page.lines[0][0].width < HOME[2]
    page.render(page.intro + 1)


def test_no_word_is_left_on_a_line_by_itself():
    page = WriteFrames((1800, 600), [("I'm Nova's paper plane. I live right here on your screen.", "say")], HOME, home=HOME)
    widths = [line.width for line, _, _ in page.lines]
    assert len(widths) == 2 and min(widths) > 0.6 * max(widths)


def test_the_page_stays_clear_of_the_thing_it_points_at_and_the_taskbar():
    for rect in (PLANE, CLOCK, (4, 4, 60, 40)):
        page = WriteFrames((900, 500), [("There it is!", "title"), ("I can find anything on your screen.", "say")], HOME,
                           rect=rect, home=HOME, floor=1032)
        for line, x, y in page.lines:
            assert 0 <= x and x + line.width <= HOME[2] and 0 <= y and y + line.height <= 1032
            assert x + line.width < rect[0] or x > rect[2]


def test_a_click_finishes_the_writing():
    page = WriteFrames((1800, 600), [("Hi Sam!", "title")], HOME, home=HOME)
    page.render(0.1)
    assert not page.done and page.hurry()
    page.render(0.2)
    assert page.done and not page.hurry()


# ---------------------------------------------------------------- the tour

class Scene:
    def __init__(self, words, rect, hint):
        self.words, self.rect, self.hint, self.done, self.perch = words, rect, hint, True, (500, 300)

    def hurry(self):
        return False


class FakeVeil:
    def __init__(self, on_do):
        self.on_do, self.log = on_do, []
        FakeVeil.last = self

    def show(self):
        self.log.append("show")

    def say(self, words):
        self.log.append(words)

    def take_keys(self):
        pass

    def lift(self, at_once=False):
        self.log.append("lift")


class FakeTucked:
    def __init__(self):
        FakeTucked.last, self.came_back = self, 0

    def back(self):
        self.came_back += 1


class FakeUI:
    """The bar "types" its question and sends it at once."""
    def __init__(self, button=PLANE):
        self.asking, self.opened, self.cleared, self.finished = False, 0, 0, []
        self.bar = self.teacher = self.overlay = self
        self.button = type("B", (), {"box": lambda s: button})() if button else None
        self.visible, self.typed, self.tour = False, [], None
        self.help = type("H", (), {"open": False})()

    def keys(self):
        return "Ctrl + Alt + Space"

    def button_wanted(self):
        return True

    def stop(self):
        pass

    def busy(self):
        return False

    def hide(self):
        self.visible = False

    def launch(self):
        self.visible = False

    def demo(self, text):
        assert self.tour.showing
        self.typed.append(text)
        self.tour.asked((960, 340))

    def open_bar(self):
        self.opened += 1
        self.visible = True

    def clear(self):
        self.cleared += 1

    def finish(self, at, say):
        self.finished.append(say)


@pytest.fixture
def tour(monkeypatch):
    monkeypatch.setattr(tour_module, "theirs_in_front", lambda: 0)
    monkeypatch.setattr(tour_module, "TWICE_S", -1.0)

    def make(button=PLANE, clock=CLOCK):
        ui = FakeUI(button)
        t = ui.tour = Tour(ui, FakeVeil, FakeTucked, lambda: clock)
        t.pages = []

        def show(words, rect, hint, home, floor, **more):
            t._scene = Scene(words, rect, hint)
            t.pages.append((words[0][0], rect, hint))
        monkeypatch.setattr(t, "_show", show)
        return t
    return make


def until(check, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


def turn_pages(t, upto):
    """Clicks through to the page with this title."""
    seen = 0
    end = time.monotonic() + 8
    while time.monotonic() < end:
        if t.pages and t.pages[-1][0] == upto:
            return True
        if len(t.pages) > seen and t.pages[-1][2] == ON:
            seen = len(t.pages)
            time.sleep(0.08)
            FakeVeil.last.on_do("next")
        time.sleep(0.01)
    return False


def test_the_whole_way_through(tour, monkeypatch):
    monkeypatch.setattr(tour_module, "SHOWN_S", 0.1)
    t = tour()
    assert t.start() and not t.start()                                       # once at a time
    assert turn_pages(t, "Your turn!")
    assert [(p[0], p[1]) for p in t.pages][1:] == [
        ("This is my button", PLANE), ("Ask me where things are", None), ("There it is!", CLOCK),
        ("Or tell me what to do", None), ("Your turn!", PLANE)]
    assert t.ui.typed == ["Where's the clock?"] and not t.showing
    assert until(lambda: t.their_turn) and t.hide_button is False
    FakeVeil.last.on_do("next")                                              # a click beside the plane does nothing
    time.sleep(0.2)
    assert t.running and t.ui.opened == 0
    assert t.clicked() and until(lambda: t.ui.opened == 1)
    assert "lift" in FakeVeil.last.log and t.hide_button is None and FakeTucked.last.came_back == 0
    assert t.clicked() is False                                              # from here the plane is the real thing
    t.went("done")
    assert until(lambda: not t.running) and t.ui.finished and FakeTucked.last.came_back == 1


def test_esc_ends_it_and_the_windows_come_back(tour):
    t = tour()
    t.start()
    assert until(lambda: t.pages)
    time.sleep(0.1)
    FakeVeil.last.on_do("end")
    assert until(lambda: not t.running)
    assert len(t.pages) == 1 and FakeTucked.last.came_back == 1 and FakeVeil.last.log[-1] == "lift" and t.ui.cleared
    assert t.hide_button is None and t.start()                               # and it can be seen again
    t.stop()


def test_something_going_wrong_still_brings_the_windows_back(tour, monkeypatch):
    t = tour()
    monkeypatch.setattr(t, "_show", lambda *a, **k: 1 / 0)
    t.start()
    assert until(lambda: not t.running) and FakeTucked.last.came_back == 1 and FakeVeil.last.log[-1] == "lift"


def test_lite_closing_brings_the_windows_back_first(tour):
    t = tour()
    t.start()
    until(lambda: t.pages)
    t.stop()
    assert not t.running and FakeTucked.last.came_back == 1


def test_going_to_another_app_ends_it(tour, monkeypatch):
    t = tour()
    t.start()
    until(lambda: t.pages)
    monkeypatch.setattr(tour_module, "theirs_in_front", lambda: 77)
    assert until(lambda: not t.running) and FakeTucked.last.came_back == 1


def test_putting_the_bar_away_at_their_turn_goes_back_quietly(tour):
    t = tour()
    t.start()
    assert turn_pages(t, "Your turn!") and until(lambda: t.their_turn)
    t.clicked()
    until(lambda: t.ui.opened)
    t.ui.visible = False
    assert until(lambda: not t.running) and not t.ui.finished and FakeTucked.last.came_back == 1


def test_help_at_their_turn_isn_t_their_question_yet(tour, monkeypatch):
    monkeypatch.setattr(tour_module, "SHOWN_S", 0.1)
    t = tour()
    t.start()
    assert turn_pages(t, "Your turn!") and until(lambda: t.their_turn)
    t.clicked()
    assert until(lambda: t.ui.opened)
    t.went("help")
    t.ui.help.open, t.ui.visible = True, False                               # reading it, with the bar away
    time.sleep(1.8)
    assert t.running and not t.ui.finished
    t.ui.help.open, t.ui.visible = False, True                               # they picked an example
    time.sleep(0.3)
    assert t.running and not t.ui.finished
    t.went("done")
    assert until(lambda: not t.running) and t.ui.finished


def test_no_clock_and_no_plane_button_still_make_a_tour(tour):
    t = tour(button=None, clock=None)
    t.start()
    assert turn_pages(t, "Your turn!")
    assert [p[0] for p in t.pages][1:] == ["Ask any time", "Or tell me what to do", "Your turn!"]
    assert all(p[1] is None for p in t.pages) and not t.ui.typed
    t.stop()


def test_the_first_click_finishes_the_writing_and_a_double_click_is_one(tour, monkeypatch):
    t = tour()
    monkeypatch.setattr(tour_module, "TWICE_S", 0.3)
    done = []
    scene = Scene([("Hi", "title")], None, ON)
    scene.hurry = lambda: not done and (done.append(1) or True)
    t._scene = scene
    got = queue.Queue()
    threading.Thread(target=lambda: got.put(t._wait(ON)), daemon=True).start()
    time.sleep(0.4)
    t._did.put("next"), t._did.put("next")
    time.sleep(0.4)
    assert done and got.empty()
    t._did.put("next")
    assert got.get(timeout=2) == "next"


def test_the_plane_shows_over_the_tour_s_own_dark_sheet(monkeypatch):
    """The sheet fills the screen, and the plane hides from full-screen things: at "Your turn!" there was nothing to click."""
    from core import point_me_ui
    from core.plane_button import PlaneButton
    ui = point_me_ui.PointMeUI()
    ui.bar = type("B", (), {"visible": False})()
    button = ui.button = PlaneButton(lambda: None, ui._button_away)
    button._hwnd, button._u32 = 1, type("U", (), {"ShowWindow": lambda *a: 1, "SetWindowPos": lambda *a: 1})()
    monkeypatch.setattr(button, "_full_screen", lambda: True)
    button._look()
    assert not button.visible                                                # a film: out of sight, as before
    ui.tour.hide_button = False
    button._look()
    assert button.visible
    for hidden in (True, None):
        ui.tour.hide_button = hidden
        button._look()
        assert not button.visible


# ---------------------------------------------------------------- small things

def test_the_clock_is_the_one_at_the_end_of_the_taskbar():
    news = Item("Button", "Kickoff 7:30 PM", (300, 1040, 500, 1078))
    clock = Item("Button", "Clock 6:34 AM 12/29/2026", CLOCK)
    assert clock_in([clock, news, Item("Button", "Start", (0, 1040, 50, 1078))]) == CLOCK
    assert clock_in([Item("Button", "Uhr 18.34", CLOCK)]) == CLOCK
    assert clock_in([Item("Button", "Start", (0, 0, 9, 9))]) is None


def test_the_keys_are_said_as_they_are_printed():
    assert keys_said("ctrl+alt+space") == "Ctrl + Alt + Space" == keys_said("")


def test_the_examples_are_things_lite_does():
    from core import doer
    from core.teach import lesson_goal
    assert doer.parse_steps("Open the calculator") and doer.parse_steps("Open my pictures")
    assert lesson_goal("How do I change my wallpaper?")


def test_the_page_can_start_it_only_on_this_computer(monkeypatch):
    from core.config import load_config
    from server import app as server_app
    from test_setup_guide import local_client, phone_client
    c = local_client()
    monkeypatch.setattr(server_app, "plane_hook", None)
    assert c.get("/api/plane/tour").json()["available"] is False and c.post("/api/plane/tour").json() == {"started": False}
    fake = type("T", (), {"running": False, "start": lambda s: True})()
    monkeypatch.setattr(server_app, "plane_hook", type("U", (), {"tour": fake})())
    assert c.get("/api/plane/tour").json() == {"available": True, "met": bool(load_config()["point_me"].get("met")), "running": False}
    assert c.post("/api/plane/tour").json() == {"started": True} and c.get("/api/plane/tour").json()["met"] is True
    assert phone_client().post("/api/plane/tour").status_code == 403 and phone_client().get("/api/plane/tour").status_code == 403
