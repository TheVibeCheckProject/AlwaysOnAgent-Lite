"""Tests for Google Workspace OAuth acquisition flow and dual client architecture."""
import json
import pytest
from clients import local_client
from core.config import load_config, save_config
from core.google_integration import (
    get_oauth_client_info,
    generate_auth_url,
    save_client_credentials,
    TOKEN_FILE,
    CREDENTIALS_FILE,
    READONLY_SCOPES,
)

client = local_client()


@pytest.fixture(autouse=True)
def clean_google_state():
    """Ensure clean config and files for each test."""
    cfg = load_config()
    cfg["google_oauth"] = {"client_id": "", "client_secret": ""}
    cfg.setdefault("integrations", {}).setdefault("google", {})["client_id"] = ""
    cfg.setdefault("integrations", {}).setdefault("google", {})["client_secret"] = ""
    cfg.setdefault("integrations", {}).setdefault("google", {})["enabled"] = False
    save_config(cfg)
    if TOKEN_FILE.exists():
        TOKEN_FILE.unlink()
    if CREDENTIALS_FILE.exists():
        CREDENTIALS_FILE.unlink()
    yield
    if TOKEN_FILE.exists():
        TOKEN_FILE.unlink()
    if CREDENTIALS_FILE.exists():
        CREDENTIALS_FILE.unlink()


def test_oauth_client_resolution_none():
    info = get_oauth_client_info()
    assert info["source"] == "none"
    assert not info["is_builtin"]
    assert info["client_id"] == ""


def test_oauth_client_resolution_builtin():
    cfg = load_config()
    cfg["google_oauth"] = {
        "client_id": "builtin-test-client.apps.googleusercontent.com",
        "client_secret": "builtin-secret",
    }
    save_config(cfg)

    info = get_oauth_client_info()
    assert info["is_builtin"] is True
    assert info["source"] == "builtin"
    assert "builtin-test-client" in info["client_id"]


def test_oauth_client_resolution_user_custom():
    cfg = load_config()
    cfg.setdefault("integrations", {}).setdefault("google", {})["client_id"] = "custom-user.apps.googleusercontent.com"
    cfg.setdefault("integrations", {}).setdefault("google", {})["client_secret"] = "custom-secret"
    save_config(cfg)

    info = get_oauth_client_info()
    assert info["is_builtin"] is False
    assert info["source"] == "custom"
    assert "custom-user" in info["client_id"]


def test_generate_auth_url_strictly_readonly():
    save_client_credentials("my-client-id.apps.googleusercontent.com", "my-secret")
    url = generate_auth_url("http://localhost:8080/api/google/callback")

    assert "accounts.google.com/o/oauth2/v2/auth" in url
    assert "my-client-id.apps.googleusercontent.com" in url
    # Ensure read-only scopes are strictly included
    assert "gmail.readonly" in url
    assert "calendar.readonly" in url
    # Ensure write scopes are NOT included
    assert "gmail.modify" not in url
    assert "calendar.events" not in url


def test_api_google_status_endpoint():
    resp = client.get("/api/google/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "connected" in data
    assert "has_client" in data
    assert "is_builtin" in data
    assert data["scopes"] == ["gmail.readonly", "calendar.readonly"]


def test_api_google_client_credentials_endpoint():
    payload = {
        "client_id": "test-endpoint-id.apps.googleusercontent.com",
        "client_secret": "test-secret-123",
        "project_id": "my-test-proj",
    }
    resp = client.post("/api/google/client_credentials", json=payload)
    assert resp.status_code == 200
    assert resp.json()["status"] == "saved"

    status_resp = client.get("/api/google/status").json()
    assert status_resp["has_client"] is True
    assert "test-endpoint-id" in status_resp["client_id_preview"]


def test_api_google_upload_credentials_json():
    mock_json = json.dumps({
        "installed": {
            "client_id": "uploaded-json-id.apps.googleusercontent.com",
            "client_secret": "uploaded-secret",
            "project_id": "upload-proj",
        }
    })
    resp = client.post("/api/google/upload_credentials", json={"content": mock_json})
    assert resp.status_code == 200
    assert resp.json()["client_id"] == "uploaded-json-id.apps.googleusercontent.com"

    status_resp = client.get("/api/google/status").json()
    assert status_resp["has_client"] is True


def test_api_google_auth_url_endpoint():
    # When no client is configured, should return 400
    bad_resp = client.get("/api/google/auth_url")
    assert bad_resp.status_code == 400

    # Configure client
    save_client_credentials("valid-id.apps.googleusercontent.com", "valid-secret")
    good_resp = client.get("/api/google/auth_url")
    assert good_resp.status_code == 200
    data = good_resp.json()
    assert "accounts.google.com" in data["auth_url"]
    assert "gmail.readonly" in data["auth_url"]


def test_api_google_connect_and_disconnect():
    token_payload = {
        "token": "mock-access-token",
        "refresh_token": "mock-refresh-token",
        "scopes": READONLY_SCOPES,
    }
    connect_resp = client.post("/api/google/connect", json=token_payload)
    assert connect_resp.status_code == 200

    status = client.get("/api/google/status").json()
    assert status["connected"] is True
    assert status["has_token"] is True

    # Disconnect
    disc_resp = client.post("/api/google/disconnect")
    assert disc_resp.status_code == 200
    status_after = client.get("/api/google/status").json()
    assert status_after["connected"] is False
    assert status_after["has_token"] is False
