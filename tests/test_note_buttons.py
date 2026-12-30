"""The buttons under a lesson's note (core/note_buttons.py) and what a lesson does when they're pressed (core/teach.py).
The screen, the AI and the mouse are faked, and no window is opened."""
import pytest

from core import lesson_frames
from core.my_lessons import Lessons
from core.note_buttons import SAYS, NoteButtons, draw, for_step, layout
from core.screen_read import Snapshot
from core.teach import Teacher, corner
from core.watch_hands import Hands, Sample
from test_starter_lessons import BY_GOAL, NO_AI, screen
from test_teach import FakeBar, FakeEyes, FakeHands, FakeLLM, FakeOverlay, snap

WORDS = BY_GOAL["make the words bigger"]
OPEN, ACCESS, TEXT, DRAG, APPLY = WORDS["steps"]
BACK = {"kind": "Button", "name": "Back"}


class Overlay(FakeOverlay):
    def __init__(self):
        super().__init__()
        self.rows, self.hints = [], []

    def lesson(self, *a, buttons=(), **k):
        super().lesson(*a, **k)
        self.rows.append(buttons)
        self.hints.append(k.get("hint", ""))


class Voice:
    def __init__(self, talking=False):
        self.heard, self.is_talking = [], talking

    say = again = lambda self, t: self.heard.append(t)

    def stop(self):
        pass

    def ready(self):
        return True

    def talking(self):
        return self.is_talking


class Buttons:
    def hit(self, point):
        return ""


def give(llm, does, screens, starter=None, goal="change my wallpaper", first=None, voice=None, kept=None):
    screens, over = list(screens), Overlay()
    t = Teacher(over, lambda: screens.pop(0) if len(screens) > 1 else screens[0], hands=FakeHands(*does), eyes=FakeEyes(),
                opener=lambda n: 0, sleep=lambda s: None, voice=voice, buttons=Buttons(), lessons=kept)
    t._loaded = lambda lesson: t.read_screen()
    how = t.run(starter["goal"] if starter else goal, first or Snapshot(items=[], window="Desktop"), llm, (900, 300), FakeBar(),
                starter=starter)
    return how, over


def click(n, say):
    return {"do": "click", "n": n, "say": say}


def test_which_buttons_a_step_has():
    how, over = give(FakeLLM(*NO_AI), ["done"] * 4, [screen(s) for s in (ACCESS, TEXT, DRAG, APPLY)] + [screen()], WORDS, voice=Voice())
    assert how == "done" and over.rows == [("again", "lost", "wrong")] + [("again", "lost", "back", "wrong")] * 3
    how, over = give(FakeLLM(*NO_AI), ["done"] * 4, [screen(s) for s in (ACCESS, TEXT, DRAG, APPLY)] + [screen()], WORDS)
    assert "again" not in over.rows[0]                           # no voice on this computer


def test_hearing_it_again_changes_nothing_else():
    v = Voice()
    how, over = give(FakeLLM(*NO_AI), ["again"] + ["done"] * 4, [screen(s) for s in (ACCESS, TEXT, DRAG, APPLY)] + [screen()],
                     WORDS, voice=v)
    assert how == "done" and v.heard[:3] == [ACCESS["say"], ACCESS["say"], TEXT["say"]] and len(over.notes()) == 4
    loud = Voice(talking=True)                                   # pressed while it talks: be quiet
    give(FakeLLM(*NO_AI), ["again", "esc"], [screen(ACCESS)], WORDS, voice=loud)
    assert loud.heard == [ACCESS["say"]]


def test_i_dont_see_it_says_where_to_look():
    here = screen(ACCESS)
    how, over = give(FakeLLM(*NO_AI), ["lost"] + ["done"] * 4,
                     [here, here] + [screen(s) for s in (TEXT, DRAG, APPLY)] + [screen()], WORDS)
    assert how == "done" and over.notes()[:2] == [ACCESS["say"]] * 2
    assert over.hints[1] == "It's near the top left, inside the bright circle."


def test_still_not_seeing_it_goes_to_the_ai():
    here = snap("Colors", "Background")
    llm = FakeLLM(click(2, "Click Background"), click(1, "Click Colors instead"), {"do": "done", "say": "There."})
    how, over = give(llm, ["lost", "lost", "done"], [here, here, snap("Done now")], first=here)
    assert how == "done" and over.notes() == ["Click Background"] * 2 + ["Click Colors instead"]
    assert "They can't find that on their screen" in llm.asked[1]


def test_still_not_seeing_it_with_no_ai_is_said_in_words():
    here = screen(ACCESS)
    how, over = give(FakeLLM(*NO_AI), ["lost", "lost"] + ["done"] * 4,
                     [here, here, here] + [screen(s) for s in (TEXT, DRAG, APPLY)] + [screen()], WORDS)
    assert how == "done" and over.log[-1] == ("finish", WORDS["end"]) and over.notes()[:3] == [ACCESS["say"]] * 3
    assert [e[1] is not None for e in over.log if e[0] == "lesson"][:3] == [True, True, False]


FOLDER = BY_GOAL["make a new folder"]


def in_files(*steps):
    return screen(*steps, window="Home - File Explorer")


def test_not_seeing_something_that_had_no_circle_gets_more_words_and_no_ai():
    _, where, new, menu, name = FOLDER["steps"]
    how, over = give(FakeLLM(*NO_AI), ["lost", "done", "done", "done", "keys"],
                     [in_files(), in_files(), in_files(new), screen(menu), screen(), screen()], FOLDER)
    assert how == "done" and over.notes() == [where["say"], where["say"], new["say"], menu["say"], name["say"]]
    assert over.hints[1] == where["look"]


def test_after_the_ai_has_helped_the_known_steps_go_on():
    """2026-12-30, live: the AI pointed at Documents, then called the lesson done with the folder still to make."""
    _, where, new, menu, name = FOLDER["steps"]
    llm = FakeLLM(click(1, "Click Work"), {"do": "done", "say": "All done!"})
    work = in_files({"kind": "TreeItem", "name": "Work"})
    how, over = give(llm, ["lost", "lost", "done", "done", "done", "keys"],
                     [in_files(), in_files(), work, in_files(new), screen(menu), screen(), screen()], FOLDER)
    assert how == "done" and over.log[-1] == ("finish", FOLDER["end"]) and len(llm.asked) == 1
    assert over.notes()[2:] == ["Click Work", new["say"], menu["say"], name["say"]]


def test_thats_not_right_is_never_suggested_again():
    here = snap("Colors", "Background")
    llm = FakeLLM(click(2, "Click Background"), click(1, "Click Colors"), {"do": "done", "say": "There."})
    how, over = give(llm, ["wrong", "done"], [here, snap("Done now")], first=here)
    assert how == "done" and over.notes() == ["Click Background", "Click Colors"]
    assert "Background" in llm.asked[0] and "Button: Background" not in llm.asked[1].split("On screen:")[1]
    assert "They say that isn't what they need" in llm.asked[1]


def test_nobody_is_sent_to_restore_everything():
    """2026-12-30, live: after "That's not right" the AI said to click Restore all items, which brings back every deleted
    file there is."""
    f = BY_GOAL["get back something I deleted"]
    names = [{"kind": "Button", "name": n} for n in ("Restore all items", "Empty Recycle Bin", "Sort")]
    llm = FakeLLM(click(1, "Click Sort"), {"do": "done", "say": "There."})
    how, over = give(llm, ["wrong", "done"], [screen(*names, window="Recycle Bin - File Explorer"), screen()], f)
    assert how == "done" and over.notes()[1] == "Click Sort"
    assert not any("Restore all" in a or "Empty Recycle" in a for a in llm.asked)


def test_thats_not_right_with_no_ai_says_so_plainly():
    how, over = give(FakeLLM(*NO_AI), ["wrong", "done"], [screen(ACCESS)], WORDS)
    assert how == "failed" and over.notes()[-1].startswith("That's the only way I know by myself.")


def test_a_way_they_turned_down_is_not_kept_for_next_time(tmp_path):
    kept, here = Lessons(tmp_path), snap("Colors", "Background")
    llm = FakeLLM(click(2, "Click Background"), click(1, "Click Colors"), {"do": "done", "say": "There."})
    give(llm, ["wrong", "done"], [here, snap("Done now")], first=here, kept=kept)
    assert kept.all() == []


def test_go_back_shows_the_way_back_and_then_the_step_before():
    """Accessibility, then Text size, then back: the window's own back arrow, Text size again, and on to the end."""
    page = screen(DRAG, BACK)
    how, over = give(FakeLLM(*NO_AI), ["done", "done", "back", "done", "done", "done", "done"],
                     [screen(ACCESS), screen(TEXT), page, page, screen(TEXT), screen(DRAG), screen(APPLY), screen()], WORDS)
    assert how == "done" and over.log[-1] == ("finish", WORDS["end"])
    assert over.notes() == [ACCESS["say"], TEXT["say"], DRAG["say"], "Click the back arrow, near the top left", TEXT["say"],
                            DRAG["say"], APPLY["say"]]
    numbers = [e[3] for e in over.log if e[0] == "lesson"]
    assert numbers == ["Step 1", "Step 2", "Step 3", "Step 2", "Step 2", "Step 3", "Step 4"]


def test_go_back_when_the_step_before_is_still_on_the_screen():
    both = screen(ACCESS, TEXT)
    how, over = give(FakeLLM(*NO_AI), ["done", "back"] + ["done"] * 4,
                     [screen(ACCESS), both, both, screen(TEXT), screen(DRAG), screen(APPLY), screen()], WORDS)
    assert how == "done" and over.notes()[:4] == [ACCESS["say"], TEXT["say"], ACCESS["say"], TEXT["say"]]


def test_go_back_in_a_lesson_from_the_ai():
    one, two = snap("Colors", "Background"), snap("Browse photos", "Picture")
    llm = FakeLLM(click(2, "Click Background"), click(1, "Click Browse photos"), {"do": "done", "say": "There."})
    how, over = give(llm, ["done", "back", "done"], [two, one, snap("Done now")], first=one)
    assert how == "done" and over.notes() == ["Click Background", "Click Browse photos", "Click Background"]
    assert "They went back to the step before." in llm.asked[2]


def test_stuck_offers_another_way_and_the_last_step_again():
    one, two = snap("Colors", "Background"), snap("Empty page")
    llm = FakeLLM(click(2, "Click Background"), {"do": "stuck", "say": "I'm lost."}, click(1, "Click Empty page"),
                  {"do": "done", "say": "There."})
    how, over = give(llm, ["done", "retry", "done"], [two, two, snap("Done now")], first=one)
    assert how == "done" and over.rows[1] == ("retry", "back") and "try a different way" in llm.asked[2]
    llm = FakeLLM(click(2, "Click Background"), {"do": "stuck", "say": "I'm lost."}, {"do": "done", "say": "There."})
    how, over = give(llm, ["done", "back", "done"], [two, one, snap("Done now")], first=one)
    assert how == "done" and over.notes() == ["Click Background", "I'm lost.", "Click Background"]


def test_another_way_is_not_offered_for_ever():
    here, stuck = snap("Colors", "Background"), {"do": "stuck", "say": "I'm lost."}
    llm = FakeLLM(click(2, "Click Background"), *[stuck] * 9)
    how, over = give(llm, ["done"] + ["retry"] * 9, [snap("Empty page")], first=here)
    assert how == "stuck" and over.rows.count(("retry", "back")) == 3 and over.rows[-1] == ()


# ---------------------------------------------------------------- the buttons themselves
def shown(at=(100, 200), which=("again", "lost", "back", "wrong"), scale=1.0):
    b = NoteButtons()
    b._want = (at, which, scale)
    return b


def test_a_click_finds_its_button():
    b, (boxes, (w, h)) = shown(), layout(("again", "lost", "back", "wrong"), 1.0)
    for name, (l, t, r, bottom) in boxes.items():
        assert b.hit((100 + (l + r) // 2, 200 + (t + bottom) // 2)) == name
    gap = boxes["lost"][2] + 2
    assert b.hit((100 + gap, 220)) == "lost"                     # between two: the nearest, never "not that one"
    assert b.hit((99, 220)) == b.hit((100 + w, 220)) == b.hit((120, 199)) == b.hit((120, 200 + h)) == ""
    b.hide()
    assert b.hit((120, 220)) == ""


def test_without_a_window_there_are_no_buttons():
    b = NoteButtons()
    b._ask((0, 0), ("lost",), 1.0)
    assert b.hit((10, 10)) == "" and b.window is None


@pytest.mark.parametrize("scale", [1.0, 1.75])
def test_they_are_drawn_and_light_up(scale):
    which = for_step(first=False, voice=True)
    plain, lit = draw(which, scale), draw(which, scale, "back")
    assert plain.size == lit.size == layout(which, scale)[1] and plain.tobytes() != lit.tobytes()
    assert for_step(first=True, voice=False) == ["lost", "wrong"] and set(which) < set(SAYS)


def test_a_press_is_told_apart_from_a_click_on_the_page():
    import threading
    samples = [Sample((0, 0)), Sample((120, 220), left=True), Sample((120, 220))]
    h = Hands(sampler=lambda: lambda: samples.pop(0) if len(samples) > 1 else samples[0])
    h.over = shown().hit
    assert h.wait("click", (500, 500, 600, 540), threading.Event(), 5) == "again"
    samples[:] = [Sample((0, 0)), Sample((550, 520), left=True), Sample((550, 520))]
    assert h.wait("click", (500, 500, 600, 540), threading.Event(), 5) == "done"


@pytest.mark.parametrize("scale", [1.0, 1.75])
@pytest.mark.parametrize("rect", [(100, 100, 200, 130), (1700, 1000, 1900, 1040), (800, 400, 900, 430), None])
def test_the_row_sits_under_its_note_on_the_screen(rect, scale):
    s = (0, 0, 1920, 1080)
    which = for_step(first=False, voice=True)
    last = lesson_frames.step_scenes((900, 300), rect, "Click Accessibility, on the left", "Step 2", "", "Esc stops", s, scale,
                                     buttons=which)[-1]
    names, (x, y), size = last.buttons
    w, h = layout(which, scale)[1]
    assert names == tuple(which) and size == scale and 0 <= x and x + w <= 1920 and 0 <= y and y + h <= 1080
    if rect:                                                     # and never over the thing they're to click
        assert x + w < rect[0] or x > rect[2] or y > rect[3] or y + h < rect[1]


def test_the_dimmed_screen_is_never_quite_covered():
    """Windows would take it for a film and turn "Do not disturb" on."""
    s = (0, 0, 1920, 1080)
    last = lesson_frames.step_scenes((900, 300), (100, 100, 200, 130), "Click it", "Step 1", "", "Esc stops", s)[-1]
    whole = lesson_frames.monitor_all((150, 115)) or s
    assert last.region[3] < min(whole[3], s[3]) and last.region[3] >= min(whole[3], s[3]) - 2


@pytest.mark.parametrize("rect, where", [((0, 0, 20, 20), "near the top left"), ((950, 1000, 960, 1010), "near the bottom"),
                                         ((1800, 500, 1810, 510), "near the right"), ((950, 530, 960, 540), "in the middle")])
def test_where_to_look(rect, where):
    assert corner(rect, (0, 0, 1920, 1080)) == where
