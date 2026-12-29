"""The doer as an assistant for someone at their computer: short chains, taking over, risky clicks left to the person,
typing only into text boxes. Mouse, keys, screen and AI are fakes (tests/test_doer.py's)."""
import pytest

from core import doer
from core.screen_read import Snapshot
from test_doer import FakeLLM, _fake_find, fakes  # noqa: F401  (fakes is a fixture)


def _focus(kind="Edit", value=None, read_only=False, password=False, name="Search"):
    return lambda: {"kind": kind, "name": name, "value": value, "read_only": read_only, "password": password}


@pytest.fixture
def at_a_text_box(monkeypatch):
    """The keyboard focus is an ordinary text box that shows whatever was typed last."""
    typed = {"value": None}
    monkeypatch.setattr(doer, "_focused", lambda: {"kind": "Edit", "name": "Search", "value": typed["value"],
                                                   "read_only": False, "password": False})
    return typed


# ---------------- understanding a short chain ----------------

@pytest.mark.parametrize("text, steps", [
    ("go to Amazon and search for headphones",
     [{"kind": "goto", "target": "Amazon"}, {"kind": "search", "text": "headphones"}]),
    ("type hello, then press enter", [{"kind": "type", "text": "hello"}, {"kind": "press", "key": "enter"}]),
    ("go to amazon.com and fill out the form", [{"kind": "goto", "target": "amazon.com"}, {"kind": "fill_form"}]),
    ("click Inbox then search for invoices",
     [{"kind": "click", "what": "Inbox"}, {"kind": "search", "text": "invoices"}]),
    # "and" inside one step stays in it
    ("type salt and pepper", [{"kind": "type", "text": "salt and pepper"}]),
    ("search for fish and chips", [{"kind": "search", "text": "fish and chips"}]),
    ("type 12 Elm St, Leeds", [{"kind": "type", "text": "12 Elm St, Leeds"}]),
    # Before: everything after "and" was dropped without a word
    ("go to Amazon and blorp the zibble",
     [{"kind": "goto", "target": "Amazon"}, {"kind": "unknown", "text": "blorp the zibble"}]),
])
def test_parse_steps(text, steps):
    assert doer.parse_steps(text) == steps


def test_where_is_is_not_an_action():
    assert doer.parse_steps("where is the clock") is None
    assert doer.parse_steps("") is None


def test_the_ai_fallback_settles_parts_the_words_dont():
    asked = []

    def resolve(part):
        asked.append(part)
        return {"kind": "search", "text": "red shoes"} if part == "do a search for red shoes" else None

    assert doer.parse_steps("go to Zappos and do a search for red shoes", resolve) == [
        {"kind": "goto", "target": "Zappos"}, {"kind": "search", "text": "red shoes"}]
    assert asked == ["do a search for red shoes"]
    # "find X" there is a where-is: circled, never guessed into a search
    assert doer.parse_steps("go to Zappos and find red shoes on this site", resolve)[1]["kind"] == "find"


# ---------------- running it ----------------

def test_a_chain_reads_the_screen_again_between_steps(monkeypatch, fakes, at_a_text_box):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: True)
    fresh = Snapshot(window="Amazon.com")
    reads = []
    seen_by_find = []

    def find(ask, snap, llm, **kw):
        seen_by_find.append(snap)
        at_a_text_box["value"] = "headphones"
        return _fake_find((100, 20, 600, 50), "Search Amazon")(ask, snap, llm)
    monkeypatch.setattr(doer.point_me, "find", find)

    message, ok = doer.run([{"kind": "goto", "target": "Amazon"}, {"kind": "search", "text": "headphones"}],
                           Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0),
                           read_screen=lambda: reads.append(1) or fresh)

    assert ok and message == "Went to Amazon. Searched for headphones."
    assert reads == [1] and seen_by_find == [fresh]          # step 2 looked at the page as it is now
    assert fakes["auto"].keys == ["{Ctrl}a", "headphones", "{Enter}"]
    assert ("Step 2 of 2", "busy") in fakes["bar"].lines


def test_a_failed_step_stops_the_chain_and_says_what_was_done(monkeypatch, fakes):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(doer.point_me, "find", _fake_find(None, "", found=False))
    message, ok = doer.run([{"kind": "goto", "target": "Amazon"}, {"kind": "search", "text": "x"},
                            {"kind": "press", "key": "enter"}],
                           Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0), read_screen=Snapshot)
    assert not ok and message == "Went to Amazon. Then I couldn't find a search box on your screen."
    assert "{Enter}" not in fakes["auto"].keys                                 # step 3 never ran


def test_more_than_three_steps_does_nothing(fakes):
    steps = doer.parse_steps("type a then press tab then type b then press enter")
    message, ok = doer.run(steps, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert not ok and "That's 4 steps" in message
    assert fakes["auto"].keys == []


def test_an_unknown_tail_is_said_not_dropped(monkeypatch, fakes):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: True)
    message, ok = doer.run(doer.parse_steps("go to Amazon and blorp the zibble"), Snapshot(), FakeLLM(),
                           fakes["overlay"], fakes["bar"], (0, 0), read_screen=Snapshot)
    assert message == ("Went to Amazon. Then I couldn't tell what \"blorp the zibble\" means, so I stopped there. "
                       "Ask for it on its own.")


# ---------------- the person stays in charge ----------------

def test_moving_the_mouse_between_steps_stops_it(monkeypatch, fakes):
    monkeypatch.setattr(doer.point_me, "find", _fake_find((100, 100, 200, 140), "Inbox"))
    monkeypatch.setattr(doer, "_cursor", lambda: (900, 700))          # they've moved it away from Inbox
    message, ok = doer.run([{"kind": "click", "what": "Inbox"}, {"kind": "press", "key": "enter"}],
                           Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0), read_screen=Snapshot)
    assert not ok and message == "Clicked Inbox. Then you moved the mouse, so I stopped and left the rest to you."
    assert "{Enter}" not in fakes["auto"].keys


def test_a_risky_click_is_circled_not_clicked(monkeypatch, fakes):
    monkeypatch.setattr(doer.point_me, "find", _fake_find((300, 400, 420, 440), "Place your order"))
    message, ok = doer.run([{"kind": "click", "what": "the yellow button"}], Snapshot(), FakeLLM(),
                           fakes["overlay"], fakes["bar"], (0, 0))
    assert not ok and message.startswith("\"Place your order\" looks like it sends, buys or deletes something")
    assert fakes["auto"].clicks == []
    assert fakes["overlay"].plays == [((0, 0), [(300, 400, 420, 440)])]    # shown where it is


@pytest.mark.parametrize("label", ["Send", "Delete", "Buy now", "Submit application", "Checkout",
                                   "Place your order", "Order now"])
def test_risky_words(label):
    assert doer.RISKY_CLICK.search(label)


@pytest.mark.parametrize("label", ["Print", "Inbox", "Sender", "Search", "Settings"])
def test_ordinary_words_are_clicked(label):
    assert not doer.RISKY_CLICK.search(label)


def test_typing_only_goes_into_a_text_box(monkeypatch, fakes):
    """Letters typed into a web page set off its shortcuts (Gmail: "#" deletes the email)."""
    monkeypatch.setattr(doer, "_focused", _focus(kind="Document", read_only=True))
    assert doer.do({"kind": "type", "text": "#"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"],
                   (0, 0)) == "Click in the box you want first. I only type into text boxes."
    assert fakes["auto"].keys == []


def test_an_editable_document_is_typed_into(monkeypatch, fakes):
    monkeypatch.setattr(doer, "_focused", _focus(kind="Document", read_only=False, value="Dear Sam"))
    assert doer.do({"kind": "type", "text": "Dear Sam"}, Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"],
                   (0, 0)) == "Typed it"


def test_never_types_into_a_password_box(monkeypatch, fakes):
    monkeypatch.setattr(doer, "_focused", _focus(password=True, name="Enter your password"))
    assert "never type passwords" in doer.do({"kind": "type", "text": "hunter2"}, Snapshot(), FakeLLM(),
                                             fakes["overlay"], fakes["bar"], (0, 0))
    assert fakes["auto"].keys == []
    monkeypatch.setattr(doer.point_me, "find", _fake_find((0, 0, 9, 9), "Password"))
    assert "never type passwords" in doer.do({"kind": "type_in", "text": "x", "field": "the password box"},
                                             Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert fakes["auto"].clicks == []                                       # not even clicked


def test_type_in_stops_when_the_click_didnt_land_in_a_box(monkeypatch, fakes):
    monkeypatch.setattr(doer.point_me, "find", _fake_find((50, 50, 300, 80), "Search"))
    monkeypatch.setattr(doer, "_focused", _focus(kind="Button"))
    message = doer.do({"kind": "type_in", "text": "hello", "field": "the search box"}, Snapshot(), FakeLLM(),
                      fakes["overlay"], fakes["bar"], (0, 0))
    assert message == "I clicked the search box, but it isn't a box I can type in, so I didn't type."
    assert fakes["auto"].keys == []


def test_typing_is_read_back(monkeypatch, fakes):
    monkeypatch.setattr(doer.point_me, "find", _fake_find((50, 50, 300, 80), "Search"))
    monkeypatch.setattr(doer, "_focused", _focus(value=""))                 # the box stayed empty
    message = doer.do({"kind": "type_in", "text": "hello", "field": "the search box"}, Snapshot(), FakeLLM(),
                      fakes["overlay"], fakes["bar"], (0, 0))
    assert message == "I typed it, but it doesn't show right in the search box. Have a look before going on."


def test_moving_the_mouse_stops_form_filling_and_says_what_got_done(monkeypatch, fakes):
    from core import profile_questions
    from core.screen_read import Item

    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer, "_profile", lambda: {"first_name": "Sam", "last_name": "Lee", "email": "s@x.io"})
    monkeypatch.setattr(profile_questions, "add", lambda *a, **k: None)
    snap = Snapshot(items=[Item("Edit", "First name", (100, 100, 400, 130)),
                           Item("Edit", "Last name", (100, 150, 400, 180)),
                           Item("Edit", "Email", (100, 200, 400, 230))])
    monkeypatch.setattr(doer, "_cursor", lambda: (5, 5))    # they grab the mouse while the first box is filled
    message = doer.do({"kind": "fill_form"}, snap, FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0))
    assert message.startswith("Filled in 1 field: first name")
    assert "You moved the mouse, so I stopped there" in message
    assert "Lee" not in fakes["auto"].keys and "s@x.io" not in fakes["auto"].keys


# ---------------- a "where is" is never turned into an action ----------------

@pytest.mark.parametrize("text", [
    "Where is scripts on this page?",          # 2026-11-16: became "search for scripts" and clicked Start
    "where's the print button",
    "Where does it say total",
    "find the word invoice",
    "show me the settings icon",
    "I can't find the cart",
])
def test_where_is_questions_never_become_actions(text):
    def would_guess_a_search(part):
        raise AssertionError(f"the AI fallback was asked about {part!r}")
    assert doer.parse_steps(text, resolve_part=would_guess_a_search) is None


def test_the_ai_fallback_refuses_where_is_too():
    from core import semantic

    class GuessesSearch:
        def complete(self, *a, **kw):
            raise AssertionError("asked the AI")
    assert semantic.parse_action("Where is scripts on this page", GuessesSearch(), embed_fn=lambda t: None) is None


def test_the_find_looks_for_the_word_not_the_word_plus_where():
    from core.point_me import extract_text_query
    assert extract_text_query("Where is scripts on this page?") == "scripts"
    assert extract_text_query("where is the save button in this window") == "save button"
    assert extract_text_query("where does it say total here") == "total"


def test_a_where_is_inside_a_chain_circles_it(monkeypatch, fakes):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: True)
    assert doer.parse_steps("go to Amazon and show me the cart") == [
        {"kind": "goto", "target": "Amazon"}, {"kind": "find", "what": "show me the cart"}]
    monkeypatch.setattr(doer.point_me, "find", _fake_find((800, 20, 860, 60), "Cart"))
    message, ok = doer.run(doer.parse_steps("go to Amazon and show me the cart"), Snapshot(), FakeLLM(),
                           fakes["overlay"], fakes["bar"], (0, 0), read_screen=Snapshot)
    assert ok and message == "Went to Amazon. There's Cart."
    assert fakes["auto"].clicks == []                                       # shown, not clicked


@pytest.mark.parametrize("ask, word", [
    ("show me the cart", "cart"),                       # 2026-11-16: went to the AI instead, which timed out
    ("go to amazon and show me the cart", "cart"),
    ("show me where the cart is", "cart"),
    ("locate the search bar", "search bar"),
    ("I cant find the save button", "save button"),
])
def test_show_me_looks_for_the_word_itself(ask, word):
    from core.point_me import extract_text_query
    assert extract_text_query(ask) == word


# ---------------- "search for X" means the page's search box (2026-11-16 live run) ----------------

from core.screen_read import Item  # noqa: E402

AMAZON = Snapshot(items=[Item("Edit", "Address and search bar", (300, 10, 1500, 40)),
                         Item("Edit", "Search Amazon", (400, 80, 1200, 120))], window="Amazon.com")


def test_the_one_box_named_search_is_used_without_asking(monkeypatch, fakes, at_a_text_box):
    def find(*a, **kw):
        raise AssertionError("no need to ask: one box says it's the search box")
    monkeypatch.setattr(doer.point_me, "find", find)
    at_a_text_box["value"] = "headphones"
    assert doer.do({"kind": "search", "text": "headphones"}, AMAZON, FakeLLM(), fakes["overlay"], fakes["bar"],
                   (0, 0)) == "Searched for headphones"
    assert fakes["auto"].clicks == [(800, 100)]                     # Amazon's box, not the address bar


def test_only_text_boxes_are_candidates_and_the_numbers_match(monkeypatch, fakes, at_a_text_box):
    """2026-11-16: "Picked [76]" clicked a bookmark. Two bugs: the list could offer links and bookmarks as "the search
    box", and after filtering the numbers shown no longer matched the positions looked up (off by one)."""
    page = Snapshot(items=[Item("Button", "Back", (0, 0, 9, 9), n=1),
                           Item("Edit", "Address and search bar", (300, 10, 1500, 40), n=2),
                           Item("Hyperlink", "Search tips bookmark", (300, 50, 400, 70), n=3),
                           Item("ComboBox", "Search in", (380, 80, 460, 120), n=4),
                           Item("Edit", "Search Amazon", (460, 80, 1200, 120), n=5)])
    shown = []

    class PicksSearchAmazon:
        gemini_key = ""

        def complete(self, messages, **kw):
            shown.append(messages[-1]["content"])
            return {"content": '{"n": [2]}'}, "m"                     # "2. Edit: Search Amazon", as shown
    at_a_text_box["value"] = "headphones"
    assert doer.do({"kind": "search", "text": "headphones"}, page, PicksSearchAmazon(), fakes["overlay"],
                   fakes["bar"], (0, 0)) == "Searched for headphones"
    assert "1. ComboBox: Search in\n2. Edit: Search Amazon" in shown[0]
    assert "bookmark" not in shown[0] and "Address" not in shown[0]
    assert fakes["auto"].clicks == [(830, 100)]                     # Search Amazon's centre, not its neighbour


def test_landing_in_the_address_bar_anyway_lets_go_and_looks_again(monkeypatch, fakes):
    """If a click still ends up in the address bar: Esc, nothing typed, and after "go to" one more look."""
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: True)

    def focused():                                  # the first click lands in the address bar, the next in the box
        in_box = len(fakes["auto"].clicks) > 1
        return {"kind": "Edit", "name": "Search Amazon" if in_box else "Address and search bar",
                "value": "headphones" if in_box else None, "text": None, "read_only": False, "password": False}
    monkeypatch.setattr(doer, "_focused", focused)
    reads = []
    message, ok = doer.run([{"kind": "goto", "target": "Amazon"}, {"kind": "search", "text": "headphones"}],
                           Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0),
                           read_screen=lambda: reads.append(1) or AMAZON)
    assert ok and message == "Went to Amazon. Searched for headphones."
    assert reads == [1, 1]                                     # between the steps, and the one more look
    assert fakes["auto"].keys == ["{Esc}", "{Ctrl}a", "headphones", "{Enter}"]   # nothing typed in the address bar
    assert ("It's still loading", "busy") in fakes["bar"].lines


def test_a_page_still_loading_gets_one_more_look(monkeypatch, fakes, at_a_text_box):
    monkeypatch.setattr(doer, "_find_browser", lambda: None)
    monkeypatch.setattr(doer.webbrowser, "open", lambda url: True)
    looks = iter([False, True])

    def find(ask, snap, llm, **kw):
        found = next(looks)
        at_a_text_box["value"] = "headphones"
        return _fake_find((400, 80, 1200, 120), "Search Amazon", found=found,
                          message="I couldn't find a search box on your screen.")(ask, snap, llm)
    monkeypatch.setattr(doer.point_me, "find", find)
    message, ok = doer.run([{"kind": "goto", "target": "Amazon"}, {"kind": "search", "text": "headphones"}],
                           Snapshot(), FakeLLM(), fakes["overlay"], fakes["bar"], (0, 0), read_screen=Snapshot)
    assert ok and message == "Went to Amazon. Searched for headphones."


def test_no_second_look_when_nothing_was_just_opened(monkeypatch, fakes):
    calls = []
    monkeypatch.setattr(doer.point_me, "find", lambda *a, **kw: calls.append(1) or _fake_find(
        None, "", found=False, message="I couldn't find Print on your screen.")(*a, **kw))
    message, ok = doer.run([{"kind": "click", "what": "Print"}], Snapshot(), FakeLLM(), fakes["overlay"],
                           fakes["bar"], (0, 0), read_screen=Snapshot)
    assert not ok and calls == [1]
