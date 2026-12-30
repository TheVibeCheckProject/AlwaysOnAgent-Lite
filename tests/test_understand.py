"""An order is done, a question is taught, "where is" is pointed at; and what the words come to has to be real.
No network and nothing on the computer is touched."""
import json

import pytest

from core import commands, doer, folders, understand
from core.apps import App
from core.my_lessons import Lessons
from core.starter_lessons import Starters

STARTERS = Starters(suits=lambda: True)
HERE = [App("Notepad", "n"), App("Calculator", "c"), App("Google Chrome", "g"), App("Paint", "p")]


class AI:
    """Says what it's told to, and keeps what it was asked."""
    def __init__(self, reply=None):
        self.reply, self.asked = reply, []

    def has_any_key(self):
        return True

    def complete(self, messages, **_):
        self.asked.append(messages[-1]["content"])
        if self.reply is None:
            raise RuntimeError("no network")
        return {"content": self.reply if isinstance(self.reply, str) else json.dumps(self.reply)}, "fake"


@pytest.fixture(autouse=True)
def _these_apps(monkeypatch):
    monkeypatch.setattr(understand.apps, "installed", lambda refresh=False: HERE)


def meant(text, ai=None, tmp=None):
    return understand.understand(text, ai, STARTERS, Lessons(tmp or STARTERS.folder / "none"))


# ---------------- the words alone ----------------

@pytest.mark.parametrize("said, step", [
    ("open a notepad", {"kind": "open", "target": "a notepad"}),                   # the owner's words, 2026-12-30
    ("create a folder", {"kind": "make_folder", "name": "", "in": ""}),
    ("go to the desktop", {"kind": "place", "place": "desktop"}),
    ("create a folder called Recipes", {"kind": "make_folder", "name": "Recipes", "in": ""}),
    ("Could you make me a new folder named Taxes in my Documents please?", {"kind": "make_folder", "name": "Taxes", "in": "documents"}),
    ("go to wikipedia please", {"kind": "goto", "target": "wikipedia"}),
    ("mute", {"kind": "command", "command": "mute"}), ("turn it down", {"kind": "command", "command": "volume down"}),
    ("can you scroll down for me", {"kind": "command", "command": "scroll down"}), ("Copy this.", {"kind": "command", "command": "copy"}),
])
def test_plain_orders_need_no_ai(said, step):
    ai = AI()
    got = meant(said, ai)
    assert (got.want, got.steps, ai.asked) == ("do", [step], [])
    assert all(map(understand.real, got.steps))


@pytest.mark.parametrize("told, asks", [
    ("create a folder", "how do I create a folder"), ("copy this", "show me how to copy this"), ("print this", "help me print this"),
    ("open notepad", "how do I open notepad"), ("mute the sound", "teach me to mute the sound")])
def test_telling_and_asking_how_are_different(told, asks):
    assert meant(told).want == "do" and meant(asks).want == "teach"


def test_words_they_want_typed_are_left_as_they_are():
    assert meant("type see you later please").steps == [{"kind": "type", "text": "see you later please"}]
    assert understand.plain("write call me please") == "write call me please"


# ---------------- what isn't real goes to the AI ----------------

@pytest.mark.parametrize("said", ["open the writing pad", "calc", "go to the online encyclopedia", "launch my sums thing"])
def test_an_app_or_site_nobody_has_is_never_the_answer(said):
    ai = AI({"want": "do", "steps": [{"kind": "open", "target": "Notepad"}], "goal": ""})
    assert meant(said, ai).steps == [{"kind": "open", "target": "Notepad"}] and len(ai.asked) == 1


def test_any_wording_can_reach_anything_on_the_list():
    for c in commands.COMMANDS:
        ai = AI({"want": "do", "steps": [{"kind": "command", "command": c.key}]})
        assert meant("do that thing with the whatsit", ai).steps == [{"kind": "command", "command": c.key}]
        assert f'"{c.key}"' in ai.asked[0]


def test_an_order_nothing_can_do_is_shown_instead():
    got = meant("get rid of the weather thing by the clock", AI({"want": "teach", "steps": [], "goal": "hide the weather on the taskbar"}))
    assert (got.want, got.goal, got.starter) == ("teach", "hide the weather on the taskbar", None)


def test_the_ai_lands_on_a_lesson_lite_already_has():
    got = meant("my telly picture behind everything is boring", AI({"want": "teach", "goal": "change my wallpaper"}))
    assert got.starter and got.starter["goal"] == "change my wallpaper"


# ---------------- what the AI can never do ----------------

@pytest.mark.parametrize("step", [
    {"kind": "delete", "what": "everything"}, {"kind": "command", "command": "format"}, {"kind": "place", "place": "shutdown"},
    {"kind": "press", "key": "f4"}, {"kind": "click", "what": ""}, {"kind": "type_in", "text": "x"}, {"kind": "goto"}, "open", None, {}])
def test_only_what_is_on_the_list(step):
    assert understand.checked(step) is None
    assert meant("zzz qqq", AI({"want": "do", "steps": [step]})).want == "where"
    assert meant("zzz qqq", AI({"want": "do", "steps": [{"kind": "command", "command": "copy"}, step]})).want == "where"    # all or none


def test_an_address_the_ai_made_up_is_looked_up_by_name():
    bad = {"kind": "goto", "target": "https://www.my-bank-login.com/x"}
    assert understand.checked(bad, "go to my bank") == {"kind": "goto", "target": "my-bank-login"}
    assert understand.checked({"kind": "goto", "target": "bbc.co.uk"}, "take me to bbc.co.uk")["target"] == "bbc.co.uk"


@pytest.mark.parametrize("said", ["fill the form and submit it", "type my password in the password box", "whats my passcode"])
def test_passwords_and_submitting_never_reach_the_ai(said):
    ai = AI({"want": "do", "steps": [{"kind": "fill_form"}]})
    meant(said, ai)
    assert ai.asked == []


@pytest.mark.parametrize("said", ["where is scripts on this page?", "Where's the print button", "how do i find the printer icon"])
def test_where_is_never_becomes_an_action(said):
    ai = AI({"want": "do", "steps": [{"kind": "click", "what": "scripts"}]})
    assert meant(said, ai).want == "where" and ai.asked == []


def test_looking_for_something_only_ever_shows_it():
    ai = AI({"want": "do", "steps": [{"kind": "click", "what": "the cart"}]})
    assert meant("show me the thing with my shopping", ai).want == "where"
    ai = AI({"want": "do", "steps": [{"kind": "place", "place": "pictures"}]})
    assert meant("show me the snaps from my camera", ai).steps == [{"kind": "place", "place": "pictures"}]


@pytest.mark.parametrize("reply", [None, "", "I think they want a folder", "{}", "[]", '{"want": "do"}', '{"want": "do", "steps": 5}', '{"want": 7}'])
def test_a_useless_answer_is_no_answer(reply):
    assert meant("zzz qqq", AI(reply)).want == "where"


def test_a_fenced_answer_is_read():
    assert meant("zzz qqq", AI('```json\n{"want": "do", "steps": [{"kind": "check_form"}]}\n```')).steps == [{"kind": "check_form"}]


def test_with_no_ai_a_lesson_is_the_next_best_thing():
    assert meant("make some new folders", AI(None)).starter["goal"] == "make a new folder"


# ---------------- small commands ----------------

class Keys(list):
    copied = 1


def test_copying_nothing_says_so(monkeypatch):
    pressed, count = Keys(), [5]
    monkeypatch.setattr(commands, "clipboard_count", lambda: count[0])
    monkeypatch.setattr(commands, "_sleep", lambda s: None)
    monkeypatch.setattr(commands, "_press", lambda k: (pressed.append(k), count.__setitem__(0, count[0] + pressed.copied)))
    front = {"process": "notepad.exe", "hwnd": 1}
    assert commands.run("copy", front, set()).startswith("Copied") and pressed == ["{Ctrl}c"]
    pressed.copied = 0
    assert commands.run("copy", front, set()).startswith("I couldn't copy anything")


def test_every_key_is_one_windows_has():
    """{PgDn} and {Backspace} weren't (2026-12-30, live): "scroll down" was understood, and then nothing could press it."""
    import re
    import uiautomation
    from core import places
    known = {k.upper() for k in uiautomation.uiautomation.SpecialKeyNames}
    used = [c.keys for c in commands.COMMANDS] + list(doer.KEYS.values()) + [p.how[5:] for p in places.PLACES if p.how.startswith("keys:")]
    names = {n for keys in used for n in re.findall(r"\{(\w{2,})\}", keys)} | {"PRINTSCREEN"}
    assert {n for n in names if n.upper() not in known} == set() and len(names) > 15


def test_browser_things_need_a_browser_and_command_windows_are_left_alone(monkeypatch):
    pressed = []
    monkeypatch.setattr(commands, "_press", pressed.append)
    assert commands.run("new tab", {"process": "notepad.exe"}, set()).startswith("I couldn't")
    assert commands.run("undo", {"process": "cmd.exe"}, {"cmd.exe"}).startswith("I couldn't") and pressed == []
    assert commands.run("new tab", {"process": "chrome.exe"}, set()) == "Here's a new tab" and pressed == ["{Ctrl}t"]


class Speakers:
    def __init__(self, level, muted=False):
        self.level, self.muted = level, muted

    def GetScalar(self): return self.level
    def SetScalar(self, v, _): self.level = v
    def GetMute(self): return self.muted
    def SetMute(self, v, _): self.muted = v


def test_the_volume_says_where_it_is(monkeypatch):
    s = Speakers(0.5, muted=True)
    monkeypatch.setattr(commands, "_speakers", lambda: s)
    assert commands.run("volume up", {}, set()) == "Louder. The volume's at 60%" and not s.muted
    s.level = 1.0
    assert commands.run("volume up", {}, set()) == "That's as loud as it goes"
    commands.run("mute", {}, set()); assert s.muted
    commands.run("mute", {}, set()); assert s.muted                    # said twice, it stays off
    commands.run("unmute", {}, set()); assert not s.muted


# ---------------- folders ----------------

@pytest.fixture
def desk(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(folders.files, "_folder_path", lambda key: str(tmp_path))
    monkeypatch.setattr(folders, "_show", shown.append)
    return tmp_path, shown


def test_a_folder_is_made_and_shown(desk):
    where, shown = desk
    said, made = folders.make({"name": "Recipes", "in": ""}, {})
    assert made and said == 'Made a folder called "Recipes" on your desktop' and (where / "Recipes").is_dir() and shown == [str(where / "Recipes")]
    (where / "Recipes" / "soup.txt").write_text("leeks")
    said, made = folders.make({"name": "recipes", "in": ""}, {})
    assert not made and "already have" in said and (where / "Recipes" / "soup.txt").read_text() == "leeks"
    assert [folders.make({"name": ""}, {})[1] for _ in range(2)] == [True, True] and (where / "New folder (2)").is_dir()


@pytest.mark.parametrize("name, kept", [("Tax: 2026/27", "Tax 2026 27"), ('"Trip"', "Trip"), ("..\\..\\Windows", "Windows"), ("con", ""), ("  ", ""), ("a" * 300, "a" * 80)])
def test_a_folder_name_windows_takes(name, kept):
    assert folders.clean_name(name) == kept


@pytest.mark.parametrize("said", ["make a folder and put my photos in it", "create a folder for each of my trips then sort them", "make a file", "open the folder"])
def test_more_than_a_folder_is_left_to_the_ai(said):
    assert folders.parse(said) is None


def test_the_doer_does_both(desk, monkeypatch):
    monkeypatch.setattr(doer, "_front_window", lambda: {"hwnd": 1, "process": "chrome.exe", "pid": 1})
    pressed = []
    monkeypatch.setattr(commands, "_press", pressed.append)
    assert doer.do({"kind": "make_folder", "name": "A", "in": "documents"}, None, None, None, None, (0, 0)) == 'Made a folder called "A" in Documents'
    assert doer.do({"kind": "command", "command": "refresh"}, None, None, None, None, (0, 0)) == "Loading it again" and pressed == ["{F5}"]


# ---------------- reminders, looking up, answers ----------------

@pytest.fixture
def memory(monkeypatch):
    kept = []

    class Memory:
        def add_reminder(self, message, trigger_at): kept.append(("reminder", message, trigger_at))
        def add_task(self, title): kept.append(("todo", title))
    monkeypatch.setattr("core.remind._memory", Memory)
    return kept


def test_a_reminder_with_no_time_is_a_to_do(memory):
    ai = AI()
    got = meant("remind me to buy milk", ai)
    assert got.steps == [{"kind": "todo", "text": "buy milk"}] and ai.asked == []
    assert doer.do(got.steps[0], None, None, None, None, (0, 0)) == "It's on your to-do list: Buy milk. For a reminder, say when"
    assert meant("add cat food to my to-do list").steps == [{"kind": "todo", "text": "cat food"}] and memory == [("todo", "Buy milk")]


def test_a_reminder_with_a_time_is_worked_out_by_the_ai(memory):
    import datetime
    at = (datetime.datetime.now() + datetime.timedelta(days=1)).replace(hour=10, minute=0)
    ai = AI({"want": "do", "steps": [{"kind": "reminder", "text": "call the dentist", "at": at.strftime("%Y-%m-%dT%H:%M")}]})
    got = meant("remind me to call the dentist tomorrow at 10", ai)
    assert "It is now " in ai.asked[0]
    assert doer.do(got.steps[0], None, None, None, None, (0, 0)) == "I'll remind you tomorrow at 10:00 AM: Call the dentist"
    assert memory[0][:2] == ("reminder", "Call the dentist") and abs(memory[0][2] - at.timestamp()) < 60
    assert understand.checked({"kind": "reminder", "text": "x", "at": ""}) == {"kind": "todo", "text": "x"}
    assert doer.do({"kind": "reminder", "text": "x", "at": "2001-01-01T10:00"}, None, None, None, None, (0, 0)).startswith("I couldn't")


def test_a_simple_question_gets_its_answer():
    assert list(meant("how many cups in a quart?", AI({"want": "answer", "goal": "Four cups make a quart."}))) == ["answer", "Four cups make a quart"]


def test_the_ai_is_asked_once_more_when_its_reply_is_no_use():
    class Second(AI):
        def complete(self, messages, **_):
            self.asked.append(messages)
            return {"content": "hmm" if len(self.asked) == 1 else '{"want": "do", "steps": [{"kind": "command", "command": "mute"}]}'}, "fake"
    ai = Second()
    assert meant("make it hush", ai).steps == [{"kind": "command", "command": "mute"}] and len(ai.asked) == 2
    assert meant("make it hush", AI('{"kind": "command", "command": "mute"} turn the sound off')).steps == [{"kind": "command", "command": "mute"}]


def test_a_program_is_not_a_website():
    assert meant("start notepad.exe").steps == [{"kind": "open", "target": "notepad.exe"}] and understand.real({"kind": "open", "target": "notepad.exe"})


# ---------------- long asks, and what the words can't settle ----------------

@pytest.mark.parametrize("said", [
    "I need to write a quick note, so could you launch that simple text editor that comes with Windows",
    "show me the steps you would take to put a new directory on my computer",
    "search for my tax papers"])
def test_a_pattern_never_settles_a_long_ask(said):
    ai = AI({"want": "do", "steps": [{"kind": "files", "what": "tax papers", "in": ""}]})
    assert meant(said, ai).by == "fake" and len(ai.asked) == 1


def test_long_words_to_type_stay_exactly_theirs():
    ai = AI()
    said = "the quick brown fox jumps over the lazy dog and then goes home for its tea"
    assert meant(f"type {said}", ai).steps == [{"kind": "type", "text": said}] and ai.asked == []


def test_a_question_the_ai_cant_answer_is_looked_up():
    got = meant("weather tomorrow?", AI({"want": "answer", "goal": "I cannot check live weather, but you can search for it."}))
    assert got.steps == [{"kind": "lookup", "text": "weather tomorrow"}]


def test_someone_who_cant_see_the_rest_is_scrolled_down():
    ai = AI({"want": "do", "steps": [{"kind": "command", "command": "scroll down"}]})
    assert meant("i cant see the rest of this", ai).steps == [{"kind": "command", "command": "scroll down"}]


def test_the_ai_hears_what_sort_of_window_it_is_and_no_more():
    ai = AI({"want": "do", "steps": [{"kind": "command", "command": "zoom in"}]})
    understand.understand("make it a bit bigger thanks", ai, STARTERS, Lessons(STARTERS.folder / "none"), "a web browser")
    assert "The window in front of them is a web browser." in ai.asked[0]


@pytest.mark.parametrize("said", ["Weather tomorrow?", "will i need an umbrella", "who won the game last night", "how much is a stamp", "what time does the post office open"])
def test_an_answer_that_could_be_made_up_is_never_given(said):
    ai = AI({"want": "answer", "goal": "Partly cloudy, with a high of 68."})
    got = meant(said, ai)
    assert got.want == "do" and got.steps[0]["kind"] == "lookup"


def test_asking_how_is_a_lesson_unless_it_isnt_about_the_computer():
    assert meant("how do you spell necessary", AI({"want": "answer", "goal": "N-e-c-e-s-s-a-r-y."})).want == "answer"
    got = meant("how do I put a border on this", AI({"want": "do", "steps": [{"kind": "click", "what": "Borders"}]}))
    assert (got.want, got.goal) == ("teach", "put a border on this")
    ai = AI()
    assert meant("how do I make a new folder", ai).starter and ai.asked == []


def test_a_different_ask_is_not_a_slip_of_the_finger():
    from core import places
    assert places.parse("Delete old file.") is None and places.parse("open the dekstop") == {"kind": "place", "place": "desktop"}


@pytest.mark.parametrize("said, kinds", [("go to wikipedia and scroll down", ["goto", "command"]), ("select all then copy", ["command", "command"]),
                                         ("make a folder called Trip and open notepad", ["make_folder", "open"]), ("type salt and pepper", ["type"])])
def test_small_things_work_in_a_chain(said, kinds):
    ai = AI()
    assert [s["kind"] for s in meant(said, ai).steps] == kinds and ai.asked == []


@pytest.mark.parametrize("said", ["Can you teech me how to prnt this file?", "pls tach me how to copy", "show me the steps for prnting"])
def test_asking_how_with_mistakes_is_still_asking_how(said):
    ai = AI({"want": "do", "steps": [{"kind": "command", "command": "print"}]})
    assert meant(said, ai).want == "teach"


def test_phones_type_other_dashes_and_quotes():
    assert meant("Write a thank\u2011you note to my doctor.").steps[0]["kind"] == "write"
    assert meant("Open the calculator, will ya?").steps == [{"kind": "open", "target": "the calculator"}]


def test_what_day_it_is_needs_no_looking_up():
    assert meant("Which weekday are we on right now?", AI({"want": "answer", "goal": "It's Wednesday."})).want == "answer"
    assert meant("what time does the bank open", AI({"want": "answer", "goal": "At nine."})).want == "do"


@pytest.mark.parametrize("said, has", [("can you tell me the time", "M"), ("what time is it?", "M"), ("can you tell me what day it is?", "day, "), ("what's the date today", "day, "), ("what day is it", "day, ")])
def test_the_time_and_day_come_from_the_computers_clock(said, has):
    ai = AI()
    got = meant(said, ai)
    assert got.want == "answer" and got.text.startswith("It's ") and has in got.text and ai.asked == []


def test_other_times_are_not_the_clock():
    for said in ("what time does the bank open", "what day is easter", "what time is the game", "time"):
        assert understand.clock(said) == "" or said == "time"
    assert meant("tell me a fact", AI({"want": "answer", "goal": "It was 6:41\u202fAM"})).text == "It was 6:41 AM"


# ---------------- telling them how it went ----------------

@pytest.mark.parametrize("steps, message, ok, gone, noted", [
    ([{"kind": "reminder", "text": "x"}], "I'll remind you tomorrow", True, True, True),          # nothing on the screen says so
    ([{"kind": "command", "command": "copy"}], "Copied", True, True, True),
    ([{"kind": "check_form"}], "Checked the form", True, True, True),
    ([{"kind": "command", "command": "scroll down"}], "Scrolled down", True, True, False),        # they can see it did
    ([{"kind": "open", "target": "Notepad"}], "Opened Notepad", True, True, False),
    ([{"kind": "open", "target": "Notepad"}], "I couldn't open that", False, True, True),         # a failure is always told
    ([{"kind": "goto", "target": "my bank"}], "Looked up my bank. " + doer.PICK_ONE, True, True, True),
    ([{"kind": "reminder", "text": "x"}], "Okay, I left it.", False, False, False)])              # the bar is still up, and says it
def test_what_happened_is_said_where_they_can_see_it(monkeypatch, steps, message, ok, gone, noted):
    from core.point_me_ui import PointMeUI
    ui, said, notes = PointMeUI.__new__(PointMeUI), [], []
    ui.bar = type("Bar", (), {"status": lambda self, m, k="": said.append((m, k))})()
    ui.teacher = type("Teacher", (), {"show": lambda self, rect, m, at, seconds: notes.append((m, seconds))})()
    monkeypatch.setattr(doer, "_handed_back", gone)
    ui._say(steps, message, ok, (0, 0))
    assert said == [(message, "" if ok else "bad")] and [n[0] for n in notes] == ([message] if noted else [])
    assert all(2 < s < 12 for _, s in notes)
