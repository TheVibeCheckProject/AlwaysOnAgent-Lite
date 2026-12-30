"""The lessons Lite comes with (core/starter_lessons.py, core/starters/). The screen, the AI and the mouse are faked; the
buttons' names were read off Windows 11's own Settings."""
import dataclasses
import itertools
import json

import pytest

from core import point_me_ui, teach
from core.llm import LLMUnavailable
from core.my_lessons import Lessons, target
from core.understand import understand
from core.screen_read import Item, Snapshot
from core.starter_lessons import Starters, whole
from core.teach import SAY_MAX, Teacher
from test_teach import FakeBar, FakeEyes, FakeHands, FakeLLM, FakeOverlay

STARTERS = Starters(suits=lambda: True)
BY_GOAL = {f["goal"]: f for f in STARTERS.all()}

ASKED = {'make the words bigger': ['The text is too small',
                           'make the words bigger',
                           'how do I make the text bigger?',
                           'the letters are too small to read',
                           "I can't read the text",
                           'help me make the font larger',
                           'make text bigger on my computer',
                           'how do i increase the font size'],
 'make everything on the screen bigger': ['Everything is tiny',
                                          'make everything bigger',
                                          'everything on the screen is too small',
                                          'how do I make my icons bigger'],
 'make the mouse arrow bigger': ['I keep losing my mouse',
                                 'make the mouse pointer bigger',
                                 'my cursor is too small',
                                 "I can't see my mouse arrow",
                                 'how do I make the cursor larger'],
 'make the screen brighter or darker': ['My screen is too dark',
                                        'how do I turn up the brightness',
                                        'make the screen brighter',
                                        'the screen is too bright',
                                        'my screen is dim'],
 'get the sound back': ["I can't hear anything",
                        "there's no sound",
                        "my sound isn't working",
                        'how do I turn up the volume',
                        'no sound',
                        'the volume is too low'],
 'make the screen easier on my eyes at night': ['The screen is too harsh at night',
                                                'turn on night light',
                                                'my eyes hurt',
                                                'how do I turn on the night light'],
 'connect to the Wi-Fi': ['How do I get on the Wi-Fi?',
                          'connect to the wifi',
                          'help me connect to wi-fi',
                          'how do i join a wifi network'],
 'connect my Bluetooth headphones or speaker': ['Connect my headphones',
                                                'how do I pair my bluetooth speaker',
                                                'connect bluetooth headphones'],
 'add a printer': ['Set up my printer',
                   'how do I add a printer',
                   'connect my new printer',
                   'install a printer'],
 'change my wallpaper': ['Change my background',
                         'how do i change my wallpaper?',
                         'change my desktop background to a photo'],
 'change my lock screen picture': ['change the lock screen picture', 'how do I change my lock screen'],
 'fix the clock': ['My clock is wrong', 'the time is wrong', 'how do I change the time zone', 'set the clock'],
 'check for Windows updates': ['Is my computer up to date?',
                               'how do I update windows',
                               'check for updates',
                               'update my computer'],
 'check that virus protection is on': ['Do I have a virus checker?',
                                       'is my computer protected from viruses',
                                       'do I have antivirus'],
 "remove a program I don't use": ['Get rid of this program',
                                  'how do i uninstall a program',
                                  'remove an app',
                                  "how do I delete an app I don't use"],
 "print what's on the screen": ['Help me print this',
                                'how do I print a page?',
                                'I want to print this letter',
                                'print my email'],
 'save this as a PDF': ['save this as a pdf',
                        'how do I make a PDF',
                        'turn this page into a pdf',
                        'print to pdf'],
 'take a picture of the screen': ['How do I take a screenshot?',
                                  'how do I print screen'],
 'find something I downloaded': ['Where did my download go?',
                                 'how do I find my downloaded files',
                                 "I can't find what I downloaded",
                                 'where do my downloads go'],
 'make a new folder': [
                       'how do I make a new folder'],
 'rename a file': ['Change the name of this file',
                   'how do I rename a photo',
                   'rename this',
                   'change a file name'],
 'get back something I deleted': ['I deleted it by accident',
                                  'how do I get back a deleted file',
                                  'recover deleted photos',
                                  'I accidentally deleted a picture',
                                  'restore a deleted file'],
 'attach a photo to an email': ['How do I send a picture?',
                                'attach a photo to an email',
                                'how do I put a picture in an email',
                                'how do I attach a file',
                                'email a photo'],
 'copy and paste': ['How do I copy this?',
                    'how do I copy and paste',
                    "I don't know how to copy and paste",
                    'paste this somewhere else',
                    'copy text from one place to another'],
 'keep a program at the bottom of the screen': ['Keep this at the bottom',
                                                'pin this to the taskbar',
                                                'how do I add a program to the taskbar',
                                                'put this app on the taskbar'],
 'make a web page bigger': ['This website is too small',
                            'the words on this website are too small',
                            'how do I make a web page larger'],
 'get back a tab I closed': ['I closed my page',
                             'how do I reopen a tab',
                             'I closed a tab by accident',
                             'get back the tab I closed'],
 'save a favorite website': ['Save this site',
                             'bookmark this page',
                             'how do I add a website to my favorites',
                             'how do I bookmark a website'],
 'stop websites sending me messages': ['These messages keep popping up',
                                       'how do I turn off website notifications',
                                       'stop chrome notifications',
                                       'stop pop-ups from websites',
                                       'popups keep coming up'],
 "close a program that's stuck": ["It's stuck and won't close",
                                  'my program is frozen',
                                  'this app is stuck',
                                  'how do I force close a program',
                                  "the window won't close",
                                  'the program is stuck']}

# Close, but something else: each of these goes on to the AI, or is simply done
NOT_THESE = ['I have a virus', 'do I have a virus', 'read this text to me', 'read the words', 'I need a new printer',
 'find my cursor', 'make the font big in this email', 'how do I scan for viruses', 'delete my application',
 'make a larger print of this photo', 'print larger', 'the writing is wrong', 'set the clock in the kitchen',
 'how do I use my headphones', 'see the text', 'find the text', 'fix the screen', 'my screen is broken',
 'where are my apps', 'make the the text bigger in Word', 'make the words smaller', 'the text is too big',
 'turn off night light', 'turn off the wifi', "where's the Wi-Fi?", 'where is the clock', 'what time is it',
 'open settings', 'show me the Bluetooth settings', 'disconnect my headphones', 'remove a printer',
 "my printer won't print", 'change my email background', 'set a timer', 'remind me to update my resume',
 'delete this photo', "what's this?", 'how do I make a pie', 'write a note about the time',
 'make the picture bigger', 'turn off the sound', 'mute the sound', 'how do I turn the volume down',
 'update my address', "what's my wifi password", 'is this a virus', 'remove the virus',
 'how do I change my name', 'close the program', 'find my mouse', 'find my headphones', 'set an alarm',
 'set the time for my meeting', "this app won't open", 'is this app safe', 'turn off windows updates',
 'stop windows updates', 'how do I change the sound', 'small claims court letters', 'read my screen',
 "what's a folder", 'open my folder', 'open my downloads', 'download chrome', 'how do I download a photo',
 'close this tab', 'close the page', 'how do I go back a page', 'change my name', 'print two copies',
 'print screen is broken', 'the picture on my screen', 'take this photo off my screen', 'delete this file',
 'how do I delete a photo permanently', 'send this to the printer', 'send a text message',
 'send an email to my son', 'write an email', 'save this', 'save this file', 'save this page',
 'my computer is frozen', "this app won't open", 'close the window', 'put the taskbar on the left',
 'hide the taskbar', 'stop this', 'stop printing', 'my messages', 'read my messages', 'copy this file to a usb',
 'make a copy of my key', 'favorite color', 'join a zoom meeting', 'make the web page smaller',
 "there's paper stuck in my printer", 'I closed my bank account', 'find a folder', 'rename my computer',
 'email my landlord', 'a photo of my dog', "what's a pdf", "what's a website", 'turn off notifications',
 'unpin this from the taskbar', "my email won't send", 'quit']


def asked(text, lessons):
    return understand(text, None, STARTERS, lessons).starter


@pytest.fixture
def none_kept(tmp_path):
    return Lessons(tmp_path / "lessons")


@pytest.mark.parametrize("goal, text", [(g, t) for g, texts in ASKED.items() for t in texts])
def test_everyday_ways_of_asking_find_the_lesson(goal, text, none_kept):
    found = asked(text, none_kept)
    assert found and found["goal"] == goal


# Told to, Lite does it. The lesson is for whoever asks how
TOLD = [("turn up the volume", "how do I turn up the volume"), ("print this", "how do I print this"), ("screenshot", "how do I take a screenshot"),
        ("create a folder", "how do I create a folder"), ("Make a folder for my photos", "show me how to make a folder"),
        ("make the page bigger", "help me make the page bigger")]


@pytest.mark.parametrize("told, asks", TOLD)
def test_told_is_done_and_asked_is_taught(told, asks, none_kept):
    assert understand(told, None, STARTERS, none_kept).want == "do"
    meant = understand(asks, None, STARTERS, none_kept)
    assert meant.want == "teach" and meant.starter


@pytest.mark.parametrize("text", NOT_THESE)
def test_anything_else_is_left_alone(text, none_kept):
    assert asked(text, none_kept) is None


@pytest.mark.parametrize("text, goal", [
    ("I deleted the new folder by accident", "get back something I deleted"),         # the owner's words, 2026-12-30
    ("I accidentally deleted my resume", "get back something I deleted"),
    ("i just deleted grandma's birthday pictures", "get back something I deleted"),
    ("how do ii make a new folder", "make a new folder"),                             # and their sticky key
    ("I deleted an email", None), ("I deleted my browser history", None), ("I deleted the app", None),
])
def test_what_people_name_in_their_own_way(text, goal, none_kept):
    found = asked(text, none_kept)
    assert (found and found["goal"]) == goal


def test_every_lesson_is_whole_and_asked_about_here():
    files = list(STARTERS.folder.glob("*.json"))
    assert len(files) == len(STARTERS.all()) == len(BY_GOAL) and set(ASKED) == set(BY_GOAL)
    for f in STARTERS.all():
        assert whole(f) and len(f["end"]) <= SAY_MAX and all(len(s["say"]) <= SAY_MAX for s in f["steps"])
        said = json.dumps(f).lower()
        assert "submit" not in said and "paper plane" not in said
        assert "password" not in said or "type your wi-fi password yourself" in said
    assert 1 <= len(STARTERS.names()) and all(asked(f"How do I {n}?", Lessons(STARTERS.folder / "none")) for n in STARTERS.names())


def test_none_on_a_computer_with_other_names_for_things():
    assert Starters(suits=lambda: False).all() == []


def test_a_damaged_file_is_passed_over(tmp_path):
    good = {"goal": "g", "end": "e", "ask": ["a"], "steps": [{"do": "open", "say": "Settings"}]}
    (tmp_path / "1.json").write_text("{", encoding="utf-8")
    (tmp_path / "2.json").write_text(json.dumps({**good, "steps": [{"do": "click", "say": "Click"}]}), encoding="utf-8")
    (tmp_path / "3.json").write_text(json.dumps(good), encoding="utf-8")
    assert [f["goal"] for f in Starters(tmp_path, suits=lambda: True).all()] == ["g"]


# ---------------------------------------------------------------- giving them
PAGE = itertools.count(1)


def screen(*steps, window="Settings"):
    """A screen with these steps' buttons on it. A switch that's needed is off."""
    items = [Item(s["kind"], s["name"], (100, 100 + 60 * i, 260, 140 + 60 * i), n=i + 1,
                  value="off" if s.get("switch") else "") for i, s in enumerate(steps)]
    # Something that tells one page from the next: "Text size" is a row on one and the slider on another
    items.append(Item("Button", "Page " + chr(64 + next(PAGE) % 26) * 3, (900, 100, 1000, 120), n=len(items) + 1))
    return Snapshot(items=items, window=window)


def give(starter, llm, hands, screens, kept=None, first=None):
    screens, over, bar = list(screens), FakeOverlay(), FakeBar()
    t = Teacher(over, lambda: screens.pop(0) if len(screens) > 1 else screens[0], hands=hands, eyes=FakeEyes(),
                opener=lambda n: 0, sleep=lambda s: None, lessons=kept)
    t._loaded = lambda lesson: t.read_screen()
    return t.run(starter["goal"], first or Snapshot(items=[], window="Desktop"), llm, (900, 300), bar, starter=starter), over, bar


NO_AI = [LLMUnavailable("key", "No API key is set up yet.")] * 40


@pytest.mark.parametrize("goal", sorted(BY_GOAL))
def test_each_goes_from_start_to_finish_without_the_ai(goal, none_kept):
    f, llm = BY_GOAL[goal], FakeLLM(*NO_AI)
    todo = [s for s in f["steps"] if s["do"] not in ("open", "scroll")]
    where = {"file explorer": "Work - File Explorer"}
    screens = [screen(s, window=where.get(s.get("app"), "Settings")) if s.get("name") else screen() for s in todo] + [screen()]
    first = screens.pop(0) if f["steps"][0]["do"] == "click" else None         # it starts where they are: in their email
    how, over, bar = give(f, llm, FakeHands(*["done"] * len(todo)), screens, none_kept, first)
    assert how == "done" and over.log[-1] == ("finish", f["end"]) and llm.asked == []
    assert over.notes() == [s["say"] for s in todo] and bar.said[0][0] == "I know this one"
    assert none_kept.all() == []                                 # Lite had it already: nothing new to keep


def test_copying_shows_nothing_and_that_is_fine(none_kept):
    still = screen()                                             # not one thing on it changes, from start to finish
    f, llm = BY_GOAL["copy and paste"], FakeLLM(*NO_AI)
    how, over, _ = give(f, llm, FakeHands("done", "keys", "done", "keys"), [still], none_kept)
    assert how == "done" and over.log[-1] == ("finish", f["end"]) and llm.asked == []
    assert over.keys == ["Ctrl", "V"]


def test_a_folder_they_already_have_open_is_the_one_they_mean(none_kept):
    f = BY_GOAL["rename a file"]
    here = screen(f["steps"][2], window="Holiday - File Explorer")
    opened, over, hands = [], FakeOverlay(), FakeHands("done", "done", "keys")
    screens = [here, screen(window="Holiday - File Explorer"), screen(window="Holiday - File Explorer")]
    t = Teacher(over, lambda: screens.pop(0) if len(screens) > 1 else screens[0], hands=hands, eyes=FakeEyes(),
                opener=lambda n: opened.append(n) or 0, sleep=lambda s: None, lessons=none_kept)
    assert t.run(f["goal"], here, FakeLLM(*NO_AI), (0, 0), FakeBar(), starter=f) == "done"
    assert opened == [] and over.notes() == [s["say"] for s in f["steps"][1:]]


@pytest.mark.parametrize("name", ["Downloads", "Recycle Bin"])
def test_the_folders_lessons_start_in_are_opened(name, monkeypatch):
    went = []
    monkeypatch.setattr(teach.places, "go", lambda place: went.append(place.key))
    monkeypatch.setattr(teach.doer, "_wait_for_window", lambda fits, **k: next(
        (w for w in ({"title": "Notepad", "hwnd": 1}, {"title": f"{name} - File Explorer", "hwnd": 2}) if fits(w)), None))
    assert teach.open_for_them(name) == 2 and went == [name.lower()]


WORDS = BY_GOAL["make the words bigger"]
OPEN, ACCESS, TEXT, DRAG, APPLY = WORDS["steps"]


def test_a_thing_to_choose_is_circled_as_an_example_but_any_click_will_do(none_kept):
    f = BY_GOAL["make a new folder"]
    where = f["steps"][1]
    here = screen(where, window="Home - File Explorer")
    how, over, _ = give(f, FakeLLM(*NO_AI), FakeHands("esc"), [here], none_kept)
    assert [e[1] is not None for e in over.log if e[0] == "lesson"] == [True]
    here = screen(window="Home - File Explorer")                 # someone has taken Documents off the list
    how, over, _ = give(f, FakeLLM(*NO_AI), FakeHands("esc"), [here], none_kept)
    assert [(e[1], e[2]) for e in over.log if e[0] == "lesson"] == [(None, where["say"])]


def test_what_is_already_right_is_skipped(none_kept):
    f = BY_GOAL["connect my Bluetooth headphones or speaker"]
    on = screen(f["steps"][2], f["steps"][3])
    on.items[0] = dataclasses.replace(on.items[0], value="on")   # Bluetooth is on: never have them switch it off
    how, over, _ = give(f, FakeLLM(*NO_AI), FakeHands(*["done"] * 4), [screen(f["steps"][1]), on, screen()], none_kept)
    assert how == "done" and not any("switch" in n for n in over.notes())


def test_with_no_ai_a_step_whose_button_is_not_there_is_said_in_words(none_kept):
    """And once they've got past it, the circles are back."""
    lost = screen({"kind": "Button", "name": "Something else"})
    how, over, _ = give(WORDS, FakeLLM(*NO_AI), FakeHands(*["done"] * 4),
                        [lost, lost, lost, screen(TEXT), screen(DRAG), screen(APPLY), screen()], none_kept)
    circled = [e[1] is not None for e in over.log if e[0] == "lesson"]
    assert how == "done" and over.notes() == [s["say"] for s in WORDS["steps"][1:]] and circled == [False, True, True, True]


def test_with_no_ai_it_does_not_repeat_itself_for_ever(none_kept):
    lost = screen({"kind": "Button", "name": "Something else"})
    how, over, _ = give(WORDS, FakeLLM(*NO_AI), FakeHands(*["done"] * 30), [lost], none_kept)
    assert how == "stuck" and len(over.notes()) <= 5


def test_the_ai_takes_over_when_there_is_one_and_that_way_is_kept(none_kept):
    other = screen({"kind": "Button", "name": "Bigger text"})
    llm = FakeLLM({"do": "click", "n": 1, "say": "Click Bigger text"}, {"do": "done", "say": "All bigger now."})
    how, over, _ = give(WORDS, llm, FakeHands("done"), [other, other, other, screen()], none_kept)
    assert how == "done" and over.log[-1] == ("finish", "All bigger now.")
    own = none_kept.find(WORDS["goal"])
    assert [s.get("name") for s in own["steps"]] == [None, "Bigger text"]
    assert asked("the text is too small", none_kept) is None or give(
        WORDS, FakeLLM({"do": "done", "say": "ok"}), FakeHands("done"), [other, screen()], none_kept)[2].said[0][0] \
        == "We've done this one before"                          # theirs comes first from now on


def test_the_bar_gives_them_with_no_key_and_offers_them(monkeypatch, none_kept):
    ui, went = point_me_ui.PointMeUI(), []
    ui.bar, ui.lessons, ui.starters = FakeBar(), none_kept, STARTERS
    monkeypatch.setattr(point_me_ui, "load_config", lambda: {})
    monkeypatch.setattr(point_me_ui.screen_read, "snapshot", lambda *a: screen())
    monkeypatch.setattr(ui.teacher, "run", lambda goal, *a, starter=None: went.append((goal, starter)) or "done")
    ui.ask("teh text is too small", (0, 0))
    assert went == [(WORDS["goal"], WORDS)] and ui.bar.said == []
    ui.ask("how do I print two copies?", (0, 0))                       # no lesson for it, and no key to ask the AI with
    assert len(went) == 1 and "free AI key" in ui.bar.said[-1][0]


def test_a_step_said_in_words_is_over_once_the_next_one_shows(none_kept):
    """The page it opens can have its name on it too: "Night light" is a row on one page and the title of the next."""
    f = BY_GOAL["make the screen easier on my eyes at night"]
    system, display, night, turn_on = f["steps"][1:]
    lost = screen({"kind": "Button", "name": "Something else"})
    how, over, _ = give(f, FakeLLM(*NO_AI), FakeHands(*["done"] * 4),
                        [screen(system), screen(display), lost, lost, lost, screen(night, turn_on), screen()], none_kept)
    assert how == "done" and over.notes() == [s["say"] for s in f["steps"][1:]]


def test_the_row_the_switch_and_the_arrow_of_the_same_name():
    step = next(s for s in BY_GOAL["make the screen easier on my eyes at night"]["steps"] if s.get("name") == "Night light")
    row, switch, arrow = (Item("Button", "Night light", r, value=v) for r, v in (
        ((611, 210, 1611, 280), ""), ((1494, 225, 1566, 265), "off"), ((1570, 229, 1602, 261), "")))
    other = Item("Button", "HDR", (611, 400, 1700, 480))
    assert target(step, Snapshot(items=[other, row, switch, arrow], window="Settings")) is row
    apart = dataclasses.replace(arrow, rect=(10, 10, 40, 40))
    assert target(step, Snapshot(items=[row, switch, apart], window="Settings")) is None         # not sure: don't point
