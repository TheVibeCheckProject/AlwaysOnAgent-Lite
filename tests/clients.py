"""Test clients that come from a chosen address: this computer (127.0.0.1) or a phone on the network.

Starlette's TestClient always reports its address as "testclient", and the server trusts only this computer without
the pairing token, so tests say where they're calling from.
"""
from fastapi.testclient import TestClient

from server.app import app


def _from(ip: str):
    async def asgi(scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope = dict(scope, client=(ip, 50000))
        await app(scope, receive, send)

    return asgi


def local_client() -> TestClient:
    """The desktop window: on this computer, at the address it's served from."""
    return TestClient(_from("127.0.0.1"), base_url="http://127.0.0.1:8080")


def phone_client(host: str = "100.101.102.103") -> TestClient:
    """A phone on the Wi-Fi or Tailscale, opening the computer at `host`. Doesn't follow redirects, so the pairing
    redirect can be checked."""
    return TestClient(_from("100.64.0.7"), base_url=f"http://{host}:8080", follow_redirects=False)
