"""Who may use Lite's server.

Lite listens on every network so a phone can reach it (Wi-Fi or Tailscale). The rules:
- This computer (loopback) is trusted: it's the desktop window.
- Anything else must show the pairing token. The phone gets it from the QR code (?token=...), and the server swaps it
  for a cookie, so the phone's later requests carry it without the page doing anything.
- A few things only this computer may do: quit the app, save setup, and hand over Google credentials.
- No website may call Lite from the user's browser: requests from another origin are refused, and only addresses
  Lite is really served at are accepted as the Host, which stops DNS-rebinding (a site renaming itself to 127.0.0.1).
"""
from __future__ import annotations

import ipaddress
import secrets
from typing import Optional
from urllib.parse import urlsplit

COOKIE = "lite_pair"
COOKIE_MAX_AGE = 365 * 24 * 3600

LOCAL_ONLY = {
    ("POST", "/api/shutdown"),
    ("POST", "/api/pair/reset"),
    ("POST", "/api/window/show"),
    ("POST", "/api/phone_access"),
    ("POST", "/api/onboarding/save"),
    ("POST", "/api/google/client_credentials"),
    ("POST", "/api/google/upload_credentials"),
    ("POST", "/api/google/connect"),
    ("GET", "/api/backup"),                 # everything Lite knows: never handed to a phone
    ("POST", "/api/backup/restore"),
    # Setup's guide reads this computer's screen and clipboard, and its status carries the new key
    ("GET", "/api/setup/guide"),
    ("POST", "/api/setup/guide/start"),
    ("GET", "/api/setup/guide/status"),
    ("POST", "/api/setup/guide/stop"),
    ("POST", "/api/setup/agree"),
    ("GET", "/api/plane/tour"),
    ("POST", "/api/plane/tour"),
    ("POST", "/api/setup/copied"),
    ("GET", "/api/voice"),
    ("GET", "/api/report"),                 # what they last asked for help with
    ("POST", "/api/report"),                # sends it
    ("POST", "/api/report/email"),          # opens their own email program
    ("POST", "/api/voice/try"),
}


def is_loopback(client_host: Optional[str]) -> bool:
    try:
        return ipaddress.ip_address(client_host or "").is_loopback
    except ValueError:
        return False


def _split_host(host_header: str) -> str:
    """The host name of a Host header, without its port: "[::1]:8080" -> "::1", "a.ts.net:80" -> "a.ts.net"."""
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        return host[1:host.find("]")] if "]" in host else ""
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def host_ok(host_header: str) -> bool:
    """Lite is served at an IP address (127.0.0.1, the Wi-Fi address, the Tailscale address), at localhost, or at a
    Tailscale name (*.ts.net). Any other name means a website pointed its own domain at this computer."""
    host = _split_host(host_header)
    if not host:
        return False
    if host == "localhost" or host.endswith(".ts.net"):
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def origin_ok(origin: Optional[str], host_header: str) -> bool:
    """A request with no Origin (typed address, Lite's own GETs) is fine; one with an Origin must come from the same
    address it's sent to. "null" (sandboxed pages, files) is refused."""
    if origin is None:
        return True
    parts = urlsplit(origin)
    return parts.scheme in ("http", "https") and parts.netloc.lower() == (host_header or "").strip().lower()


def token_ok(given: Optional[str], expected: Optional[str]) -> bool:
    if not given or not expected:
        return False
    return secrets.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


LOCKED_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Scan to connect</title>
<style>
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px; box-sizing: border-box;
         background: #0f111a; color: #e5e7eb; font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
  .card { max-width: 380px; text-align: center; }
  h1 { font-size: 1.3rem; margin: 0 0 8px; }
  p { color: #9ca3af; margin: 0; }
</style></head>
<body><div class="card">
  <h1>This assistant is private</h1>
  <p>To connect your phone, open <b>Connect Phone</b> on your computer and scan the code with your phone's camera.</p>
</div></body></html>
"""
