"""Setup's guide to the free Google key (core/setup_guide.py) and its magnifying lens (core/overlay.py).

The screen, the clipboard, the browser and the overlay are faked: these check what the guide decides from what's on
screen, that it picks the key up from the clipboard, and that a phone can't touch any of it."""
import time

import pytest
from PIL import Image

from clients import local_client, phone_client
from core import overlay, setup_guide
from core.screen_read import Item, Snapshot
from core.setup_guide import SetupGuide, find_step, key_in

KEY = "AIza" + "B" * 35                       # made up, but the shape of a Google key


def items(*names, source="uia", kind="Button"):
    return [Item(kind, n, (100 + 30 * i, 200, 220 + 30 * i, 236), source) for i, n in enumerate(names)]


# ---------------------------------------------------------------- what's on screen -> where they are

def test_finds_each_button_by_google_s_words():
    assert find_step(items("Create API key"), "gemini")[1].id == "create"
    assert find_step(items("Create API key", "Create key"), "gemini")[1].id == "confirm"      # the dialog wins
    assert find_step(items("Create API key", "Copy key"), "gemini")[1].id == "copy"


def test_an_icon_s_word_beside_the_name_still_counts():
    assert find_step(items("add Create API key"), "gemini")[1].id == "create"
    assert find_step(items("content_copy Copy"), "gemini")[1].id == "copy"


def test_unrelated_buttons_don_t_count():
    where, stage, rect = find_step(items("Create a new project with an API", "Copyright policy"), "gemini")
    assert (where, stage, rect) == ("looking", None, None)


def test_sign_in_page():
    assert find_step(items("Email or phone", "Next", kind="Text"), "gemini")[0] == "signin"


def test_the_accessibility_list_beats_text_recognition():
    ocr = Item("Text", "Create API key", (900, 100, 1000, 120), "ocr")
    uia = Item("Button", "Create API key", (10, 10, 110, 40), "uia", words=[("Create", (12, 12, 50, 38))])
    assert find_step([ocr, uia], "gemini")[2] == uia.rect


def test_the_lens_s_own_text_is_ignored():
    """The lens shows the button's words too; text recognition reading them there mustn't move the plane."""
    in_lens = Item("Text", "Create key", (500, 500, 580, 520), "ocr")
    where, _, _ = find_step([in_lens], "gemini", ignore=((400, 400, 700, 700),))
    assert where == "looking"
    # The real button, read from the page, still counts even under the lens
    real = Item("Button", "Create key", (500, 500, 580, 520), "uia")
    assert find_step([real], "gemini", ignore=((400, 400, 700, 700),))[1].id == "confirm"


def test_a_listed_button_that_isn_t_showing_doesn_t_count():
    """A dialog that hasn't opened: the page lists its "Copy key", but text recognition saw nothing there."""
    hidden = Item("Button", "Copy key", (1500, 600, 1600, 636), "uia")
    showing = Item("Button", "Create API key", (1600, 60, 1760, 96), "uia",
                   words=[("Create", (1610, 66, 1660, 90)), ("API", (1665, 66, 1690, 90)), ("key", (1695, 66, 1720, 90))])
    page_text = Item("Text", "Your API keys appear here.", (300, 300, 700, 320), "ocr")
    where, stage, rect = find_step([hidden, showing, page_text], "gemini")
    assert stage.id == "create" and rect == showing.rect


def test_a_listed_button_text_recognition_missed_counts_when_it_is_on_top():
    """Dark text on a light button: no words read, but it's what's really at that spot on screen."""
    button = Item("Button", "Create API key", (1651, 397, 1784, 436), "uia")
    page_text = Item("Text", "Your API keys appear here.", (300, 300, 700, 320), "ocr")
    assert find_step([button, page_text], "gemini")[0] == "looking"              # can't tell: not counted
    where, stage, rect = find_step([button, page_text], "gemini", visible=lambda i: i is button)
    assert stage.id == "create" and rect == button.rect


def test_key_shape():
    assert key_in(f"here it is: {KEY}\n", "gemini") == KEY
    assert key_in("AIza-too-short", "gemini") is None
    assert key_in("", "gemini") is None


def test_the_new_aq_keys_count_too():
    """AI Studio's keys now start "AQ." (2026-11-24: Lite clicked Copy, didn't know the shape, and said the button
    hadn't worked)."""
    aq = "AQ.Ab8RN6" + "x7_Q-" * 9                                # made up, about the length of a real one
    assert key_in(aq, "gemini") == aq
    assert key_in(f"  {aq}\r\n", "gemini") == aq
    assert key_in(f"Your key: {aq}.", "gemini") == aq              # a full stop after it isn't part of it
    dotted = "AQ.Ab8RN6abcdefgh." + "Z" * 30
    assert key_in(dotted, "gemini") == dotted
    assert key_in("AQ.short", "gemini") is None
    assert key_in("see FAQ.Ab8RN6" + "x" * 40, "gemini") is None   # inside another word: not a key


# ---------------------------------------------------------------- the lens

def test_lens_sits_beside_the_button_inside_the_screen():
    screen = (0, 0, 1920, 1080)
    for rect in [(1700, 60, 1860, 100), (40, 40, 200, 80), (900, 1000, 1000, 1030), (900, 500, 1000, 530)]:
        x, y = overlay.lens_place(rect, screen)
        r = overlay.lens_size(rect)[0]
        assert r <= x <= 1920 - r and r <= y <= 1080 - r
        cx, cy, rx, ry = overlay.ring_for(rect)
        assert abs(x - cx) > rx or abs(y - cy) > ry          # not on top of the ring


def test_lens_always_enlarges_and_grows_for_wide_buttons():
    small, zoom = overlay.lens_crop((100, 100, 140, 120))
    assert zoom == overlay.LENS_ZOOM and small[0] < 100 and small[2] > 140
    assert overlay.lens_size((100, 100, 140, 120))[0] == overlay.LENS_R
    # A button like "Copy key": a bigger lens, the whole button, at full enlargement
    r, zoom = overlay.lens_size((100, 100, 190, 132))
    assert overlay.LENS_R < r <= overlay.LENS_R_MAX and zoom == overlay.LENS_ZOOM
    # As wide as "Create API key": the biggest lens, a little less enlarged, and still the whole button
    r, zoom = overlay.lens_size((100, 100, 240, 136))
    crop, _ = overlay.lens_crop((100, 100, 240, 136))
    assert r == overlay.LENS_R_MAX and overlay.LENS_ZOOM_MIN <= zoom < overlay.LENS_ZOOM
    assert crop[0] <= 100 and crop[2] >= 240
    # Wider still: the biggest lens, and the middle of the button, never shown smaller than LENS_ZOOM_MIN
    r, zoom = overlay.lens_size((100, 100, 700, 130))
    assert r == overlay.LENS_R_MAX and zoom == overlay.LENS_ZOOM_MIN


def test_guide_frames_draw_the_flight_then_the_lens():
    shot = Image.new("RGB", (200, 200), (40, 120, 220))
    f = overlay.GuideFrames((300, 900), (1500, 80, 1660, 116), shot, (0, 0, 1920, 1080))
    early = f.render(0.2)
    late = f.render(f.intro + overlay.LENS_APPEAR_S + 0.2)
    lx, ly = f.lens_at
    l, t, _, _ = f.region
    assert early.getpixel((int(lx - l), int(ly - t)))[3] == 0                    # no lens while it flies
    assert late.getpixel((int(lx - l), int(ly - t)))[:3] == (40, 120, 220)      # the close-up, in the lens
    assert f.fps == 30 and f.total == float("inf")                               # waits, calmly, until moved on


# ---------------------------------------------------------------- a whole run, faked

class FakeOverlay:
    def __init__(self):
        self.calls = []

    def guide(self, origin, rect, close_up, label="Click here"):
        self.calls.append(("guide", rect, label))

    def play(self, origin, target):
        self.calls.append(("play", target))

    def clear(self):
        self.calls.append(("clear",))


def screens(*steps):
    """Each look at the screen returns the next of these lists of button names (the last one repeats)."""
    seq = list(steps)

    def snap():
        names = seq.pop(0) if len(seq) > 1 else seq[0]
        return Snapshot(items=items(*names), image=Image.new("RGB", (1920, 1080)), origin=(0, 0))
    return snap


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(setup_guide, "LOOK_EVERY_S", 0.01)
    monkeypatch.setattr(setup_guide, "CLIPBOARD_EVERY_S", 0.01)
    monkeypatch.setattr(setup_guide, "AUTO_SHOW_S", 0.0)
    monkeypatch.setattr(setup_guide, "AUTO_RETRY_S", 0.05)
    monkeypatch.setattr(setup_guide, "_screen_box", lambda: (0, 0, 1920, 1080))


def wait_for(cond, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_points_at_each_button_then_takes_the_key(fast):
    ov = FakeOverlay()
    opened = []
    clip = {"text": "something else"}
    g = SetupGuide(overlay=ov, opener=opened.append, lite_window=lambda: (None, None), browser_forward=lambda: None,
                   snapshot=screens(["Email or phone"], ["Create API key"], ["Create key"], ["Copy key"]),
                   clipboard=lambda: (1, clip["text"]))
    g.start("gemini", url="http://example.test/keys")
    assert wait_for(lambda: [c for c in ov.calls if c[0] == "guide" and c[2] == "Click to copy"])
    guided = [c for c in ov.calls if c[0] == "guide"]
    assert [c[2] for c in guided] == ["Click here", "Click here", "Click to copy"]     # create, confirm, copy
    assert opened == ["http://example.test/keys"]
    clip["text"] = KEY
    assert wait_for(lambda: g.status()["key"] == KEY)
    s = g.status()
    assert s["stage"] == "done" and s["running"] is False
    g.stop()                                       # setup moving on after the key doesn't undo anything
    assert g.status()["key"] == KEY


def test_a_key_already_on_the_clipboard_doesn_t_count(fast):
    """Left over from an earlier try: only a copy made while the guide runs is taken."""
    clip = {"seq": 1, "text": "AIza" + "C" * 35}
    seen = {"seq": None}

    def read():                                    # like the real one: text only when the clipboard changed
        if clip["seq"] == seen["seq"]:
            return clip["seq"], ""
        seen["seq"] = clip["seq"]
        return clip["seq"], clip["text"]
    g = SetupGuide(overlay=FakeOverlay(), opener=lambda url: None, lite_window=lambda: (None, None),
                   browser_forward=lambda: None, snapshot=screens(["Copy key"]), clipboard=read)
    g.start("gemini", url="http://example.test/keys")
    time.sleep(0.2)
    assert g.status()["key"] is None
    clip.update(seq=2, text=KEY)
    assert wait_for(lambda: g.status()["key"] == KEY)
    g.stop()


# ---------------------------------------------------------------- "Do it for me"

class Page:
    """A fake key page that moves on when its button is clicked: what's showing now, and the mouse."""

    def __init__(self, *steps):
        self.steps = list(steps)          # lists of button names, one per page state
        self.clicks = []
        self.mouse = (5, 5)
        self.copied = False

    def snapshot(self):
        return Snapshot(items=items(*self.steps[0]), image=Image.new("RGB", (1920, 1080)), origin=(0, 0))

    def click(self, x, y):
        self.clicks.append((x, y))
        self.mouse = (x, y)
        hit = next((n for i, n in enumerate(self.steps[0])
                    if 100 + 30 * i <= x <= 220 + 30 * i and 200 <= y <= 236), None)
        if hit and hit.lower().startswith("copy"):
            self.copied = True
        elif hit and len(self.steps) > 1:
            self.steps.pop(0)

    def clipboard(self):
        return (2, KEY) if self.copied else (1, "")


def auto_guide(page, front_box=lambda: (0, 0, 1920, 1080)):
    return SetupGuide(overlay=FakeOverlay(), opener=lambda url: None, lite_window=lambda: (None, None),
                      browser_forward=lambda: None, snapshot=page.snapshot, clipboard=page.clipboard,
                      clicker=page.click, cursor=lambda: page.mouse, front_box=front_box)


def test_do_it_for_me_clicks_each_button_and_gets_the_key(fast):
    page = Page(["Create API key"], ["Create key"], ["Copy key"])
    g = auto_guide(page)
    g.start("gemini", url="http://example.test/keys", auto=True)
    assert wait_for(lambda: g.status()["key"] == KEY)
    assert len(page.clicks) == 3                     # Create API key, Create key, Copy: once each
    assert g.status()["auto"] is True


def test_do_it_for_me_never_clicks_sign_in(fast):
    page = Page(["Email or phone", "Next"])
    g = auto_guide(page)
    g.start("gemini", url="http://example.test/keys", auto=True)
    assert wait_for(lambda: g.status()["stage"] == "signin")
    time.sleep(0.2)
    assert page.clicks == [] and "let go of the mouse" in g.status()["say"]
    g.stop()


def test_moving_the_mouse_takes_over(fast):
    page = Page(["Create API key"], ["Create key"], ["Copy key"])
    page_click = page.click

    def click_then_grab_the_mouse(x, y):          # they take the mouse right after Lite's first click
        page_click(x, y)
        page.mouse = (x + 300, y + 200)
    page.click = click_then_grab_the_mouse
    g = auto_guide(page)
    g.start("gemini", url="http://example.test/keys", auto=True)
    assert wait_for(lambda: g.status()["auto"] is False)
    time.sleep(0.2)
    assert len(page.clicks) == 1                     # nothing more after they took over
    assert g.status()["stage"] == "confirm" and "stopped clicking" in g.status()["say"]
    g.stop()


def test_a_button_that_doesnt_respond_is_left_to_them(fast):
    page = Page(["Create API key"])                   # the page never moves on
    g = auto_guide(page)
    g.start("gemini", url="http://example.test/keys", auto=True)
    assert wait_for(lambda: "yourself" in g.status()["say"])
    assert len(page.clicks) == setup_guide.AUTO_TRIES
    g.stop()


def test_do_it_for_me_only_clicks_in_the_browser_in_front(fast):
    page = Page(["Create API key"], ["Create key"])
    g = auto_guide(page, front_box=lambda: None)      # Lite's own window (or anything else) in front
    g.start("gemini", url="http://example.test/keys", auto=True)
    assert wait_for(lambda: g.status()["stage"] == "create")
    time.sleep(0.2)
    assert page.clicks == []
    g.stop()


def test_waits_for_the_mouse_to_be_still_before_the_first_click(fast):
    page = Page(["Create API key"], ["Create key"])
    moves = iter(range(10_000))
    page_mouse = {"moving": True}

    def cursor():                                  # they're still using the mouse...
        return (next(moves) * 20 % 1800, 5) if page_mouse["moving"] else page.mouse
    g = SetupGuide(overlay=FakeOverlay(), opener=lambda url: None, lite_window=lambda: (None, None),
                   browser_forward=lambda: None, snapshot=page.snapshot, clipboard=page.clipboard,
                   clicker=page.click, cursor=cursor, front_box=lambda: (0, 0, 1920, 1080))
    g.start("gemini", url="http://example.test/keys", auto=True)
    time.sleep(0.2)
    assert page.clicks == []
    page_mouse["moving"] = False                   # ...then let go
    assert wait_for(lambda: page.clicks)
    g.stop()


def test_windows_side_by_side_while_it_works_and_back_after(fast):
    """Lite and the browser are put next to each other while the plane works, and back where they were after:
    when the key arrives, and when setup moves on."""
    page = Page(["Create API key"], ["Create key"], ["Copy key"])
    calls = []

    def arrange():
        calls.append("side by side")
        return lambda: calls.append("back")
    g = SetupGuide(overlay=FakeOverlay(), opener=lambda url: None, lite_window=lambda: (None, None),
                   browser_forward=lambda: None, snapshot=page.snapshot, clipboard=page.clipboard,
                   clicker=page.click, cursor=lambda: page.mouse, front_box=lambda: (0, 0, 1920, 1080),
                   arranger=arrange)
    g.start("gemini", url="http://example.test/keys", auto=True)
    assert wait_for(lambda: g.status()["key"] == KEY)
    assert wait_for(lambda: calls == ["side by side", "back"])
    g.stop()
    assert calls == ["side by side", "back"]                  # put back once, not twice

    calls.clear()
    g2 = SetupGuide(overlay=FakeOverlay(), opener=lambda url: None, lite_window=lambda: (None, None),
                    browser_forward=lambda: None, snapshot=screens(["Create API key"]), clipboard=lambda: (1, ""),
                    arranger=arrange)
    g2.start("gemini", url="http://example.test/keys")
    assert wait_for(lambda: calls == ["side by side"])
    g2.stop()                                                  # setup moved on: windows back
    assert calls == ["side by side", "back"]


def test_stop_takes_the_plane_down(fast):
    ov = FakeOverlay()
    g = SetupGuide(overlay=ov, opener=lambda url: None, lite_window=lambda: (None, None), browser_forward=lambda: None,
                   snapshot=screens(["Create API key"]), clipboard=lambda: (1, ""))
    g.start("gemini", url="http://example.test/keys")
    assert wait_for(lambda: ov.calls)
    g.stop()
    assert ov.calls[-1] == ("clear",) and g.status()["running"] is False


def test_brings_lite_back_when_the_key_arrives(fast, monkeypatch):
    ov = FakeOverlay()
    raised = []
    monkeypatch.setattr(setup_guide, "_bring_up", raised.append)
    g = SetupGuide(overlay=ov, opener=lambda url: None, lite_window=lambda: (42, (500, 200, 1480, 900)),
                   browser_forward=lambda: None,
                   snapshot=screens(["Copy key"]), clipboard=lambda: (1, KEY))
    g.start("gemini", url="http://example.test/keys")
    assert wait_for(lambda: g.status()["key"] == KEY)
    assert wait_for(lambda: any(c[0] == "play" for c in ov.calls))
    assert raised == [42]


# ---------------------------------------------------------------- the server

def test_a_phone_can_t_use_the_guide():
    phone = phone_client()
    for method, path in [("get", "/api/setup/guide"), ("post", "/api/setup/guide/start"),
                         ("get", "/api/setup/guide/status"), ("post", "/api/setup/guide/stop")]:
        assert getattr(phone, method)(path).status_code == 403, path


def test_not_started_where_it_can_t_run(monkeypatch):
    monkeypatch.setattr(setup_guide, "available", lambda: False)
    c = local_client()
    assert c.get("/api/setup/guide").json() == {"available": False, "plane": False}
    assert c.post("/api/setup/guide/start", json={"provider": "gemini"}).json() == {"started": False}
    assert c.get("/api/setup/guide/status").json()["running"] is False

# ---------------------------------------------------------------- Google's terms: shown, never clicked

def box(name, value="off", rect=(500, 400, 1300, 424)):
    return Item("CheckBox", name, rect, value=value)


PAGE = items("Create API key")
TERMS = "I consent to the Google APIs Terms of Service and the Gemini API Additional Terms of Service"


def test_the_terms_box_comes_before_the_page_under_it():
    where, stage, rect = find_step([*PAGE, box("I'd like emails about Google AI"), box(TERMS, rect=(500, 450, 1300, 474)),
                                    *items("Continue")], "gemini")
    assert (where, stage.id) == ("button", "terms") and rect[1] == 450
    assert rect[2] - rect[0] < 60                      # the little box, not the sentence beside it


def test_then_the_button_that_agrees():
    where, stage, _ = find_step([*PAGE, box(TERMS, "on"), *items("Continue")], "gemini")
    assert (where, stage.id) == ("button", "terms_ok")


@pytest.mark.parametrize("others", [
    items("Terms of Service", "Privacy Policy", "Continue"),                    # links at the foot of a page
    [box("Email me news and offers"), *items("Continue")],
    [*items("Terms and API limits", "Accept cookies")],
])
def test_an_ordinary_page_has_no_terms_box(others):
    assert setup_guide.find_terms(others) is None


def test_lite_never_agrees_for_them(fast):
    clicks = []
    agree = Snapshot(items=[box(TERMS), *items("Continue")], image=Image.new("RGB", (1920, 1080)), origin=(0, 0))
    g = SetupGuide(overlay=FakeOverlay(), snapshot=lambda: agree, clipboard=lambda: (1, ""), opener=lambda u: None,
                   lite_window=lambda: (None, None), browser_forward=lambda: None, clicker=lambda x, y: clicks.append((x, y)),
                   cursor=lambda: (5, 5), front_box=lambda: (0, 0, 1920, 1080), arranger=lambda: None)
    g.start(auto=True)
    assert wait_for(lambda: g.status()["stage"] == "terms")
    time.sleep(0.2)
    g.stop()
    assert clicks == []


# ---------------------------------------------------------------- a copied key, without the guide

def test_only_a_key_ever_comes_off_the_clipboard():
    groq = "gsk_" + "a1" * 26
    assert setup_guide.copied_key("groq", lambda: (1, f" {groq}\n")) == groq
    assert setup_guide.copied_key("gemini", lambda: (1, KEY)) == KEY
    assert setup_guide.copied_key("gemini", lambda: (1, "my secret diary")) is None
    assert setup_guide.copied_key("gemini", lambda: (1, groq)) is None
    assert setup_guide.copied_key("bank", lambda: (1, KEY)) is None


# ---------------------------------------------------------------- meeting the plane

def test_the_plane_waits_for_their_yes():
    from core.config import editing_config, load_config
    with editing_config() as cfg:
        cfg["point_me"] = {**cfg["point_me"], "agreed": False}
    local_client().post("/api/setup/agree")
    assert load_config()["point_me"]["agreed"] is True


@pytest.mark.parametrize("method,path", [("post", "/api/setup/agree"), ("post", "/api/setup/copied")])
def test_a_phone_can_t_reach_the_new_parts(method, path):
    assert getattr(phone_client(), method)(path, json={"provider": "gemini"}).status_code == 403
