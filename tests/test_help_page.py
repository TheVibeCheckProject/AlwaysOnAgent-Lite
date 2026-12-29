""" "help" in the bar: what counts as asking for it, the page, and what a click on an example does."""
import time

import pytest

from core import doer, files, places, point_me_ui
from core.help_page import AROUND, GROUPS, Help, HelpFrames, wanted
from core.teach import lesson_goal

HOME = (0, 0, 1920, 1080)


@pytest.mark.parametrize("text", ["help", "Help!", "hlep", "help me", "I need help", "please help me", "?", "??", "what can you do?",
                                  "What can you do for me", "what can i ask", "how do I use this?", "I'm stuck", "im lost",
                                  "show me some examples", "commands", "how does this work?", "open help", "can you help me?"])
def test_asking_for_help(text):
    assert wanted(text)


@pytest.mark.parametrize("text", ["", "help me print this", "where's the help button?", "how do I use Excel?", "find help.pdf",
                                  "type help", "what can I do about the noise", "open the calculator", "how do I print this?",
                                  "what's this?", "write a help wanted ad", "search for help with taxes"])
def test_something_else(text):
    assert not wanted(text)


def test_every_example_is_something_lite_does():
    for _, examples in GROUPS:
        for text in examples:
            asked = places.tidy(text)
            assert doer.parse_steps(asked) or lesson_goal(asked) or files.maybe(asked), text
            assert not wanted(text)


def page(size=(1920, 1080), floor=1032, mouse=lambda: (5, 5)):
    return HelpFrames((900, 300), (0, 0) + size, (0, 0) + size, floor, "Ctrl + Alt + Space", mouse)


@pytest.mark.parametrize("size,floor", [((1920, 1080), 1032), ((1366, 768), 728), ((1280, 720), 680), ((3840, 2160), 2064), ((1080, 1920), 1872)])
def test_it_fits_any_screen_and_nothing_overlaps(size, floor):
    p = page(size, floor)
    for line, x, y in p.lines:
        assert 0 <= x and x + line.width <= size[0] and 0 <= y and y + line.height <= floor
    boxes = [b for b, _ in p.boxes]
    assert len(boxes) == 13
    for i, a in enumerate(boxes):
        assert not any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for b in boxes[i + 1:])


def test_the_mouse_picks_out_an_example_and_then_it_rests():
    at = [(5, 5)]
    p = page(mouse=lambda: at[0])
    p.render(0.1), p.render(2.0)
    assert p.at is None and p.still(3.0)
    l, t, r, b = p.boxes[4][0]
    at[0] = ((l + r) // 2, (t + b) // 2)
    assert not p.still(3.1)
    p.render(3.2)
    assert p.boxes[p.at][1] == "Show me my desktop" and p.still(5.0)


def test_the_arrow_keys_reach_everything():
    p = page()
    p.render(2.0)
    seen = {p.step("down") for _ in range(13)}
    assert len(seen) == 13 and p.step("down") == "Where's the clock?"
    assert p.step("side") == "Open the calculator" and p.step("side") == "Where's the clock?" and p.step("up") == AROUND


class FakeVeil:
    def __init__(self, on_do, dark, keys):
        self.on_do, self.keys, self.lifted, self.said = on_do, keys, False, []
        FakeVeil.last = self

    def show(self):
        pass

    def say(self, words):
        self.said.append(words)

    def lift(self, at_once=False):
        self.lifted = True


class FakeUI:
    def __init__(self):
        self.bar = self.overlay = self.tour = self
        self.opened, self.started, self.cleared = [], 0, 0

    def launch(self):
        pass

    def scene(self, make):
        self.page = make(HOME, 1.0)
        self.page.render(0.0)

    def clear(self):
        self.cleared += 1

    def back_in_front(self):
        pass

    def start(self):
        self.started += 1

    def open_bar(self, text):
        self.opened.append(text)


def showing():
    ui, at = FakeUI(), [(2, 2)]
    h = Help(ui, FakeVeil, lambda: at[0])
    h.show((900, 300))
    assert h.open
    return ui, h, at


def click(ui, at, text):
    l, t, r, b = next(b for b, said in ui.page.boxes if said == text)
    at[0] = ((l + r) // 2 + ui.page.region[0], (t + b) // 2 + ui.page.region[1])
    FakeVeil.last.on_do("next")
    time.sleep(0.3)


def test_a_click_puts_the_example_in_the_bar():
    ui, h, at = showing()
    click(ui, at, "How do I print this?")
    assert ui.opened == ["How do I print this?"] and not h.open and FakeVeil.last.lifted and ui.cleared


def test_show_me_around_starts_the_tour():
    ui, h, at = showing()
    click(ui, at, AROUND)
    assert ui.started == 1 and not ui.opened


def test_the_keyboard_can_do_it_all():
    ui, h, at = showing()
    FakeVeil.last.on_do(FakeVeil.last.keys[0x0D])                            # Enter with nothing picked out: nothing
    assert h.open
    FakeVeil.last.on_do("down"), FakeVeil.last.on_do("down")
    assert FakeVeil.last.said[-1] == "Find my resume"
    FakeVeil.last.on_do("pick")
    time.sleep(0.3)
    assert ui.opened == ["Find my resume"]


@pytest.mark.parametrize("what", ["end", "next"])
def test_esc_or_a_click_beside_it_puts_it_away(what):
    ui, h, at = showing()
    FakeVeil.last.on_do(what)
    time.sleep(0.3)
    assert not h.open and not ui.opened and not ui.started
    h.show((900, 300))                                                       # and it opens again
    assert h.open


def test_the_bar_knows_help_without_an_ai_key(monkeypatch):
    ui, shown = point_me_ui.PointMeUI(), []
    ui.bar, ui.hotkey = FakeUI(), type("K", (), {"combo": "ctrl+alt+space"})()
    monkeypatch.setattr(ui.help, "show", lambda at, keys: shown.append(keys))
    monkeypatch.setattr(ui, "_ask", lambda *a: shown.append("asked"))
    ui.ask("what can you do?", (0, 0))
    assert shown == ["Ctrl + Alt + Space"]
    ui.ask("open the calculator", (0, 0))
    assert shown[-1] == "asked"


def test_no_hint_is_cut_off_at_the_ends(monkeypatch):
    """The bar is as wide as its words, and "Not sure? Type help" is wider than an empty bar."""
    from PIL import ImageFont
    from core import neon_bar
    bar = neon_bar.NeonBar(lambda *a: None, lambda: True, lambda: None)
    bar.scale, bar.screen_w, bar.screen_h = 1.0, 1920, 1080
    bar.font, bar.small = (ImageFont.truetype(str(neon_bar.FONT), n) for n in (29, 19))
    bar.sprite = neon_bar.plane_sprite(0.36)
    drawn = []
    monkeypatch.setattr(bar, "_blit", lambda img, x, y: drawn.append(img))
    for bar.opens in range(len(neon_bar.HINTS)):
        bar._reset()
        for _ in range(40):
            bar._paint()
        assert drawn[-1].width >= bar.small.getlength(bar._hint()) + 20
