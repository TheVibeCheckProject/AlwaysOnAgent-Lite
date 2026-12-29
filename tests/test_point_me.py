""""Where is…?": the hotkey setting, picking from the list, reading Gemini's box, and the overlay's geometry."""
import pytest

from core import overlay, point_me
from core.hotkey import MOD_ALT, MOD_CONTROL, MOD_SHIFT, parse, pretty
from core.screen_read import Item, Snapshot, merge


def test_hotkey_parse():
    assert parse("ctrl+alt+space") == (MOD_CONTROL | MOD_ALT, 0x20)
    assert parse("Ctrl + Shift + K") == (MOD_CONTROL | MOD_SHIFT, ord("K"))
    assert parse("alt+f2") == (MOD_ALT, 0x71)
    for bad in ("space", "ctrl+", "hyper+x", "ctrl+banana"):
        with pytest.raises(ValueError):
            parse(bad)
    assert pretty("ctrl+alt+space") == "Ctrl + Alt + Space"


def test_merge_drops_ocr_duplicates_and_numbers_items():
    uia = [Item("Button", "Print", (10, 10, 90, 40))]
    ocr = [Item("Text", "Print", (20, 15, 60, 35), "ocr"), Item("Text", "Total: $12", (200, 10, 300, 30), "ocr")]
    items = merge(uia, ocr)
    assert [(i.n, i.name) for i in items] == [(1, "Print"), (2, "Total: $12")]


def test_parse_pick():
    assert point_me.parse_pick('{"n": 3}', 5) == [3]
    assert point_me.parse_pick('```json\n{"n": [2]}\n```', 5) == [2]
    assert point_me.parse_pick('{"n": [4, 1, 4]}', 5) == [4, 1]          # in the order asked, each once
    assert point_me.parse_pick('{"n": []}', 5) == []
    assert point_me.parse_pick('{"n": null}', 5) == []
    assert point_me.parse_pick('{"n": [9, 2]}', 5) == [2]                # only ones in the list
    assert point_me.parse_pick("no idea", 5) == []


def test_parse_boxes_several_in_order():
    text = '{"found": true, "items": [{"box_2d": [0, 0, 100, 100], "label": "a"}, {"box_2d": [500, 500, 600, 600], "label": "b"}]}'
    assert point_me.parse_boxes(text, 1000, 1000) == [((0, 0, 100, 100), "a"), ((500, 500, 600, 600), "b")]


def test_parse_box_maps_to_screen_pixels():
    assert point_me.parse_box('{"found": true, "box_2d": [500, 250, 600, 500]}', 1920, 1080) == (480, 540, 960, 648)
    assert point_me.parse_box('{"found": false}', 1920, 1080) is None
    assert point_me.parse_box('{"box_2d": [600, 250, 500, 500]}', 1920, 1080) is None     # upside down


class FakeLLM:
    def __init__(self, pick='{"n": 2}', look='{"found": true, "box_2d": [0, 0, 100, 100]}', gemini_key="g"):
        self.pick, self.look_reply, self.gemini_key = pick, look, gemini_key
        self.looked = False

    def complete(self, messages, max_tokens=0, temperature=0, **kw):
        assert "Looking for:" in messages[-1]["content"]
        return {"content": self.pick}, "fake"

    def look(self, png, prompt, models=None):
        self.looked = True
        return self.look_reply


def _snap(with_image=True):
    from PIL import Image
    return Snapshot(items=merge([Item("Button", "Start", (0, 0, 50, 50)), Item("Button", "Clock 4:40 AM", (10, 20, 30, 40))], []),
                    image=Image.new("RGB", (1000, 500)) if with_image else None)


def test_find_from_the_list_is_exact():
    r = point_me.find("the clock", _snap(), FakeLLM())
    assert r["found"] and r["rect"] == (10, 20, 30, 40) and r["how"] == "list"


def test_find_falls_back_to_the_picture():
    llm = FakeLLM(pick='{"n": null}')
    r = point_me.find("the clock", _snap(), llm)
    assert llm.looked and r["found"] and r["how"] == "picture" and r["rect"] == (0, 0, 100, 50)


def test_not_found_says_so_in_plain_words():
    r = point_me.find("the clock", _snap(), FakeLLM(pick='{"n": null}', look='{"found": false}'))
    assert not r["found"] and "couldn't find" in r["message"]
    llm = FakeLLM(pick='{"n": null}', gemini_key="")
    assert not point_me.find("the clock", _snap(), llm)["found"] and not llm.looked     # no Google key: no picture


def test_overlay_geometry_and_frames():
    ring = overlay.ring_for((100, 100, 140, 120))
    assert ring[2] >= 30 and ring[3] >= 24                                              # never tiny
    region = overlay.region_for((900, 300), ring, (0, 0, 1920, 1080))
    assert 0 <= region[0] < region[2] <= 1920 and 0 <= region[1] < region[3] <= 1080
    frames = overlay.Frames((900, 300), (100, 100, 140, 120), (0, 0, 1920, 1080))
    mid = frames.render(overlay.FLY_S + overlay.LOOP_S + 0.5)                            # resting on the ring
    assert mid.size == frames.size and mid.getchannel("A").getextrema()[1] > 200
    gone = overlay.Frames((900, 300), (100, 100, 140, 120), (0, 0, 1920, 1080)).render(overlay.TOTAL_S - 0.001)
    assert gone.getchannel("A").getextrema()[1] < 10                                    # faded out at the end


def test_find_several_things_in_the_order_asked():
    r = point_me.find("the clock", _snap(), FakeLLM(pick='{"n": [2, 1]}'))
    assert r["rects"] == [(10, 20, 30, 40), (0, 0, 50, 50)] and r["rect"] == (10, 20, 30, 40)
    assert r["labels"] == ["Clock 4:40 AM", "Start"]


def test_tour_visits_each_and_keeps_every_ring():
    targets = [(100, 100, 140, 120), (600, 400, 700, 440)]
    frames = overlay.Frames((900, 300), targets, (0, 0, 1920, 1080))
    assert frames.total == overlay.tour_length(2) > overlay.TOTAL_S
    leg = overlay.FLY_S + overlay.LOOP_S
    # Halfway through the second loop the plane is on the second ring, not the first
    (x, y), _ = overlay.tour_at((900, 300), frames.rings, leg + overlay.FLY_S + overlay.LOOP_S / 2)
    assert x > 500
    # Resting: both rings lit
    img = frames.render(2 * leg + 0.5)
    l, t = frames.region[0], frames.region[1]
    for cx, cy, rx, ry in frames.rings:
        assert img.getpixel((int(cx - l), int(cy - ry - t)))[3] > 100


def test_find_exact_screen_text():
    from PIL import Image
    snap = Snapshot(items=merge([
        Item("Button", "Start", (0, 0, 50, 50)),
        Item("Text", "The wall is wide and its ten foot high", (100, 200, 300, 250), "ocr"),
    ], []), image=Image.new("RGB", (1000, 500)))
    # Quoted text search
    r = point_me.find('Where does it say "its ten foot" on the screen', snap, FakeLLM())
    assert r["found"] and r["rect"] == (100, 200, 300, 250) and r["how"] == "text"
    # Unquoted text search
    r2 = point_me.find('where does it say its ten foot on the screen', snap, FakeLLM())
    assert r2["found"] and r2["rect"] == (100, 200, 300, 250) and r2["how"] == "text"


def test_find_app_or_game_icon_from_list_or_vision():
    from PIL import Image
    # 1. Text/label present in items
    snap_with_item = Snapshot(items=merge([
        Item("ListItem", "Diablo IV", (40, 40, 100, 100)),
        Item("Button", "Start", (0, 0, 50, 50)),
    ], []), image=Image.new("RGB", (1000, 500)))
    llm = FakeLLM(pick='{"n": 1}')
    r = point_me.find('where is the diablo icon', snap_with_item, llm)
    assert r["found"] and r["rect"] == (40, 40, 100, 100) and r["how"] == "list"

    # 2. Pure graphical icon (not in list -> falls back to vision)
    snap_without_item = Snapshot(items=[], image=Image.new("RGB", (1000, 500)))
    vision_llm = FakeLLM(pick='{"n": null}', look='{"found": true, "items": [{"box_2d": [100, 200, 200, 300], "label": "Diablo Icon"}]}')
    r_vis = point_me.find('where is the diablo icon', snap_without_item, vision_llm)
    assert vision_llm.looked and r_vis["found"] and r_vis["how"] == "picture"


def test_find_exact_screen_text_without_quotes():
    """No quotation marks needed: 'where is', "where's", and 'find' all work."""
    from PIL import Image
    snap = Snapshot(items=merge([
        Item("Button", "Start", (0, 0, 50, 50)),
        Item("Text", "The wall is wide and its ten foot high", (100, 200, 300, 250), "ocr"),
    ], []), image=Image.new("RGB", (1000, 500)))
    for ask in (
        "where is its ten foot on the screen",
        "where's its ten foot",
        "find its ten foot",
        "where does it say its ten foot",
        "what does it say its ten foot",
    ):
        r = point_me.find(ask, snap, FakeLLM())
        assert r["found"] and r["rect"] == (100, 200, 300, 250) and r["how"] == "text", ask


def test_find_exact_text_circles_the_word_not_the_sentence():
    """A long line containing 'update' is circled on just the word, when its word boxes are known."""
    from PIL import Image
    words = [("Please", (100, 200, 160, 220)), ("update", (165, 200, 230, 220)),
             ("your", (235, 200, 280, 220)), ("payment", (285, 200, 360, 220))]
    snap = Snapshot(items=merge([
        Item("Text", "Please update your payment method to continue", (100, 200, 500, 220), "ocr", words=words),
    ], []), image=Image.new("RGB", (1000, 500)))
    r = point_me.find("where is update", snap, FakeLLM())
    assert r["found"] and r["rect"] == (165, 200, 230, 220) and r["how"] == "text"


def test_find_exact_text_prefers_the_control_named_it():
    """A button literally named 'Update' beats a long sentence that only contains the word."""
    from PIL import Image
    snap = Snapshot(items=merge([
        Item("Text", "Please update your payment method to continue", (100, 200, 500, 220)),
        Item("Button", "Update", (600, 200, 680, 230)),
    ], []), image=Image.new("RGB", (1000, 500)))
    r = point_me.find("where is update", snap, FakeLLM())
    assert r["found"] and r["rect"] == (600, 200, 680, 230) and r["how"] == "text"


def test_merge_attaches_ocr_word_boxes_to_the_named_item():
    """An OCR line dropped as a duplicate still leaves its word boxes on the named item."""
    words = [("Print", (20, 15, 60, 35))]
    uia = [Item("Button", "Print", (10, 10, 90, 40))]
    ocr = [Item("Text", "Print", (20, 15, 60, 35), "ocr", words=words)]
    items = merge(uia, ocr)
    assert len(items) == 1 and items[0].words == words


def test_find_exact_text_draws_one_circle_for_one_word():
    """The tab, an OCR line for the same tab, and another line all naming 'overlay' collapse to one circle."""
    from PIL import Image
    snap = Snapshot(items=merge([
        Item("TabItem", "overlay.py", (100, 100, 220, 130)),
        Item("Text", "overlay.py", (105, 102, 215, 128), "ocr"),
        Item("Text", "overlay.py 2", (100, 100, 260, 130), "ocr"),
    ], []), image=Image.new("RGB", (1000, 500)))
    r = point_me.find("where is overlay", snap, FakeLLM())
    assert r["found"] and r["how"] == "text" and len(r["rects"]) == 1 and r["rect"] == r["rects"][0]


def test_find_exact_text_keeps_two_circles_for_two_places():
    """The same word in two far-apart places is still two circles (only duplicates collapse)."""
    from PIL import Image
    snap = Snapshot(items=merge([
        Item("Button", "Update", (100, 100, 180, 130)),
        Item("Button", "Update", (600, 400, 680, 430)),
    ], []), image=Image.new("RGB", (1000, 500)))
    r = point_me.find("where is update", snap, FakeLLM())
    assert r["found"] and len(r["rects"]) == 2


def test_find_list_drops_the_whole_page_document():
    """The LLM picking the whole-page Document does not circle the whole screen."""
    from PIL import Image
    snap = Snapshot(items=merge([
        Item("Document", "Profile Test Form", (0, 121, 1920, 1032)),
        Item("Button", "Submit", (100, 900, 200, 940)),
    ], []), image=Image.new("RGB", (1000, 500)))
    # The LLM picks the Document alone: it must not be circled.
    llm = FakeLLM(pick='{"n": 1}', look='{"found": false}')
    r = point_me.find("the form", snap, llm)
    assert not r["found"]
    # The LLM picks the Document AND a real control: only the control is circled.
    llm2 = FakeLLM(pick='{"n": [1, 2]}')
    r2 = point_me.find("the form", snap, llm2)
    assert r2["found"] and r2["rect"] == (100, 900, 200, 940) and r2["labels"] == ["Submit"] and r2["how"] == "list"


def test_point_me_ui_resolves_action_semantically(monkeypatch):
    """A deterministic miss + a semantic hit runs the semantic action."""
    import core.point_me_ui as point_me_ui

    calls = []
    monkeypatch.setattr(point_me_ui.doer, "parse_action", lambda text: None)
    monkeypatch.setattr(
        point_me_ui.semantic, "parse_action",
        lambda text, llm: calls.append(text) or {"kind": "fill_form"},
    )
    assert point_me_ui._resolve_steps("complete the form", None) == [{"kind": "fill_form"}]
    assert calls == ["complete the form"]


def test_point_me_ui_deterministic_match_never_consults_semantic(monkeypatch):
    """A deterministic match short-circuits before the semantic fallback."""
    import core.point_me_ui as point_me_ui

    monkeypatch.setattr(
        point_me_ui.doer, "parse_action", lambda text: {"kind": "goto", "target": "Amazon"}
    )
    called = []
    monkeypatch.setattr(
        point_me_ui.semantic, "parse_action",
        lambda text, llm: called.append(text) or {"kind": "fill_form"},
    )
    assert point_me_ui._resolve_steps("go to Amazon", None) == [{"kind": "goto", "target": "Amazon"}]
    assert called == []


def test_a_filtered_list_is_renumbered_so_the_pick_lands_on_what_the_ai_saw():
    """2026-11-16: a list with an item taken out kept its old numbers; the AI's "76" was looked up by position, and
    the item after the one it meant (a bookmark) was clicked."""
    import re
    from core.screen_read import Item, Snapshot

    items = [Item("Button", "Back", (0, 0, 9, 9), n=1),            # n=2 (the address bar) was taken out
             Item("Hyperlink", "Bookmark", (10, 0, 19, 9), n=3),
             Item("Edit", "Search Amazon", (20, 0, 99, 9), n=4)]

    class AnswersWhatItSees:
        gemini_key = ""

        def complete(self, messages, **kw):
            n = re.search(r"(\d+)\. Edit: Search Amazon", messages[-1]["content"]).group(1)
            return {"content": '{"n": [%s]}' % n}, "m"

    result = point_me.find("the box for searching", Snapshot(items=items), AnswersWhatItSees())
    assert result["labels"] == ["Search Amazon"]
