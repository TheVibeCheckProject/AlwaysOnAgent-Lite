"""Who may use Lite's server (server/security.py): this computer, a paired phone, and nobody else."""
from clients import local_client, phone_client

from core.config import load_config
from server import security


def token():
    return load_config()["pair_token"]


# ---------------- the rules on their own ----------------

def test_hosts_lite_is_really_served_at():
    for ok in ("127.0.0.1:8080", "localhost:8080", "[::1]:8080", "192.168.1.20:8080", "100.111.1.2:8080",
               "laptop.tail1234.ts.net", "LAPTOP.tail1234.ts.net:8080"):
        assert security.host_ok(ok), ok
    for bad in ("", "evil.example.com", "evil.example.com:8080", "127.0.0.1.evil.com", "ts.net.evil.com:8080"):
        assert not security.host_ok(bad), bad


def test_origin_must_match_the_address():
    assert security.origin_ok(None, "127.0.0.1:8080")
    assert security.origin_ok("http://127.0.0.1:8080", "127.0.0.1:8080")
    assert not security.origin_ok("http://127.0.0.1:8081", "127.0.0.1:8080")
    assert not security.origin_ok("https://evil.example.com", "127.0.0.1:8080")
    assert not security.origin_ok("null", "127.0.0.1:8080")


def test_token_comparison():
    assert security.token_ok("abc", "abc")
    assert not security.token_ok("abd", "abc")
    assert not security.token_ok("", "")
    assert not security.token_ok(None, "abc")


def test_loopback():
    assert security.is_loopback("127.0.0.1") and security.is_loopback("::1")
    assert not security.is_loopback("192.168.1.5") and not security.is_loopback("testclient")


# ---------------- through the server ----------------

def test_this_computer_needs_no_token():
    assert local_client().get("/api/status").status_code == 200


def test_no_cors_for_websites():
    r = local_client().get("/api/memories", headers={"Origin": "https://evil.example.com"})
    assert r.status_code == 403
    assert "access-control-allow-origin" not in r.headers


def test_website_cant_post_to_lite_in_your_browser():
    r = local_client().post("/api/shutdown", headers={"Origin": "https://evil.example.com"})
    assert r.status_code == 403


def test_dns_rebinding_name_refused():
    r = local_client().get("/api/memories", headers={"Host": "evil.example.com:8080"})
    assert r.status_code == 421


def test_phone_without_token_is_locked_out():
    phone = phone_client()
    assert phone.get("/api/memories").status_code == 401
    page = phone.get("/companion")
    assert page.status_code == 401 and "Connect Phone" in page.text
    assert phone.get("/api/messages", params={"token": "wrong"}).status_code == 401


def test_phone_static_files_need_no_token():
    assert phone_client().get("/static/css/style.css").status_code == 200


def test_scanning_the_code_pairs_the_phone_with_a_cookie():
    phone = phone_client()
    r = phone.get("/companion", params={"token": token()})
    assert r.status_code == 303 and r.headers["location"] == "/companion"     # the token leaves the address bar
    assert security.COOKIE in r.cookies
    assert "httponly" in r.headers["set-cookie"].lower()
    # From then on the cookie is enough
    assert phone.get("/companion").status_code == 200
    assert phone.get("/api/status").status_code == 200


def test_phone_cant_do_computer_only_things():
    phone = phone_client()
    phone.get("/companion", params={"token": token()})
    assert phone.post("/api/shutdown").status_code == 403
    assert phone.post("/api/onboarding/save", json={}).status_code == 403


def test_google_callback_needs_lites_own_sign_in():
    r = local_client().get("/api/google/callback", params={"code": "someone-elses", "state": "made-up"})
    assert r.status_code == 400


def test_frames_refused():
    assert local_client().get("/").headers["x-frame-options"] == "DENY"


def test_disconnect_all_phones():
    phone = phone_client()
    phone.get("/companion", params={"token": token()})
    assert phone.get("/api/status").status_code == 200
    assert phone.post("/api/pair/reset").status_code == 403            # a phone can't do it
    old = token()
    assert local_client().post("/api/pair/reset").status_code == 200   # the computer can
    assert token() != old
    assert phone.get("/api/status").status_code == 401                 # the old cookie stopped working


def test_stored_text_is_never_html_in_the_app():
    from pathlib import Path

    app_js = (Path(__file__).resolve().parent.parent / "static" / "js" / "app.js").read_text(encoding="utf-8")
    for raw in ("${t.title}", "${t.description}", "${m.fact}", "${n.title}", 'href="$2"'):
        assert raw not in app_js, raw


def test_only_this_computer_can_bring_the_window_up():
    phone = phone_client()
    phone.get("/companion", params={"token": token()})
    assert phone.post("/api/window/show").status_code == 403
    assert local_client().post("/api/window/show").json() == {"shown": False}     # no window in tests


def test_phone_access_is_off_until_turned_on_and_only_here():
    from core.config import DEFAULT_CONFIG

    assert DEFAULT_CONFIG["phone_access"] is False
    local = local_client()
    local.post("/api/phone_access", json={"enabled": False})
    assert local.get("/api/pair").json() == {"enabled": False}          # no code while it's off

    phone = phone_client()
    phone.get("/companion", params={"token": token()})
    assert phone.post("/api/phone_access", json={"enabled": True}).status_code == 403

    assert local.post("/api/phone_access", json={"enabled": True}).json() == {"enabled": True}
    data = local.get("/api/pair").json()
    assert data["enabled"] and data["qr_image"].startswith("data:image/png")
