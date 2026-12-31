"""The link is local, opt-in and reversible. No network or Windows desktop needed at runtime."""
from threading import Event
from unittest.mock import Mock

import pytest

from core.my_lessons import Lessons, lesson_id
from core.neon_bar import NeonBar
from core.point_me_ui import PointMeUI
from core.starter_lessons import Starters
from core.understand import understand

ORIGINAL = "change my wallpaper"
OTHER = "change my desktop background"
STEPS = [{"do": "click", "name": "Background", "say": "Click Background"}]


@pytest.fixture
def kept(tmp_path):
    lessons = Lessons(tmp_path / "lessons")
    assert lessons.went_well(ORIGINAL, STEPS)
    return lessons


def ask(kept, choose, goal=OTHER):
    ai = Mock()
    ai.complete.side_effect = AssertionError("No model should be needed")
    result = understand("How do I " + goal + "?", ai, Starters(suits=lambda: True), kept, confirm_lesson=choose)
    ai.complete.assert_not_called()
    return result


def test_once_then_local_even_after_refresh_and_restore(kept, tmp_path):
    choose = Mock(return_value=0)
    result = ask(kept, choose)
    assert (result.want, result.goal, result.starter) == ("teach", ORIGINAL, None)
    assert kept.went_well(result.goal, STEPS)
    assert ask(Lessons(kept.folder), choose, OTHER.upper()).goal == ORIGINAL
    restored = Lessons(tmp_path / "restored")
    assert restored.put_back(next(iter(kept.files().values())))
    assert ask(restored, choose).goal == ORIGINAL
    choose.assert_called_once_with(ORIGINAL)
    assert len(kept.all()) == 1 and kept.find(ORIGINAL)["uses"] == 2


def test_decline_and_cancel(kept):
    result = ask(kept, lambda _: 1)
    assert result.goal == OTHER and result.starter["goal"] == OTHER
    assert ask(kept, lambda _: None).want == "cancel"
    assert kept.alternative(OTHER) == (ORIGINAL, False)


@pytest.mark.parametrize("goal", ["change my wallpaper back", "change my password", "delete my wallpaper",
                                  "change my lock screen", "change my wallpaper and print", "change my wallpaper to 2"])
def test_no_partial_matches(kept, goal):
    assert kept.alternative(goal) is None


def test_conflict_and_exact_precedence(kept):
    assert kept.went_well("set the wallpaper", STEPS)
    assert kept.alternative(OTHER) is None
    assert kept.forget(lesson_id("set the wallpaper"))
    assert kept.remember_as(ORIGINAL, OTHER)
    assert kept.went_well(OTHER, STEPS)
    assert ask(kept, lambda _: pytest.fail("exact")).goal == OTHER


def test_forgetting_and_failure_drop(kept):
    assert kept.remember_as(ORIGINAL, OTHER)
    assert kept.clear_aliases(lesson_id(ORIGINAL))
    assert kept.alternative(OTHER) == (ORIGINAL, False)
    assert kept.remember_as(ORIGINAL, OTHER)
    kept.went_wrong(ORIGINAL)
    kept.went_wrong(ORIGINAL)
    assert kept.alternative(OTHER) is None
    assert not kept.remember_as(ORIGINAL, OTHER)


def test_desktop_routes_without_a_key(kept, monkeypatch):
    from core import point_me_ui as ui
    monkeypatch.setattr(ui, "load_config", lambda: {})
    monkeypatch.setattr(ui.windows, "sort_of_front", lambda: "")
    app = PointMeUI.__new__(PointMeUI)
    app.lessons, app.starters = kept, Starters(suits=lambda: True)
    app.bar, app._snap, app._teach = Mock(), Mock(), Mock()
    app.bar.choose.return_value = 0
    for _ in range(2):
        app._ask("How do I " + OTHER + "?", (1, 2))
    app.bar.choose.assert_called_once()
    assert app.bar.choose.call_args.kwargs["stay_open"]
    assert [call.args[0] for call in app._teach.call_args_list] == [ORIGINAL, ORIGINAL]


def test_question_does_not_launch_the_plane_early():
    bar = NeonBar(Mock(), Mock(), Mock())
    bar.launch_at = None
    bar.choices = {"box": {"stay_open": True}, "done": Event()}
    bar._pick(0)
    assert bar.launch_at is None


def test_settings_can_clear_only_the_wording(kept, monkeypatch):
    from clients import local_client
    monkeypatch.setattr("server.app.CONFIG_DIR", kept.folder.parent)
    assert kept.remember_as(ORIGINAL, OTHER)
    client = local_client()
    entry = client.get("/api/lessons").json()["lessons"][0]
    assert entry["aliases"] == [OTHER]
    assert client.delete(f"/api/lessons/{entry['id']}/aliases").status_code == 200
    assert kept.find(ORIGINAL)["steps"] == STEPS
    assert kept.alternative(OTHER) == (ORIGINAL, False)


@pytest.mark.parametrize("goal, other", [
    ("create a folder", "make a new folder"),
    ("print this document", "print out my document"),
    ("make the text larger", "increase my font size"),
    ("make the words smaller", "decrease the text size"),
    ("attach a photo to an email", "add my picture to the email"),
    ("take a screenshot", "capture a screen shot"),
    ("change the brightness", "adjust my display brightness"),
    ("empty my recycle bin", "clear the recycle bin"),
])
def test_supported_phrases_only_offer_until_approved(kept, goal, other):
    assert kept.went_well(goal, STEPS)
    assert kept.alternative(other) == (goal, False)
    assert kept.find(other) is None


def test_order_never_asks_to_link_a_lesson(kept):
    assert kept.went_well("make a folder", STEPS)
    result = understand("create a new folder", None, Starters(suits=lambda: True), kept,
                        confirm_lesson=lambda _: pytest.fail("unexpected question"))
    assert result.want == "do"


def test_opposite_change_and_untrusted_backup(kept):
    import json
    goal = "increase the font size"
    assert kept.put_back(json.dumps({"goal": goal, "steps": STEPS,
                                     "aliases": ["decrease the font size", None, {"x": 1}]}).encode())
    assert kept.alternative("decrease the font size") is None
    assert kept.find(goal)["aliases"] == []
