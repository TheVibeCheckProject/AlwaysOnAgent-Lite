"""Reading lessons aloud (core/voice.py). No sound is made: the voice and the player are faked."""
import threading

import pytest
from clients import local_client

import server.app as server_app
from core import lesson_frames, voice
from core.voice import SPEEDS, Voice, spoken
from server import security
from test_starter_lessons import BY_GOAL, NO_AI, screen
from test_teach import FakeBar, FakeEyes, FakeHands, FakeLLM, FakeOverlay
from core.teach import Teacher


class Player:
    """Remembers what was made and played, and can hold a voice back while something else happens."""

    def __init__(self):
        self.made, self.played, self.go = [], [], threading.Event()
        self.go.set()

    def make(self, text, name, speed):
        self.made.append((text, name, speed))
        self.go.wait(2)
        return text.encode()

    def play(self, sound):
        self.played.append(sound)


def finish(v):
    for t in threading.enumerate():
        if t.name == "voice":
            t.join(2)


@pytest.fixture
def aloud(monkeypatch):
    on = {"point_me": {"aloud": True, "voice": "Mark", "speed": "slow"}}
    monkeypatch.setattr(voice, "load_config", lambda: on)
    return on


def test_it_reads_only_when_asked_to(aloud):
    p = Player()
    v = Voice(p.make, p.play)
    v.say("Click Apply")
    finish(v)
    assert p.made == [("Click Apply", "Mark", SPEEDS["slow"])] and p.played == [b"Click Apply"]
    aloud["point_me"]["aloud"] = False
    v.say("Click Apply")
    aloud.pop("point_me")
    v.say("Click Apply")
    finish(v)
    assert len(p.made) == 1


def test_stopping_silences_it_even_before_it_starts(aloud):
    p = Player()
    v = Voice(p.make, p.play)
    p.go.clear()
    v.say("Click Apply")
    v.stop()                                                     # they clicked while the voice was still being made
    p.go.set()
    finish(v)
    assert p.played == []
    v.say("Click OK")
    finish(v)
    v.stop()
    v.stop()
    assert p.played == [b"Click OK", None]                       # stopped once: there was nothing left to stop


def test_a_broken_voice_never_breaks_a_lesson(aloud):
    def broken(*_):
        raise OSError("no speakers")
    v = Voice(broken, broken)
    v.say("Click Apply")
    finish(v)
    v.stop()


@pytest.mark.parametrize("text, said", [
    ("Hold Ctrl and press P", "Hold control and press P"),
    ("click there and press Ctrl+V.", "click there and press control V."),
    ("Connect to the Wi-Fi", "Connect to the wye-fye"),
    ("Settings > Backup", "Settings, then Backup"),
])
def test_keys_and_signs_are_said_as_people_say_them(text, said):
    assert spoken(text) == said


def test_a_lesson_says_each_step_and_goes_quiet_when_it_is_done():
    heard = []
    v = type("V", (), {"say": lambda self, t: heard.append(t), "stop": lambda self: heard.append("-"),
                        "ready": lambda self: True, "talking": lambda self: False})()
    f = BY_GOAL["make the words bigger"]
    todo = f["steps"][1:]
    screens, over = [screen(s) for s in todo] + [screen()], FakeOverlay()
    t = Teacher(over, lambda: screens.pop(0) if len(screens) > 1 else screens[0], hands=FakeHands(*["done"] * 4),
                eyes=FakeEyes(), opener=lambda n: 0, sleep=lambda s: None, voice=v)
    t._loaded = lambda lesson: t.read_screen()
    assert t.run(f["goal"], screen(), FakeLLM(*NO_AI), (0, 0), FakeBar(), starter=f) == "done"
    steps = [x for x in heard if x != "-"]
    assert steps == [s["say"] for s in todo] + [f["end"]]
    assert all(heard[heard.index(s) + 1] == "-" for s in steps[:-1])       # not talking over the next step


def test_the_last_words_stay_long_enough_to_read():
    short, long = (lesson_frames.FinishFrames((500, 500), say, (0, 0, 1920, 1080)).total for say in ("Done!", "word " * 22))
    assert short == lesson_frames.FINISH_S and long > 9


def test_the_page_can_ask_which_voices_there_are_and_hear_one(monkeypatch):
    read = []
    monkeypatch.setattr(voice, "names", lambda: ["David", "Zira"])
    monkeypatch.setattr(voice.VOICE, "read", lambda *a: read.append(a))
    client = local_client()
    monkeypatch.setattr(server_app, "plane_hook", None)
    assert client.get("/api/voice").json()["voices"] == []       # no lessons here, so nothing to read
    monkeypatch.setattr(server_app, "plane_hook", object())
    assert client.get("/api/voice").json() == {"voices": ["David", "Zira"], "favorite": "Zira"}
    assert client.post("/api/voice/try", json={"voice": "David", "speed": "fast"}).status_code == 200
    assert read == [(voice.SAMPLE, "David", "fast")]
    assert {("GET", "/api/voice"), ("POST", "/api/voice/try")} <= security.LOCAL_ONLY
