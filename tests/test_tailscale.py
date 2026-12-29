"""Tests for reading Tailscale's status (core/tailscale.py) and the endpoints setup uses."""
from clients import local_client

from core import tailscale

RUNNING = {
    "BackendState": "Running",
    "AuthURL": "",
    "Self": {
        "HostName": "laptop",
        "DNSName": "laptop.tail1234.ts.net.",
        "OS": "windows",
        "TailscaleIPs": ["100.111.1.2", "fd7a:115c:a1e0::1"],
        "Online": True,
    },
    "Peer": {
        "a": {"HostName": "Old iPad", "OS": "iOS", "Online": False},
        "b": {"HostName": "Pixel", "OS": "android", "Online": True},
        "c": {"HostName": "server", "OS": "linux", "Online": True},
    },
}


def test_not_installed():
    s = tailscale.parse_status(None, installed=False)
    assert s["state"] == "not_installed"
    assert not s["running"] and s["phones"] == []


def test_installed_but_service_silent():
    assert tailscale.parse_status(None)["state"] == "not_running"


def test_running_finds_ipv4_name_and_phones_online_first():
    s = tailscale.parse_status(RUNNING)
    assert s["state"] == "running" and s["running"]
    assert s["ip"] == "100.111.1.2"
    assert s["dns_name"] == "laptop.tail1234.ts.net"
    assert [p["name"] for p in s["phones"]] == ["Pixel", "Old iPad"]     # computers aren't phones
    assert s["phones"][0]["online"] and not s["phones"][1]["online"]


def test_needs_login_and_stopped():
    login = tailscale.parse_status({"BackendState": "NeedsLogin", "AuthURL": "https://login.tailscale.com/a/x"})
    assert login["state"] == "needs_login" and login["auth_url"].startswith("https://")
    assert tailscale.parse_status({"BackendState": "Stopped"})["state"] == "stopped"


def test_companion_url_only_when_running():
    running = tailscale.parse_status(RUNNING)
    assert tailscale.get_companion_url(8080, "tok", running) == "http://100.111.1.2:8080/companion?token=tok"
    stopped = tailscale.parse_status({"BackendState": "Stopped"})
    assert tailscale.get_companion_url(8080, "tok", stopped) == ""


def test_pair_prefers_tailscale_and_falls_back_to_wifi(monkeypatch):
    client = local_client()
    client.post("/api/phone_access", json={"enabled": True})
    monkeypatch.setattr(tailscale, "get_status", lambda: tailscale.parse_status(RUNNING))
    data = client.get("/api/pair").json()
    assert data["anywhere"] and "100.111.1.2" in data["url"]
    assert data["qr_image"].startswith("data:image/png;base64,")
    assert data["tailscale"]["phones"][0]["name"] == "Pixel"

    monkeypatch.setattr(tailscale, "get_status", lambda: tailscale.parse_status(None, installed=False))
    data = client.get("/api/pair").json()
    assert not data["anywhere"] and data["url"] == data["wifi_url"]


def test_status_endpoint_only_passes_web_sign_in_links(monkeypatch):
    client = local_client()
    monkeypatch.setattr(tailscale, "get_status",
                        lambda: tailscale.parse_status({"BackendState": "NeedsLogin", "AuthURL": "file:///x"}))
    assert client.get("/api/tailscale/status").json()["auth_url"] == ""
    assert client.get("/api/tailscale/phone_qr").json()["url"] == tailscale.DOWNLOAD_URL
