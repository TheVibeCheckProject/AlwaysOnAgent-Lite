"""Lessons kept for next time (core/my_lessons.py) and the plane button (core/plane_button.py). The screen, the AI and
the mouse are faked; the button's window is never made."""
import pytest

from core import neon_bar, plane_button
from core.llm import LLMUnavailable
from core.my_lessons import Lessons, app_of, target
from core.teach import Teacher
from test_teach import FakeBar, FakeEyes, FakeHands, FakeLLM, FakeOverlay, snap

ASK = "change my wallpaper"
HOME, PERS, END = snap("System", "Personalization"), snap("Colors", "Background"), snap("Browse photos", "Picture")


@pytest.fixture
def kept(tmp_path):
    return Lessons(tmp_path / "lessons")


def give(kept, llm, hands, *screens, first=HOME, goal=ASK, opener=lambda n: 7):
    screens, over, bar = list(screens), FakeOverlay(), FakeBar()
    t = Teacher(over, lambda: screens.pop(0) if len(screens) > 1 else screens[0], hands=hands, eyes=FakeEyes(), opener=opener,
                sleep=lambda s: None, lessons=kept)
    return t.run(goal, first, llm, (900, 300), bar), over, bar


def click(n, say):
    return {"do": "click", "n": n, "say": say}


def learn(kept):
    llm = FakeLLM(click(2, "Click Personalization"), click(2, "Click Background"), {"do": "done", "say": "Pick one!"})
    assert give(kept, llm, FakeHands("done", "done"), PERS, END)[0] == "done"


def test_the_same_question_again_needs_the_ai_only_at_the_end(kept):
    learn(kept)
    llm = FakeLLM({"do": "done", "say": "There you are."})
    how, over, bar = give(kept, llm, FakeHands("done", "done"), PERS, END, goal="Change my  wallpaper?")
    assert how == "done" and len(llm.asked) == 1                    # 1 request, not 3
    assert over.notes() == ["Click Personalization", "Click Background"]
    assert over.log[-1] == ("finish", "There you are.")              # said about the screen as it is, not repeated
    assert bar.said[0][0] == "We've done this one before" and kept.all()[0]["uses"] == 2


def test_it_works_with_the_ai_out_of_reach(kept):
    learn(kept)
    how, over, _ = give(kept, FakeLLM(LLMUnavailable("quota", "busy")), FakeHands("done", "done"), PERS, END)
    assert how == "done" and over.log[-1] == ("finish", "That was the last step.")


def test_another_question_is_worked_out_fresh(kept):
    learn(kept)
    llm = FakeLLM({"do": "stuck", "say": "No idea."})
    give(kept, llm, FakeHands(), PERS, goal="change my wallpaper back")
    assert len(llm.asked) == 1 and kept.find("change my screen saver") is None


def test_the_ai_carries_on_when_something_has_moved_and_the_new_way_is_kept(kept):
    learn(kept)
    new = snap("Colors", "Desktop background")
    llm = FakeLLM(click(2, "Click Desktop background"), {"do": "done", "say": "There."})
    how, over, _ = give(kept, llm, FakeHands("done", "done"), new, new, new, END)
    assert how == "done" and over.notes() == ["Click Personalization", "Click Desktop background"]
    assert [s["name"] for s in kept.find(ASK)["steps"]] == ["Personalization", "Desktop background"]


def test_a_lesson_that_keeps_going_wrong_is_dropped(kept):
    learn(kept)
    for left in (1, 0):
        give(kept, FakeLLM({"do": "stuck", "say": "Lost."}), FakeHands("done"), snap("Something else"))
        assert len(kept.all()) == left


def test_only_clean_lessons_are_kept(kept):
    llm = FakeLLM(click(1, "Click System"), click(2, "Click Background"), {"do": "done", "say": "There."})
    give(kept, llm, FakeHands("elsewhere", "done"), PERS, END)       # they went another way
    assert kept.all() == []
    give(kept, FakeLLM(click(1, "Click System")), FakeHands("esc"), PERS)                        # and stopped half way
    give(kept, FakeLLM({"do": "answer", "say": "Paris."}), FakeHands("done"), PERS)
    assert kept.all() == []


def test_a_password_is_never_kept(kept):
    step = {"do": "type", "say": "Type your password here.", "kind": "Edit", "name": "Password", "app": "x"}
    assert not kept.went_well("sign in", [step]) and not kept.went_well("sign in", [{**step, "name": "Box"}])
    assert not kept.went_well("open settings", [{"do": "open", "say": "Settings"}])                # nothing was shown


def test_the_thing_must_be_certain():
    step = {"do": "click", "say": "Click New", "kind": "Button", "name": "New", "app": "file explorer"}
    there = snap("New", "Sort", window="Holiday - File Explorer")
    assert target(step, there).name == "New" and app_of("Work - File Explorer") == "file explorer"
    assert target(step, snap("New", window="Letter - Word")) is None                               # another app's New
    assert target(step, snap("New", "New", window="Holiday - File Explorer")) is None              # which one?
    there.items[0].off = True
    assert target(step, there) is None                                                             # greyed out
    zoom = {"do": "click", "say": "", "kind": "Button", "name": "Zoom: 125%", "app": ""}
    assert target(zoom, snap("Zoom: 150%")).name == "Zoom: 150%"


def test_last_time_s_way_never_switches_something_off_either(kept):
    kept.went_well("connect to the wifi", [{"do": "click", "say": "Click Wi-Fi", "kind": "Button", "name": "Wi-Fi", "app": ""}])
    on = snap("Wi-Fi", "Other")
    on.items[0].value = "on"                                         # it was off then
    llm = FakeLLM({"do": "done", "say": "You're connected."})
    how, over, _ = give(kept, llm, FakeHands(), on, first=on, goal="connect to the wifi")
    assert over.notes() == [] and how == "done"


def test_scrolling_is_passed_over_when_the_thing_shows(kept):
    steps = [{"do": "scroll", "say": "Scroll down"}, {"do": "click", "say": "Click Background", "kind": "Button",
                                                     "name": "Background", "app": "settings"}]
    kept.went_well(ASK, steps)
    done = {"do": "done", "say": "There."}
    assert give(kept, FakeLLM(done), FakeHands("done"), END, first=PERS)[1].notes() == ["Click Background"]
    assert give(kept, FakeLLM(done), FakeHands("keys", "done"), PERS, END)[1].notes() == ["Scroll down", "Click Background"]


def test_damaged_files_are_passed_over_and_names_are_the_most_used(kept):
    learn(kept)
    step = [{"do": "press", "say": "Press Enter"}]
    for _ in range(3):
        kept.went_well("print this", step)
    (kept.folder / "bad.json").write_text("{", encoding="utf-8")
    assert kept.names() == ["print this", ASK]
    assert not kept.forget("../config") and kept.forget(kept.find("print this")["id"]) and kept.names() == [ASK]


# ---------------------------------------------------------------- the button

def test_the_button_stays_on_the_screen():
    assert plane_button.inside((5000, -40), (0, 0, 1920, 1080), 86) == (1834, 0)
    assert plane_button.inside((300, 400), (0, 0, 1920, 1080), 86) == (300, 400)


def test_a_small_wobble_is_still_a_click_and_a_drag_moves_it():
    b = plane_button.PlaneButton(lambda: None, lambda: False, at=(100, 100))
    b._u32, b._drag_px = type("U", (), {"SetWindowPos": lambda *a: None})(), 6
    b._press = (110, 110, 100, 100)
    b._drag((114, 108))
    assert not b._dragged and b.at == (100, 100)
    b._drag((210, 160))
    assert b._dragged and b.at == (200, 150)


def test_the_button_draws_at_every_scale():
    for scale in (1.0, 1.5, 2.0):
        assert plane_button.draw(scale).size == plane_button.draw(scale, True).size


# ---------------------------------------------------------------- the lessons as buttons under the bar

def test_a_lesson_s_button_asks_its_question():
    asked = []
    bar = neon_bar.NeonBar(lambda text, at: None, lambda: True, lambda: None, suggest=lambda: ["How do I print this?"])
    bar.scale, bar.visible = 1.0, True
    bar.width, bar.launch_at = 400, None
    bar.text = bar.msg = ""
    bar.busy, bar.offers = False, ["How do I print this?"]
    bar._chip_boxes = [(50, 120, 250, 150)]
    bar._submit = lambda: asked.append(bar.text)
    bar._wndproc(0, neon_bar.WM_LBUTTONDOWN, 0, (130 << 16) | 100)
    assert asked == ["How do I print this?"]
    bar.text = "how"
    assert not bar._offering()                                       # typing puts them away
