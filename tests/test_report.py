"""Tell the maker (core/report.py): what's in the report, and what's sent when they press Send. Nothing really goes out, and
no email program is opened."""
import io
import json
import urllib.error
from urllib.parse import parse_qs, unquote, urlparse

import pytest
from clients import local_client

from core import point_me_ui, report
from core.version import __version__
from server import security
from test_note_buttons import Buttons, Overlay, click
from test_starter_lessons import BY_GOAL, NO_AI, screen
from test_teach import FakeBar, FakeEyes, FakeHands, FakeLLM, snap
from core.teach import Teacher


@pytest.fixture(autouse=True)
def nothing_before():
    report.forget()
    yield
    report.forget()


def test_what_is_in_it():
    report.remember("print this for sam@example.com", 'step 2, "Call 555 123 4567 8"', "I'm lost.", "the AI")
    text = report.words()
    assert text.startswith("What happened, in my own words:\n\n") and f"Lite {__version__} on " in text
    assert "What I asked: print this for (an email address)" in text and "(a number)" in text
    assert "sam@" not in text and "555" not in text


def test_with_nothing_gone_wrong_it_is_only_their_words():
    assert "What I asked" not in report.words() and "Where it stopped" not in report.words()


def test_the_email_is_to_us_and_holds_every_word(monkeypatch):
    opened = []
    monkeypatch.setattr(report.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(report.webbrowser, "open", lambda to: opened.append(to) or True)
    text = "It's 100% stuck & I can't print?\n\nWhat I asked: print this"
    assert report.open_email(text)
    to = urlparse(opened[0])
    assert to.scheme == "mailto" and unquote(to.path) == "wecare@thevibecheckproject.com"
    assert parse_qs(to.query)["body"][0].replace("\r\n", "\n") == text
    assert not report.open_email("too long " * 400) and len(opened) == 1       # they're offered a copy of it instead


class Inbox:
    """Stands in for our inbox: what it was sent, and what it answers."""

    def __init__(self, monkeypatch, answer=b'{"received": true}'):
        self.got, self.answer = [], answer
        monkeypatch.setattr(report.urllib.request, "urlopen", self)

    def __call__(self, ask, timeout=None):
        self.got.append(ask)
        if isinstance(self.answer, Exception):
            raise self.answer
        return io.BytesIO(self.answer)


def test_only_the_words_in_the_box_are_sent(monkeypatch):
    inbox = Inbox(monkeypatch)
    assert report.send("  It circled the wrong thing.  ", "", "one-and-the-same") == ""
    [ask] = inbox.got
    assert json.loads(ask.data) == {"id": "one-and-the-same", "text": "It circled the wrong thing.", "reply": ""}
    assert ask.full_url == report.INBOX and ask.full_url.startswith("https://")
    assert {k.lower(): v for k, v in ask.headers.items()} == {
        "content-type": "application/json", "x-lite": "report", "user-agent": "AlwaysOnAgent-Lite"}


def test_an_answer_only_when_they_give_an_address(monkeypatch):
    inbox = Inbox(monkeypatch)
    assert report.send("Hello", "sam@example.com") == "" and json.loads(inbox.got[0].data)["reply"] == "sam@example.com"
    for bad in ("sam", "sam@home", "a@b.com, c@d.com", "a@b.com\nBcc: x@y.com"):
        assert "doesn't look right" in report.send("Hello", bad)
    assert "Write a few words" in report.send("  ") and "too long" in report.send("x" * 4001) and len(inbox.got) == 1


@pytest.mark.parametrize("answer, says", [
    (urllib.error.HTTPError("", 429, "", {}, None), "in an hour"),
    (urllib.error.HTTPError("", 500, "", {}, None), "still here"),
    (urllib.error.URLError("offline"), "still here"), (TimeoutError(), "still here"), (b"<html>", "still here"), (b"{}", "still here"),
])
def test_when_it_does_not_go_they_are_told(monkeypatch, answer, says):
    Inbox(monkeypatch, answer)
    assert says in report.send("Hello")


def test_no_email_program_is_said_not_hidden(monkeypatch):
    def none(_):
        raise OSError("nothing opens mailto")
    monkeypatch.setattr(report.os, "startfile", none, raising=False)
    monkeypatch.setattr(report.webbrowser, "open", lambda to: False)
    assert report.open_email("hello") is False


def give(llm, does, screens, tell, starter=None):
    screens, over = list(screens), Overlay()
    t = Teacher(over, lambda: screens.pop(0) if len(screens) > 1 else screens[0], hands=FakeHands(*does), eyes=FakeEyes(),
                opener=lambda n: 0, sleep=lambda s: None, buttons=Buttons(), trouble=report.remember, tell=tell)
    t._loaded = lambda lesson: t.read_screen()
    how = t.run(starter["goal"] if starter else "print this", screens[0], llm, (0, 0), FakeBar(), starter=starter)
    return how, over


def test_a_stuck_lesson_offers_it_and_the_report_says_where(monkeypatch):
    told = []
    llm = FakeLLM(click(2, "Click Background"), {"do": "stuck", "say": "I'm lost."})
    how, over = give(llm, ["done", "tell"], [snap("Colors", "Background"), snap("Empty page")], lambda: told.append(report.words()))
    assert how == "stuck" and over.rows[-1] == ("retry", "back", "tell") and over.log[-1] == ("clear",)
    assert "What I asked: print this" in told[0] and 'step 1, "Click Background"' in told[0] and "I'm lost." in told[0]
    assert "The steps came from: the AI" in told[0]


def test_what_they_turn_down_is_remembered_and_a_good_lesson_is_not():
    f = BY_GOAL["make the words bigger"]
    todo = f["steps"][1:]
    give(FakeLLM(*NO_AI), ["done"] * 4, [screen(s) for s in todo] + [screen()], None, f)
    assert "What I asked" not in report.words()
    give(FakeLLM(*NO_AI), ["wrong", "done"], [screen(todo[0])], None, f)
    assert "What I asked: make the words bigger" in report.words() and "Lite's own lesson" in report.words()


def test_the_page_gets_the_words_and_only_on_this_computer(monkeypatch):
    opened = []
    monkeypatch.setattr(report, "open_email", lambda text: opened.append(text) or True)
    client = local_client()
    got = client.get("/api/report").json()
    assert got["to"] == report.TO and got["text"] == report.words()
    assert client.post("/api/report/email", json={"text": "mine"}).json() == {"opened": True} and opened == ["mine"]
    monkeypatch.setattr(report, "send", lambda *a: opened.append(a) or "")
    assert client.post("/api/report", json={"text": "mine", "number": "n1"}).json() == {"sent": True, "problem": ""}
    assert opened[-1] == ("mine", "", "n1")
    monkeypatch.setattr(report, "send", lambda *a: "Try again.")
    assert client.post("/api/report", json={"text": "mine"}).json() == {"sent": False, "problem": "Try again."}
    assert {("GET", "/api/report"), ("POST", "/api/report"), ("POST", "/api/report/email")} <= security.LOCAL_ONLY


@pytest.mark.parametrize("text", ["tell the maker", "Tell the maker!", "report a problem", "I want to report a bug", "send feedback",
                                  "contact the developer", "how do I report a problem with Lite", "Lite isn't working"])
def test_asking_for_it_in_the_bar_opens_it(text, monkeypatch):
    ui, opened = point_me_ui.PointMeUI(), []
    ui.bar = FakeBar()
    ui.bar.hide = lambda: opened.append("bar away")
    ui.teacher.tell = lambda: opened.append("report")
    monkeypatch.setattr(ui, "_ask", lambda *a: opened.append("asked the AI"))
    ui.ask(text, (0, 0))
    assert opened == ["bar away", "report"]
    ui.teacher.tell = None
    ui.ask(text, (0, 0))
    assert "Settings" in ui.bar.said[-1][0]


@pytest.mark.parametrize("text", ["tell me a story", "email my son", "my printer isn't working", "write to my landlord", "find the report",
                                  "open the bug report", "send a message to the owner of the shop"])
def test_other_requests_are_not_reports(text):
    assert not point_me_ui._TELL.match(text)
