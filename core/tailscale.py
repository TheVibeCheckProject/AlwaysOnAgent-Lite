"""Tailscale: reach Lite from your phone anywhere, not just on the same Wi-Fi.

Tailscale is a free app that puts your computer and your phone on a private network of their own (a "tailnet"), so
the phone can open Lite at this computer's Tailscale address from anywhere. Nothing here installs or changes
Tailscale: Lite only reads `tailscale status --json` to see how far setup has got (installed, signed in, a phone
joined) and which address to put in the phone's QR code. The traffic between the two is encrypted by Tailscale.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

DOWNLOAD_URL = "https://tailscale.com/download"     # picks the right download for whatever device opens it

# Where the installers put the command-line tool when it isn't on PATH
_KNOWN_PATHS = {
    "win32": [r"C:\Program Files\Tailscale\tailscale.exe", r"C:\Program Files (x86)\Tailscale\tailscale.exe"],
    "darwin": ["/Applications/Tailscale.app/Contents/MacOS/Tailscale", "/usr/local/bin/tailscale",
               "/opt/homebrew/bin/tailscale"],
}

PHONE_OSES = {"ios", "android"}


def find_cli() -> Optional[str]:
    """The tailscale command-line tool, or None if Tailscale isn't installed."""
    found = shutil.which("tailscale")
    if found:
        return found
    for path in _KNOWN_PATHS.get(sys.platform, []):
        if Path(path).exists():
            return path
    return None


def _run_status(cli: str) -> Optional[Dict[str, Any]]:
    """`tailscale status --json`, or None if it couldn't be read (Tailscale's service not started yet, and so on)."""
    kwargs: Dict[str, Any] = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW      # no console window flashing up from the app
    try:
        out = subprocess.run([cli, "status", "--json"], capture_output=True, text=True, timeout=6, **kwargs)
        return json.loads(out.stdout) if out.stdout.strip() else None
    except Exception:
        return None


def parse_status(data: Optional[Dict[str, Any]], installed: bool = True) -> Dict[str, Any]:
    """What setup and the Connect Phone tab need to know, from `tailscale status --json`.

    state is one of: "not_installed", "not_running" (installed, but its service didn't answer), "needs_login",
    "stopped" (signed in but switched off), "starting", "running".
    """
    result: Dict[str, Any] = {
        "installed": installed,
        "state": "not_installed" if not installed else "not_running",
        "running": False,
        "ip": "",
        "dns_name": "",
        "auth_url": "",
        "phones": [],
    }
    if not installed or not data:
        return result

    backend = str(data.get("BackendState") or "")
    result["state"] = {
        "Running": "running",
        "NeedsLogin": "needs_login",
        "NeedsMachineAuth": "needs_login",
        "Stopped": "stopped",
        "Starting": "starting",
    }.get(backend, "not_running")
    result["running"] = result["state"] == "running"
    result["auth_url"] = str(data.get("AuthURL") or "")

    me = data.get("Self") or {}
    ipv4 = [ip for ip in (me.get("TailscaleIPs") or data.get("TailscaleIPs") or []) if "." in ip]
    result["ip"] = ipv4[0] if ipv4 else ""
    result["dns_name"] = str(me.get("DNSName") or "").rstrip(".")

    phones: List[Dict[str, Any]] = []
    for peer in (data.get("Peer") or {}).values():
        if str(peer.get("OS") or "").lower() in PHONE_OSES:
            phones.append({
                "name": peer.get("HostName") or "your phone",
                "os": str(peer.get("OS")).lower(),
                "online": bool(peer.get("Online")),
            })
    phones.sort(key=lambda p: not p["online"])         # an online phone first
    result["phones"] = phones
    return result


def get_status() -> Dict[str, Any]:
    cli = find_cli()
    if not cli:
        return parse_status(None, installed=False)
    return parse_status(_run_status(cli))


def get_companion_url(port: int, token: str = "", status: Optional[Dict[str, Any]] = None) -> str:
    """The phone link at this computer's Tailscale address (works anywhere the phone has Tailscale on), or "" if
    Tailscale isn't running here."""
    status = status if status is not None else get_status()
    if not status.get("running") or not status.get("ip"):
        return ""
    url = f"http://{status['ip']}:{port}/companion"
    return f"{url}?token={token}" if token else url
