"""Tests for network discovery and QR generation."""
from core.network import get_local_ip, get_pairing_url, generate_qr_base64


def test_get_local_ip():
    ip = get_local_ip()
    assert isinstance(ip, str)
    assert len(ip.split(".")) == 4


def test_get_pairing_url():
    url = get_pairing_url(host="192.168.1.50", port=8080, token="abc123token")
    assert url == "http://192.168.1.50:8080/companion?token=abc123token"


def test_generate_qr_base64():
    qr = generate_qr_base64("http://192.168.1.50:8080/companion")
    assert qr.startswith("data:image/png;base64,")
    assert len(qr) > 100
