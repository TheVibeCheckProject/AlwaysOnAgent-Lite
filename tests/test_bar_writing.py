"""From the bar, 2026-12-29: "type a 200 word story" typed those words, "type my name" typed "my name", "close the
notepad" only pointed at its X, and "open antigravity in my taskbar" searched the web. Windows, keys, clipboard and AI
are fakes, and so are the person's details."""
import pytest

from core import apps, details, doer, places, windows, writing
from core.apps import App
from core.llm import LLMUnavailable
from core.screen_read import Item, Snapshot
from core.windows import Window
from test_doer import FakeLLM, fakes  # noqa: F401  (fakes is a fixture)
from test_doer_apps import ChoosingBar

PROFILE = {"full_name": "Ann Lee", "phone": "555 0100", "address": "1 Elm St", "city": "Leeds", "state": "", "zip": "LS1",
           "email": "ann@example.com"}
STORY = "Once upon a time.\n\nThe end."


@pytest.fixture(autouse=True)
def computer(monkeypatch):
    """What's installed, open, saved and in focus. "closes" is False for an app that asks about unsaved work."""
    state = {"open": [], "closed": [], "closes": True, "pasted": [], "asked": [],
             "focus": {"kind": "Edit", "name": "Message", "value": None, "text": None, "read_only": False, "password": False}}
    monkeypatch.setattr(apps, "installed", lambda refresh=False: [App("Notepad", "n"), App("Antigravity", "a"),
                                                                 App("Google Chrome", "c")])
    monkeypatch.setattr(windows, "open_now", lambda: list(state["open"]))
    monkeypatch.setattr(windows, "close", state["closed"].append)
    monkeypatch.setattr(windows, "still_there", lambda hwnd: not state["closes"])
    monkeypatch.setattr(details, "load_config", lambda: {"profile": dict(PROFILE)})
    monkeypatch.setattr(details, "_facts", lambda: [])
    monkeypatch.setattr(details.profile_questions, "add", lambda label, q, key: state["asked"].append(key))
    monkeypatch.setattr(doer, "_focused", lambda: state["focus"])
    monkeypatch.setattr(doer.clipboard, "paste", lambda text, press, landed: state["pasted"].append(text) or True)
    return state


def _steps(text):
    return doer.parse_steps(places.tidy(text), resolve_part=lambda p: pytest.fail(f"the AI was asked about {p!r}"))


def _run(text, fakes, snap=None, llm=None, bar=None):  # noqa: F811
    return doer.run(_steps(text), snap or Snapshot(), llm or FakeLLM(STORY), fakes["overlay"], bar or fakes["bar"], (0, 0))


# ---------------- writing ----------------

@pytest.mark.parametrize("text, about, more", [
    ("open notepad and type a 200 word story", "a 200 word story", {"app": "Notepad", "new": "yes"}),
    ("type into this notepad a 200 word story", "a 200 word story", {"app": "Notepad"}),
    ("write me a poem about salt and pepper", "a poem about salt and pepper", {}),
    ("write a story about a dog, a cat and a mouse in notepad", "a story about a dog, a cat and a mouse", {"app": "Notepad"}),
    ("can you write a thank you email to my boss", "a thank you email to my boss", {}),
    ("write a message to my landlord about the leak", "a message to my landlord about the leak", {}),
    # 2026-12-29, filming the tutorial: these were typed word for word
    ("write a short thank-you note to my neighbor for feeding my cat", "a short thank-you note to my neighbor for feeding my cat", {}),
    ("write a short thank you to my neighbor", "a short thank you to my neighbor", {}),
    ("write a thank you note", "a thank you note", {}),
    ("write a birthday card for my sister in notepad", "a birthday card for my sister", {"app": "Notepad"}),
    ("write a note to my landlord about the leak", "a note to my landlord about the leak", {}),
])
def test_something_to_write_goes_to_the_ai(text, about, more):
    assert _steps(text) == [{"kind": "write", "about": about, **more}]


@pytest.mark.parametrize("text, said", [
    ("type hello", "hello"), ("type salt and pepper", "salt and pepper"), ("type 12 Elm St, Leeds", "12 Elm St, Leeds"),
    ("type a quick brown fox", "a quick brown fox"), ("type my name is Sam", "my name is Sam"), ("type in hello", "hello"),
    ("type the words a 200 word story", "a 200 word story"), ('type "a short story"', '"a short story"'),
])
def test_words_to_type_stay_as_they_are(text, said):
    assert _steps(text) == [{"kind": "type", "text": said}]


@pytest.mark.parametrize("text", ["write a note to call mum", "write a quick note about the meeting", "write a note saying hi to my boss",
                                  "write a note to my list: eggs"])
def test_their_own_notes_are_still_notes(text):
    assert _steps(text)[0]["kind"] == "note"


def test_when_the_ai_reads_write_me_a_as_typing_its_put_right():
    typed = {"kind": "type", "text": "a little something for the raffle"}
    assert writing.not_word_for_word("Please write a little something for the raffle.", typed) == {
        "kind": "write", "about": "a little something for the raffle"}
    for text, action in (("type a little something for the raffle", typed), ("write hello here", {"kind": "type", "text": "hello"}),
                         ("open it", {"kind": "open", "target": "it"}), ("where is it", None)):
        assert writing.not_word_for_word(text, action) == action


def test_the_story_is_pasted_where_the_cursor_is(computer, fakes):  # noqa: F811
    assert _run("write a 200 word story", fakes) == ("Wrote a 200 word story", True)
    assert computer["pasted"] == [STORY] and fakes["auto"].keys == []
    assert ("Writing a 200 word story", "busy") in fakes["bar"].lines


def test_with_nowhere_to_type_it_goes_in_a_new_note(monkeypatch, computer, fakes):  # noqa: F811
    computer["focus"] = {**computer["focus"], "kind": "Button"}
    notes = []
    monkeypatch.setattr(doer, "_do_note", lambda text, app, *a: notes.append((text, app)) or "Wrote it in a new Notepad tab")
    assert _run("write a 200 word story", fakes)[1] and _run("open notepad and write a story about cats", fakes)[1]
    assert notes == [(STORY, "Notepad")] * 2 and computer["pasted"] == []


def test_never_into_a_password_box(computer, fakes):  # noqa: F811
    computer["focus"] = {**computer["focus"], "password": True}
    message, ok = _run("write a short poem", fakes)
    assert not ok and "password" in message and computer["pasted"] == []


def test_when_the_ai_is_busy_nothing_is_touched(monkeypatch, computer, fakes):  # noqa: F811
    monkeypatch.setattr(writing, "compose", lambda about, llm: (_ for _ in ()).throw(LLMUnavailable("busy", "It's busy.")))
    assert _run("open notepad and write a story about cats", fakes) == ("It's busy.", False)
    assert fakes["auto"].events == []


def test_the_ai_never_sees_their_details():
    llm = FakeLLM("**Dear Sam**,\nI\u2019m late \u2014 sorry.\n[My name], [my phone number], [my shoe size]")
    assert writing.compose("an email to Sam", llm) == "Dear Sam,\nI'm late - sorry.\nAnn Lee, 555 0100, [my shoe size]"
    assert not any(v and v in llm.asked[0] for v in PROFILE.values())


# ---------------- their own details ----------------

@pytest.mark.parametrize("text, keys", [
    ("my name address and phone number", ["full_name", "address", "phone"]),
    ("my name, address and phone number", ["full_name", "address", "phone"]),
    ("in my first name and my email address", ["first_name", "email"]), ("my number", ["phone"]),
    ("my name is Sam", None), ("name", None), ("my dog", None), ("my address book", None), ("my password", None),
])
def test_which_details_are_meant(text, keys):
    assert details.named(text) == keys


@pytest.mark.parametrize("text", ["type in my name address and phone number", "type my name, address and phone number",
                                  "put my name, address and phone number in the box"])
def test_details_are_typed_where_the_cursor_is(text, computer, fakes):  # noqa: F811
    assert _run(text, fakes) == ("Typed your name, address, phone number", True)
    assert fakes["auto"].keys == ["Ann Lee, 1 Elm St, Leeds, LS1, 555 0100"]


def test_on_a_page_each_has_its_own_line(computer, fakes):  # noqa: F811
    computer["focus"] = {**computer["focus"], "kind": "Document"}
    assert _run("type my name and phone number", fakes)[1]
    assert computer["pasted"] == ["Ann Lee\n555 0100"]


def test_in_a_form_each_goes_in_its_own_box(monkeypatch, fakes):  # noqa: F811
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer, "_profile", lambda: dict(PROFILE))
    snap = Snapshot(items=[Item(n=i, kind="Edit", name=name, rect=(100, 50 * i, 400, 50 * i + 30))
                           for i, name in enumerate(("Full name", "Email", "Street address", "City", "Phone"), 1)])
    message, ok = _run("type my name, address and phone number", fakes, snap)
    typed = [k for k in fakes["auto"].keys if not k.startswith("{")]
    assert ok and typed == ["Ann Lee", "1 Elm St", "Leeds", "555 0100"], message          # not the email: they didn't ask


def test_a_detail_nobody_gave_is_asked_for_and_nothing_is_typed(monkeypatch, computer, fakes):  # noqa: F811
    message, ok = _run("type my name and date of birth", fakes)
    assert not ok and message.startswith("I don't know your date of birth yet") and computer["asked"] == ["dob"]
    assert fakes["auto"].keys == []
    # Told in the chat instead: that counts too, but only when it's theirs
    monkeypatch.setattr(details, "load_config", lambda: {})
    monkeypatch.setattr(details, "_facts", lambda: ["User's mum's phone number is 555 0199", "User's phone number is 555 0123."])
    assert details.values(["phone", "email"]) == ({"phone": "555 0123"}, ["email"])


def test_details_stay_out_of_the_log(monkeypatch, computer, fakes, caplog):  # noqa: F811
    monkeypatch.setattr(doer, "_do_details", lambda *a: 1 / 0)
    assert not _run("type my phone number", fakes)[1]
    assert "555" not in caplog.text


def test_where_to_type_is_not_typed(fakes):  # noqa: F811
    assert _steps("type in the box, hey how are you") == [{"kind": "type", "text": "hey how are you", "field": "the box"}]
    assert _run("type in the box, hey how are you", fakes) == ("Typed it", True)
    assert fakes["auto"].keys == ["hey how are you"]
    assert _steps("type hello in the search box") == [{"kind": "type_in", "text": "hello", "field": "the search box"}]
    assert [s["kind"] for s in _steps("type my name in the name box and my email in the email box")] == ["type_in"] * 2


# ---------------- closing, and what's on the taskbar ----------------

def test_close_the_notepad(computer, fakes):  # noqa: F811
    computer["open"] = [Window(7, "notes.txt - Notepad", "notepad")]
    assert _run("close the notepad", fakes) == ("Closed Notepad", True) and computer["closed"] == [7]
    computer["closes"] = False
    message, ok = _run("close the notepad", fakes)
    assert not ok and "still open" in message
    computer["open"] = []
    assert _run("close the notepad", fakes) == ("Notepad isn't open.", False) and computer["closed"] == [7, 7]


def test_it_asks_before_closing_what_may_not_be_meant(computer, fakes):  # noqa: F811
    computer["open"] = [Window(1, "a - Notepad", "notepad"), Window(2, "b - Notepad", "notepad"),
                        Window(3, "News - Google Chrome", "chrome"), Window(4, "app - Antigravity IDE", "antigravity ide")]
    for text, pick, closed in [("close notepad", 1, [2]), ("close notepad", None, []), ("close chrome", 1, []),
                               ("close chrome", 0, [3]), ("close antigravity", 1, []), ("close antigravity", 0, [4])]:
        computer["closed"].clear()
        bar = ChoosingBar(pick)
        _run(text, fakes, bar=bar)
        assert computer["closed"] == closed and len(bar.asked) == 1, text


@pytest.mark.parametrize("text", ["close everything", "close all windows", "close this tab", "close the pop-up", "close lite",
                                  "close the menu", "close my account", "close the ad"])
def test_what_is_never_closed(text):
    assert doer._parse_close(text) is None


def test_open_what_is_on_the_taskbar(monkeypatch, computer, fakes):  # noqa: F811
    computer["open"] = [Window(4, "app - Antigravity IDE - ui.png", "antigravity ide")]
    front = []
    monkeypatch.setattr(doer, "_bring_to_front", lambda hwnd: front.append(hwnd) or True)
    assert _run("open antigravity in my taskbar", fakes) == ("Here's Antigravity IDE", True) and front == [4]
