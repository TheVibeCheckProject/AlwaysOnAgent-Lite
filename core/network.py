"""Local network discovery and QR code generation for Phone Pairing."""
from __future__ import annotations

import base64
import io
import socket
from typing import Optional
import qrcode


def get_local_ip() -> str:
    """Find the local LAN IP address of this machine."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Does not actually send data; chooses route interface
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip


def get_pairing_url(host: Optional[str] = None, port: int = 8080, token: str = "") -> str:
    """Generate the full companion URL to access this agent from a mobile browser."""
    ip = host if host and host != "0.0.0.0" else get_local_ip()
    base = f"http://{ip}:{port}/companion"
    if token:
        base += f"?token={token}"
    return base


def generate_qr_base64(url: str) -> str:
    """Generate a base64-encoded PNG data URI for a given URL."""
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(url)
    qr.make(fit=True)

    img = qr.make_image(fill_color="#000000", back_color="#ffffff")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    b64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64}"


def port_is_free(port: int) -> bool:
    """Whether nothing is using this port on this computer. Both addresses are tried: Windows lets a program have
    127.0.0.1 to itself while another one has the port everywhere else, and then either could get the page."""
    for host in ("127.0.0.1", "0.0.0.0"):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
            except OSError:
                return False
    return True
