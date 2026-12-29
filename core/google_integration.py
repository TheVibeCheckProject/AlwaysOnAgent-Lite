"""Google Workspace Integration (Gmail & Calendar) for AlwaysOnAgent Lite."""
from __future__ import annotations

import base64
import datetime
import hashlib
import html
import json
import logging
import secrets
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from core.config import CONFIG_DIR, editing_config, load_config

logger = logging.getLogger("GoogleIntegration")

TOKEN_FILE = CONFIG_DIR / "google_token.json"
CREDENTIALS_FILE = CONFIG_DIR / "google_credentials.json"

# Strict read-only scopes
READONLY_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.readonly",
]


EXPIRED_MESSAGE = ("Google sign-in has expired, so I can't read Gmail or Calendar right now. Reconnect it under "
                   "Connections > Gmail and Google Calendar. If this keeps happening every week, open Audience in "
                   "your Google Cloud project and click Publish app.")


class GoogleSignInExpired(Exception):
    """Google refused to renew the sign-in (it expired or was revoked). Only signing in again fixes it."""


def is_google_enabled() -> bool:
    """Return True if Google integration is opted-in and configured."""
    cfg = load_config()
    return bool(cfg.get("integrations", {}).get("google", {}).get("enabled", False))


def is_google_connected() -> bool:
    """Return True if active Google credentials or token exist."""
    if not is_google_enabled():
        return False
    return TOKEN_FILE.exists()


def save_google_token(token_data: Dict[str, Any]) -> None:
    """Persist Google OAuth token dictionary to disk."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        json.dump(token_data, f, indent=2)


def get_stored_token() -> Optional[Dict[str, Any]]:
    """Retrieve stored Google OAuth token."""
    if TOKEN_FILE.exists():
        try:
            with open(TOKEN_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def get_oauth_client_info() -> Dict[str, Any]:
    """
    Resolve Google OAuth client information with strict priority:
    1. Built-in verified client from config `google_oauth.client_id` (or env vars GOOGLE_BUILTIN_CLIENT_ID / GOOGLE_CLIENT_ID)
    2. User-provided custom client in config `integrations.google.client_id`
    3. User uploaded credentials file `~/.alwayson_lite/google_credentials.json`
    """
    cfg = load_config()

    # 1. Check built-in verified client
    builtin_id = cfg.get("google_oauth", {}).get("client_id", "").strip()
    builtin_secret = cfg.get("google_oauth", {}).get("client_secret", "").strip()
    if builtin_id:
        return {
            "client_id": builtin_id,
            "client_secret": builtin_secret,
            "project_id": cfg.get("google_oauth", {}).get("project_id", ""),
            "is_builtin": True,
            "source": "builtin",
        }

    # 2. Check user-configured custom client in integrations
    user_id = cfg.get("integrations", {}).get("google", {}).get("client_id", "").strip()
    user_secret = cfg.get("integrations", {}).get("google", {}).get("client_secret", "").strip()
    if user_id:
        return {
            "client_id": user_id,
            "client_secret": user_secret,
            "project_id": cfg.get("integrations", {}).get("google", {}).get("project_id", ""),
            "is_builtin": False,
            "source": "custom",
        }

    # 3. Check credentials file
    if CREDENTIALS_FILE.exists():
        try:
            with open(CREDENTIALS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            client_data = data.get("installed") or data.get("web") or {}
            c_id = client_data.get("client_id", "").strip()
            c_secret = client_data.get("client_secret", "").strip()
            if c_id:
                return {
                    "client_id": c_id,
                    "client_secret": c_secret,
                    "project_id": client_data.get("project_id", ""),
                    "is_builtin": False,
                    "source": "credentials_file",
                }
        except Exception as e:
            logger.warning(f"Failed to read credentials file: {e}")

    return {
        "client_id": "",
        "client_secret": "",
        "project_id": "",
        "is_builtin": False,
        "source": "none",
    }


def save_client_credentials(client_id: str, client_secret: str, project_id: str = "") -> None:
    """Save user-provided custom OAuth client ID and Secret."""
    with editing_config() as cfg:
        google_cfg = cfg.setdefault("integrations", {}).setdefault("google", {})
        google_cfg["client_id"] = client_id.strip()
        google_cfg["client_secret"] = client_secret.strip()
        if project_id:
            google_cfg["project_id"] = project_id.strip()

    # Also write a standard credentials.json for library compatibility
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    cred_payload = {
        "installed": {
            "client_id": client_id.strip(),
            "client_secret": client_secret.strip(),
            "project_id": project_id.strip() or "alwayson-lite",
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
            "redirect_uris": ["http://localhost:8080/api/google/callback"],
        }
    }
    with open(CREDENTIALS_FILE, "w", encoding="utf-8") as f:
        json.dump(cred_payload, f, indent=2)


def save_credentials_file_content(content_str: str) -> Dict[str, Any]:
    """Parse, validate, and store uploaded Google client credentials JSON."""
    parsed = json.loads(content_str)
    client_info = parsed.get("installed") or parsed.get("web") or parsed
    client_id = client_info.get("client_id", "").strip()
    client_secret = client_info.get("client_secret", "").strip()
    project_id = client_info.get("project_id", "").strip()

    if not client_id:
        raise ValueError("Invalid credentials JSON: missing 'client_id'")

    save_client_credentials(client_id, client_secret, project_id)
    return {
        "client_id": client_id,
        "project_id": project_id,
        "status": "saved",
    }


def _expiry_text(expiry: Optional[datetime.datetime]) -> Optional[str]:
    """A token's expiry (naive UTC) the way google-auth reads it back: "2026-11-16T10:00:00Z"."""
    return expiry.strftime("%Y-%m-%dT%H:%M:%SZ") if expiry else None


def make_pkce_pair() -> Tuple[str, str]:
    """(code_verifier, code_challenge) for PKCE (RFC 7636): the sign-in can only be finished by whoever started it,
    so an authorization code caught on its way back (another program on this computer, say) is useless alone."""
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def generate_auth_url(redirect_uri: str, state: Optional[str] = None, code_challenge: Optional[str] = None) -> str:
    """Generate the Google OAuth consent URL with strictly read-only scopes."""
    client_info = get_oauth_client_info()
    client_id = client_info["client_id"]
    if not client_id:
        raise ValueError("No Google OAuth client ID configured. Please configure an OAuth client first.")

    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(READONLY_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    if state:
        params["state"] = state
    if code_challenge:
        params["code_challenge"] = code_challenge
        params["code_challenge_method"] = "S256"

    return f"https://accounts.google.com/o/oauth2/v2/auth?{urllib.parse.urlencode(params)}"


def exchange_code_for_token(code: str, redirect_uri: str, code_verifier: Optional[str] = None) -> Dict[str, Any]:
    """Exchange authorization code for tokens and persist to disk."""
    client_info = get_oauth_client_info()
    client_id = client_info["client_id"]
    client_secret = client_info["client_secret"]

    if not client_id:
        raise ValueError("No OAuth client ID available for token exchange.")

    form = {
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }
    if code_verifier:
        form["code_verifier"] = code_verifier
    data = urllib.parse.urlencode(form).encode("utf-8")

    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            token_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="replace")
        logger.error(f"Google token exchange failed: {err_msg}")
        raise RuntimeError(f"Token exchange failed: {err_msg}")

    # Standardize token payload
    token_dict = {
        "token": token_data.get("access_token"),
        "access_token": token_data.get("access_token"),
        "refresh_token": token_data.get("refresh_token"),
        "token_uri": "https://oauth2.googleapis.com/token",
        "client_id": client_id,
        "client_secret": client_secret,
        "scopes": READONLY_SCOPES,
        "expiry": _expiry_text(datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) +
                               datetime.timedelta(seconds=token_data.get("expires_in", 3600))),
    }

    save_google_token(token_dict)

    # Automatically enable Google integration in config
    with editing_config() as cfg:
        google = cfg.setdefault("integrations", {}).setdefault("google", {})
        google["enabled"] = True
        google.pop("signin_expired", None)

    return token_dict


def disconnect_google() -> None:
    """Disconnect Google account by clearing stored token and disabling in config."""
    if TOKEN_FILE.exists():
        try:
            TOKEN_FILE.unlink()
        except Exception:
            pass

    with editing_config() as cfg:
        google = cfg.setdefault("integrations", {}).setdefault("google", {})
        google["enabled"] = False
        google.pop("signin_expired", None)


def signin_expired() -> bool:
    return bool(load_config().get("integrations", {}).get("google", {}).get("signin_expired", False))


def _mark_expired() -> None:
    """The stored sign-in is dead: drop it, so nothing keeps retrying it, and remember why it's gone."""
    try:
        TOKEN_FILE.unlink(missing_ok=True)
    except OSError as e:
        logger.warning("Couldn't remove the expired Google token: %s", e)
    with editing_config() as cfg:
        cfg.setdefault("integrations", {}).setdefault("google", {})["signin_expired"] = True


def get_google_status() -> Dict[str, Any]:
    """Get rich Google Workspace integration status."""
    client_info = get_oauth_client_info()
    c_id = client_info["client_id"]
    preview = f"{c_id[:16]}...{c_id[-12:]}" if len(c_id) > 28 else c_id

    return {
        "enabled": is_google_enabled(),
        "connected": is_google_connected(),
        "has_token": TOKEN_FILE.exists(),
        "expired": signin_expired(),
        "has_client": bool(c_id),
        "is_builtin": client_info["is_builtin"],
        "client_source": client_info["source"],
        "client_id_preview": preview,
        "scopes": ["gmail.readonly", "calendar.readonly"],
    }


def _service(api: str, version: str):
    """A Google API client from the stored token, or None. When the access token has expired (after an hour) it's
    refreshed here and the new one saved, so it isn't refreshed again on every later call."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    token_data = get_stored_token()
    if not token_data:
        return None
    creds = Credentials.from_authorized_user_info(token_data)
    if not creds.valid and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            # invalid_grant: expired (7 days for an unpublished Cloud project) or revoked. Retrying can't fix it.
            logger.warning("Google sign-in expired: %s", e)
            _mark_expired()
            raise GoogleSignInExpired() from e
        token_data = {**token_data, "token": creds.token, "access_token": creds.token,
                      "expiry": _expiry_text(creds.expiry)}
        save_google_token(token_data)
    return build(api, version, credentials=creds, cache_discovery=False)


class GoogleClient:
    def __init__(self):
        self.enabled = is_google_enabled()

    def get_unread_emails(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Fetch unread emails from primary inbox."""
        if not is_google_connected():
            if is_google_enabled() and signin_expired():
                raise GoogleSignInExpired()
            return []

        try:
            service = _service("gmail", "v1")
            if service is None:
                return []

            resp = service.users().messages().list(userId="me", q="is:unread", maxResults=limit).execute()
            messages = resp.get("messages", [])

            results = []
            for m in messages:
                msg = service.users().messages().get(userId="me", id=m["id"], format="metadata").execute()
                headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
                results.append({
                    "id": m["id"],
                    "from": headers.get("From", "Unknown"),
                    "subject": headers.get("Subject", "(No Subject)"),
                    "date": headers.get("Date", ""),
                    "snippet": html.unescape(msg.get("snippet", "")),
                })
            return results
        except GoogleSignInExpired:
            raise
        except Exception as e:
            logger.warning(f"Error fetching unread emails: {e}")
            return []

    def search_emails(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Search Gmail messages with standard search syntax."""
        if not is_google_connected():
            if is_google_enabled() and signin_expired():
                raise GoogleSignInExpired()
            return []

        try:
            service = _service("gmail", "v1")
            if service is None:
                return []

            resp = service.users().messages().list(userId="me", q=query, maxResults=limit).execute()
            messages = resp.get("messages", [])

            results = []
            for m in messages:
                msg = service.users().messages().get(userId="me", id=m["id"], format="metadata").execute()
                headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
                results.append({
                    "id": m["id"],
                    "from": headers.get("From", "Unknown"),
                    "subject": headers.get("Subject", "(No Subject)"),
                    "date": headers.get("Date", ""),
                    "snippet": html.unescape(msg.get("snippet", "")),
                })
            return results
        except GoogleSignInExpired:
            raise
        except Exception as e:
            logger.warning(f"Error searching emails: {e}")
            return []

    def get_upcoming_events(self, days: int = 3, limit: int = 15) -> List[Dict[str, Any]]:
        """Fetch upcoming calendar events for the next N days."""
        if not is_google_connected():
            if is_google_enabled() and signin_expired():
                raise GoogleSignInExpired()
            return []

        try:
            service = _service("calendar", "v3")
            if service is None:
                return []

            now_utc = datetime.datetime.now(datetime.timezone.utc)
            time_max = now_utc + datetime.timedelta(days=max(1, days))

            events_result = service.events().list(
                calendarId="primary",
                timeMin=now_utc.isoformat(),
                timeMax=time_max.isoformat(),
                maxResults=limit,
                singleEvents=True,
                orderBy="startTime",
            ).execute()

            events = events_result.get("items", [])
            output = []
            for e in events:
                start = e.get("start", {}).get("dateTime") or e.get("start", {}).get("date")
                end = e.get("end", {}).get("dateTime") or e.get("end", {}).get("date")
                output.append({
                    "id": e.get("id"),
                    "title": e.get("summary", "(No Title)"),
                    "start": start,
                    "end": end,
                    "location": e.get("location", ""),
                    "description": e.get("description", "")[:200],
                })
            return output
        except GoogleSignInExpired:
            raise
        except Exception as e:
            logger.warning(f"Error fetching calendar events: {e}")
            return []
