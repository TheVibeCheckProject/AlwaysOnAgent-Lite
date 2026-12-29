"""Finding files: "find any mp4 files" opens File Explorer with them; "find the print button" still circles it.
Explorer, the shell and the drives are fakes."""
import xml.etree.ElementTree as ET

import pytest

from core import apps, doer, files, places, point_me_ui, semantic
from core.apps import App
from core.screen_read import Snapshot
from core.teach import lesson_goal
from test_doer import FakeLLM, fakes  # noqa: F401  (fakes is a fixture)
from test_doer_apps import ChoosingBar


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(apps, "installed", lambda refresh=False: [App("Google Chrome", "Chrome"), App("Paint", "p")])


def _never(part):
    raise AssertionError(f"the AI was asked about {part!r}")


def _steps(text):
    return doer.parse_steps(places.tidy(text), resolve_part=_never)


def _files(types="", name="", **more):
    return {"kind": "files", "types": types, "name": name, **more}


@pytest.mark.parametrize("text, want", [
    # 2026-12-29, typed one after another; none of them found a file
    ("go to folders and find any mp4 files", _files("mp4")),
    ("search for mp4 files on my computer", _files("mp4")),
    ("open my files and search for mp4", _files("mp4")),
    ("find any mp4 files", _files("mp4")),
    ("find .mp4 files", _files("mp4")),
    ("where are my mp4 files", _files("mp4")),
    ("find mp4 and mov files", _files("mp4 mov")),
    ("find pictures and videos on my computer", _files("kind:video kind:picture")),
    ("find my spreadsheets", _files("xls xlsx csv")),
    ("look for a file called taxes", _files(name="tax")),
    ("find the file named budget 2024", _files(name="budget 2024")),
    ("find files with invoice in the name", _files(name="invoice")),
    ("find a folder called Projects", _files("kind:folder", "project")),
    ("i can't find my resume on my laptop", _files(name="resume")),
    ("search my computer for my resume", _files(name="resume")),
    ("find my resume", _files(name="resume")),             # the AI circled a stray word on the screen for it
    ("where are my 2024 taxes", _files(name="2024 tax")),
    ("find the biggest mp4 files", _files("mp4", first="biggest")),
    ("find my latest pdfs", _files("pdf")),
    ("look in my downloads for the tax pdf", _files("pdf", "tax", **{"in": "downloads"})),
    ("open my downloads and find the tax pdf", _files("pdf", "tax", **{"in": "downloads"})),
    ("find the invoice in my downloads folder", _files(name="invoice", **{"in": "downloads"})),
])
def test_files_are_looked_for_on_the_computer(text, want):
    assert _steps(text) == [want]


@pytest.mark.parametrize("text", [
    "find my guitar", "find the resume", "find the print button", "where is the file menu", "find the save file button", "find the videos tab",
    "show me the pictures", "show me the pdf files", "find mp4 on this page", "show me the file", "find the search box",
    "where is the recycle bin on my computer", "where is Chrome on my computer", "find my downloads",
])
def test_what_is_on_the_screen_is_still_circled(text):
    assert _steps(text) is None


@pytest.mark.parametrize("text, said", [("search for cats", "cats"), ("look for headphones", "headphones"),
                                        ("search for free mp3 files", "free mp3 files"),
                                        ("search for salt and pepper", "salt and pepper")])
def test_the_pages_own_search_box_is_left_alone(text, said):
    assert _steps(text) == [{"kind": "search", "text": said}]


def test_in_a_chain():
    assert _steps("find mp4 files and open Paint") == [_files("mp4"), {"kind": "open", "target": "Paint"}]
    assert _steps("find mp4 files and play the first one") == [
        _files("mp4"), {"kind": "unknown", "text": "play the first one"}]
    assert _steps("open my downloads and find the view button") == [
        {"kind": "place", "place": "downloads"}, {"kind": "find", "what": "find the view button"}]


def test_asking_how_is_still_a_lesson():
    assert lesson_goal("how do i find my mp4 files") == "find my mp4 files"


def test_what_is_offered_when_it_is_not_on_the_screen():
    assert files.maybe("find the wedding speech") == _files(name="wedding speech")
    for text in ("find the print button", "where is my desktop", "where does it say total", "find the file"):
        assert files.maybe(text) is None


def test_the_saved_search():
    action = _files("doc docx", 'a "b" & c')
    tree = ET.fromstring(files.saved_search(action, ["C:\\Users\\Ann & Bob", "D:\\"]).encode("utf-8"))
    assert [i.get("path") for i in tree.iter("include")] == ["C:\\Users\\Ann & Bob", "D:\\"]
    leaves = [(c.get("property"), c.get("value")) for c in tree.iter("condition") if c.get("property")]
    assert leaves[:2] == [("System.FileExtension", ".doc"), ("System.FileExtension", ".docx")]
    assert ("System.ItemPathDisplay", "\\AppData\\") in leaves                  # programs' own files are left out
    assert tree.find(".//sort").get("viewField") == "System.DateModified"
    # In a folder they named, everything in it counts; and "biggest" goes by size
    inside = ET.fromstring(files.saved_search(_files("mp4", first="biggest", **{"in": "downloads"}), ["C:\\d"]).encode())
    assert not [c for c in inside.iter("condition") if c.get("type") == "notCondition"]
    assert inside.find(".//sort").get("viewField") == "System.Size"


class _Window:
    """An Explorer window, as far as its order goes."""

    def __init__(self):
        self.Document = type("View", (), {"SortColumns": ""})()


def test_it_opens_explorer(monkeypatch, tmp_path, fakes):  # noqa: F811
    opened = []
    monkeypatch.setattr(files.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(files.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(files, "_everywhere", lambda: ["C:\\Users\\ann"])
    old, new = _Window(), _Window()
    monkeypatch.setattr(files, "_windows", lambda: {1: old, 2: new} if opened else {1: old})
    assert doer.do(_files("mp4"), None, None, None, None, (0, 0)) == "Looking for mp4 files, newest first"
    assert opened and opened[0].endswith("Mp4 files.search-ms")
    assert new.Document.SortColumns == "prop:-System.DateModified;" and old.Document.SortColumns == ""
    opened.clear()
    doer.do(_files("mp4", first="biggest"), None, None, None, None, (0, 0))
    assert new.Document.SortColumns == "prop:-System.Size;"
    monkeypatch.setattr(files, "_everywhere", lambda: 1 / 0)
    assert doer.do(_files("mp4"), None, None, None, None, (0, 0)).startswith("I couldn't")


def test_the_ai_can_only_ask_for_a_file_search():
    def said(reply):
        return semantic._gemini_action("i lost my tax pdf", FakeLLM(reply))
    assert said('{"kind": "files", "what": "tax pdf", "in": ""}') == _files("pdf", "tax")
    assert said('{"kind": "files", "what": "pdfs", "in": "C:\\\\Windows"}') == _files("pdf")
    assert said('{"kind": "files", "what": "", "in": "downloads"}') is None
    assert said('{"kind": "files"}') is None


@pytest.mark.parametrize("message, pick, asked, ran, looks", [
    ("I couldn't find it on your screen.", 0, 1, 1, [False]),             # their files: no waiting for the picture
    ("I couldn't find it on your screen.", 1, 1, 0, [False, True]),       # "Look closer at the screen"
    ("I couldn't find it on your screen.", None, 1, 0, [False]),
    ("The free AI is busy.", 0, 0, 0, [False, True]),                     # nobody has looked yet
])
def test_the_bar_offers_the_files_when_it_is_not_on_the_screen(monkeypatch, message, pick, asked, ran, looks):
    went, looked, ui = [], [], point_me_ui.PointMeUI()
    ui.bar = ChoosingBar(pick)
    monkeypatch.setattr(point_me_ui, "load_config", lambda: {"gemini_api_key": "x"})
    monkeypatch.setattr(point_me_ui.screen_read, "snapshot", lambda *a: Snapshot(items=[]))
    monkeypatch.setattr(point_me_ui.point_me, "find", lambda *a, use_picture=True, **k: looked.append(use_picture) or {
        "found": False, "label": "", "how": "", "message": message})
    monkeypatch.setattr(point_me_ui.doer, "run", lambda steps, *a, **k: went.append(steps) or ("ok", True))
    ui.ask("find the wedding speech", (0, 0))
    assert len(ui.bar.asked) == asked and looked == looks
    assert went == [[_files(name="wedding speech")]] * ran
