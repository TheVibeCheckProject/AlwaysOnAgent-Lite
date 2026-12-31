"""FastAPI Application Server for AlwaysOnAgent Lite."""
from __future__ import annotations

import html
import logging
import os
import secrets
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from starlette.background import BackgroundTask
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core.agent import Agent
from core.config import CONFIG_DIR, editing_config, is_onboarded, load_config
from core.google_integration import (
    GoogleClient,
    disconnect_google,
    exchange_code_for_token,
    generate_auth_url,
    make_pkce_pair,
    get_google_status,
    get_oauth_client_info,
    is_google_connected,
    is_google_enabled,
    save_client_credentials,
    save_credentials_file_content,
    save_google_token,
    signin_expired,
)
from core.llm import LiteLLM
from core import backup, updates
from core.version import __version__
from core.local_files import (
    get_recent_documents,
    is_local_files_enabled,
    search_documents,
)
from core.memory import MemoryDB
from core import report, voice
from core.my_lessons import Lessons, aliases
from core.network import generate_qr_base64, get_pairing_url
from core.ollama_installer import (
    DEFAULT_EMBED_MODEL,
    is_model_available,
    is_ollama_running,
    setup_semantic_memory,
)
from core.proactive import ProactiveEngine, is_proactive_enabled
from core.reminders import ReminderWatcher
from core import tailscale
from server import security

logger = logging.getLogger("AlwaysOnServer")

# Robust Static Directory Resolution (supports local repo, pip install, and pyinstaller)
def resolve_static_dir() -> Path:
    import sys
    # 1. PyInstaller bundled executable
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        p = Path(sys._MEIPASS) / "static"
        if p.exists():
            return p
    # 2. Local development checkout / run_desktop.bat
    local_p = Path(__file__).resolve().parent.parent / "static"
    if local_p.exists() and (local_p / "index.html").exists():
        return local_p
    # 3. Top-level site-packages/static (pip install)
    try:
        import site
        for sp in site.getsitepackages():
            candidate = Path(sp) / "static"
            if (candidate / "index.html").exists():
                return candidate
    except Exception:
        pass
    return local_p

STATIC_DIR = resolve_static_dir()

app = FastAPI(title="AlwaysOnAgent Lite", version=__version__)



@app.middleware("http")
async def guard(request: Request, call_next):
    """Who may use the server (server/security.py): this computer, or a phone with the pairing token. No CORS on
    purpose: no website may read from Lite in the user's browser."""
    host = request.headers.get("host", "")
    if not security.host_ok(host):
        return JSONResponse({"detail": "Unknown address."}, status_code=421)
    if not security.origin_ok(request.headers.get("origin"), host):
        return JSONResponse({"detail": "Requests from other websites aren't allowed."}, status_code=403)

    client = request.client.host if request.client else ""
    path = request.url.path
    from_url = None
    if not security.is_loopback(client) and not path.startswith("/static/"):
        if (request.method, path) in security.LOCAL_ONLY:
            return JSONResponse({"detail": "This can only be done on the computer Lite runs on."}, status_code=403)
        expected = load_config().get("pair_token", "")
        from_url = request.query_params.get("token")
        given = from_url or request.cookies.get(security.COOKIE)
        if not security.token_ok(given, expected):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Scan the code under Connect Phone to use this."}, status_code=401)
            return HTMLResponse(security.LOCKED_PAGE, status_code=401)
        if from_url and request.method == "GET" and not path.startswith("/api/"):
            # Just scanned: keep the token as a cookie and show a clean address, so it isn't left in history
            response = RedirectResponse(path, status_code=303)
            _set_pair_cookie(response, from_url)
            return response

    response = await call_next(request)
    if from_url:
        _set_pair_cookie(response, from_url)
    response.headers.setdefault("X-Frame-Options", "DENY")          # no website can frame Lite and trick clicks
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response


def _set_pair_cookie(response, token: str) -> None:
    response.set_cookie(security.COOKIE, token, max_age=security.COOKIE_MAX_AGE, httponly=True, samesite="lax")


# Endpoints are plain `def`, not `async def`, on purpose: they block (the LLM, files, Ollama, Tailscale, SQLite), and
# FastAPI runs a plain `def` in its thread pool. As `async def` they ran on the event loop, so one chat (up to minutes
# of LLM calls) froze every other request, including /api/window/show, which run.py uses to spot a running copy.

# Global instances
memory = MemoryDB()
cfg = load_config()
llm = LiteLLM(
    gemini_key=cfg.get("gemini_api_key", ""),
    groq_key=cfg.get("groq_api_key", ""),
)
agent = Agent(memory=memory, llm=llm, config=cfg)
google_client = GoogleClient()

# Proactive background engine
proactive_engine = ProactiveEngine(memory=memory)
proactive_engine.start(interval_seconds=120)
# Reminders go off on time (the proactive loop is every 2 minutes); run.py adds the desktop notification
reminder_watcher = ReminderWatcher(memory=memory)
reminder_watcher.start(delay_seconds=5)


def _setup_semantic_memory() -> None:
    """Installs Ollama and the model (core/ollama_installer.py), then embeds every memory saved before semantic
    memory was on, so semantic search can find those too."""
    result = setup_semantic_memory()
    if result.get("success"):
        added = memory.backfill_embeddings()
        logger.info("Semantic memory ready; embedded %d earlier memories", added)
    else:
        logger.warning("Semantic memory setup failed: %s", result.get("error"))


def _start_semantic_setup() -> None:
    threading.Thread(target=_setup_semantic_memory, name="semantic-setup", daemon=True).start()


if cfg.get("use_semantic_memory"):
    # Memories saved while Ollama was down never got embeddings; catch up in the background
    threading.Thread(target=memory.backfill_embeddings, name="embed-backfill", daemon=True).start()


# Pydantic models for API
class ChatRequest(BaseModel):
    message: str
    source: str = "desktop"


class ApprovalRequest(BaseModel):
    allow: bool


class TestKeyRequest(BaseModel):
    provider: str
    key: str


class OnboardingRequest(BaseModel):
    user_name: str
    assistant_name: str = "Nova"
    gemini_api_key: str = ""
    groq_api_key: str = ""
    theme: str = "dark"
    use_semantic_memory: bool = False


class MemoryCreateRequest(BaseModel):
    fact: str
    category: str = "general"


class NoteCreateRequest(BaseModel):
    title: str
    content: str


class TaskCreateRequest(BaseModel):
    title: str
    description: str = ""
    priority: str = "medium"
    due_date: str = ""


class OpenLoopCreateRequest(BaseModel):
    subject: str
    details: str = ""
    check_after_hours: float = 24.0


class ReminderChangeRequest(BaseModel):
    message: Optional[str] = None
    trigger_at: Optional[float] = None          # seconds, as time.time()


class SettingsUpdateRequest(BaseModel):
    user_name: Optional[str] = None
    assistant_name: Optional[str] = None
    gemini_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    minimize_to_tray: Optional[bool] = None
    check_for_updates: Optional[bool] = None
    point_me: Optional[Dict[str, Any]] = None


class IntegrationToggleRequest(BaseModel):
    enabled: bool


class GoogleClientCredentialsRequest(BaseModel):
    client_id: str
    client_secret: str
    project_id: Optional[str] = ""


class GoogleCredentialsJsonRequest(BaseModel):
    content: str


# ---------------- Status & Core Endpoints ----------------

@app.get("/api/status")
def get_status(request: Request):
    current_cfg = load_config()
    onboarded = is_onboarded(current_cfg)
    return {
        # False on a paired phone: the page hides what only works on the computer (backup, restore)
        "on_this_computer": security.is_loopback(request.client.host if request.client else ""),
        "status": "online",
        "onboarded": onboarded,
        "user_name": current_cfg.get("user_name", "Friend"),
        "assistant_name": current_cfg.get("assistant_name", "Nova"),
        "has_gemini": bool(current_cfg.get("gemini_api_key")),
        "has_groq": bool(current_cfg.get("groq_api_key")),
        "primary_model": current_cfg.get("primary_model", "gemini-3.5-flash-lite"),
        "use_semantic_memory": current_cfg.get("use_semantic_memory", False),
        "minimize_to_tray": current_cfg.get("minimize_to_tray", True),
        "check_for_updates": current_cfg.get("check_for_updates", True),
        "version": __version__,
        "point_me": current_cfg.get("point_me", {"enabled": True, "hotkey": "ctrl+alt+space", "agreed": False}),
        # The shortcut that works right now, which may be a spare one; empty when there's none. None: no plane here
        "plane_keys": plane_hook.keys() if plane_hook is not None else None,
        "total_messages": memory.count_messages(),
        "total_memories": len(memory.get_all_memories()),
        "total_tasks": len(memory.list_tasks(status="pending")),
        "total_loops": len(memory.list_open_loops(status="open")),
    }


# ---------------- Integrations Hub ----------------

@app.get("/api/integrations")
def get_integrations():
    """What the assistant may use (the Connections screen), each in plain words and with whether it's on."""
    current_cfg = load_config()
    integrations_cfg = current_cfg.get("integrations", {})
    name = current_cfg.get("assistant_name") or "Nova"

    smarter = current_cfg.get("use_semantic_memory", False)
    # Ollama may be on this computer for something else: that alone doesn't make this "On"
    ready = smarter and is_ollama_running() and is_model_available(DEFAULT_EMBED_MODEL)

    return {
        "integrations": [
            {
                "id": "google",
                "name": "Gmail and Google Calendar",
                "description": f"{name} can read your unread email and upcoming events, and tell you what matters today. "
                               "It can't send, delete or change anything. What it reads goes to your AI provider, so it "
                               "can answer you.",
                "enabled": integrations_cfg.get("google", {}).get("enabled", False),
                "status": ("Connected" if is_google_connected()
                           else "Sign-in expired" if is_google_enabled() and signin_expired() else "Not connected"),
            },
            {
                "id": "local_files",
                "name": "Files on this computer",
                "description": f"{name} can find and read files in your Documents, Desktop and Downloads. What it reads "
                               "goes to your AI provider, so it can answer you.",
                "enabled": integrations_cfg.get("local_files", {}).get("enabled", False),
                "status": "On" if is_local_files_enabled() else "Off",
            },
            {
                "id": "proactive",
                "name": "Keeping an eye on things",
                "description": f"{name} remembers what you're waiting on, like a reply or a deadline, checks for news in "
                               "the background, and tells you.",
                "enabled": integrations_cfg.get("proactive", {}).get("enabled", True),
                "status": "On" if is_proactive_enabled() else "Off",
            },
            {
                "id": "semantic_memory",
                "name": "Smarter memory",
                "description": f"Tell {name} you got a puppy, and it knows you have a dog. This uses Ollama, a free "
                               "program that runs on this computer. Turning it on installs it.",
                "enabled": smarter,
                "status": "On" if ready else "Setting up" if smarter else "Off",
            },
        ]
    }


INTEGRATIONS = {"semantic_memory", "google", "local_files", "proactive"}


@app.post("/api/integrations/{name}")
def toggle_integration(name: str, req: IntegrationToggleRequest):
    """Turns an integration on or off. Only the switch: an integration's other settings (Google's OAuth client, say)
    have their own endpoints, some for this computer only, so a free-form `config` here would get around those."""
    if name not in INTEGRATIONS:
        raise HTTPException(status_code=404, detail=f"No integration called {name!r}.")
    with editing_config() as current_cfg:
        if name == "semantic_memory":
            current_cfg["use_semantic_memory"] = req.enabled
        else:
            current_cfg.setdefault("integrations", {}).setdefault(name, {})["enabled"] = req.enabled
    if name == "semantic_memory" and req.enabled:
        _start_semantic_setup()
    agent.reload_config()
    return {"status": "updated", "integration": name, "enabled": req.enabled}


# ---------------- Google Workspace OAuth Acquisition Flow ----------------

@app.get("/api/google/status")
def get_google_integration_status():
    """Return status of Google Workspace integration and OAuth client."""
    return get_google_status()


# One-time values handed to Google with each sign-in and checked when it comes back (/api/google/callback):
# state -> (PKCE code verifier, when it was made). Old ones expire, and there are never more than a few dozen.
_oauth_states: Dict[str, tuple] = {}
_oauth_lock = threading.Lock()
OAUTH_STATE_TTL_S = 15 * 60
OAUTH_STATE_MAX = 32


def _new_oauth_state() -> tuple:
    """(state, code_challenge) for a new sign-in."""
    verifier, challenge = make_pkce_pair()
    state = secrets.token_urlsafe(24)
    now = time.time()
    with _oauth_lock:
        for old in [k for k, (_, made) in _oauth_states.items() if now - made > OAUTH_STATE_TTL_S]:
            del _oauth_states[old]
        while len(_oauth_states) >= OAUTH_STATE_MAX:
            del _oauth_states[next(iter(_oauth_states))]          # the oldest
        _oauth_states[state] = (verifier, now)
    return state, challenge


def _take_oauth_state(state: Optional[str]) -> Optional[str]:
    """The PKCE verifier for a state Lite handed out (once, and only if it's still fresh), or None."""
    if not state:
        return None
    with _oauth_lock:
        entry = _oauth_states.pop(state, None)
    if entry is None or time.time() - entry[1] > OAUTH_STATE_TTL_S:
        return None
    return entry[0]


@app.get("/api/google/auth_url")
def get_google_auth_url(request: Request, redirect_uri: Optional[str] = None):
    """Generate Google OAuth consent URL with read-only scopes."""
    client_info = get_oauth_client_info()
    if not client_info.get("client_id"):
        raise HTTPException(
            status_code=400,
            detail="No OAuth client configured. Please configure an OAuth client ID first."
        )

    # Default redirect uri to local app callback
    if not redirect_uri:
        base_url = str(request.base_url).rstrip("/")
        redirect_uri = f"{base_url}/api/google/callback"

    try:
        state, challenge = _new_oauth_state()
        url = generate_auth_url(redirect_uri=redirect_uri, state=state, code_challenge=challenge)
        return {
            "auth_url": url,
            "redirect_uri": redirect_uri,
            "is_builtin": client_info.get("is_builtin", False),
            "scopes": ["gmail.readonly", "calendar.readonly"],
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/google/callback")
def google_oauth_callback(
    request: Request,
    code: Optional[str] = None,
    error: Optional[str] = None,
    state: Optional[str] = None,
):
    """Handle OAuth redirect from Google, exchange code for token, and return confirmation."""
    if error:
        return HTMLResponse(
            content=f"""
            <!DOCTYPE html>
            <html>
            <head><title>Google Authorization Failed</title>
            <style>
              body {{ background: #0d0f1a; color: #f87171; font-family: sans-serif; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }}
              .card {{ background: #171a2e; border: 1px solid rgba(239, 68, 68, 0.4); border-radius: 12px; padding: 32px; max-width: 440px; text-align: center; }}
            </style>
            </head>
            <body>
              <div class="card">
                <h2>❌ Google Authorization Cancelled</h2>
                <p style="color: #94a3b8;">{html.escape(error)}</p>
                <button onclick="window.close()" style="background: #374151; color: white; border: none; padding: 8px 16px; border-radius: 6px; cursor: pointer;">Close Window</button>
              </div>
            </body>
            </html>
            """,
            status_code=400
        )

    if not code:
        raise HTTPException(status_code=400, detail="Missing authorization code.")
    verifier = _take_oauth_state(state)
    if verifier is None:
        raise HTTPException(status_code=400, detail="This sign-in didn't start from Lite. Try Connect Google again.")

    base_url = str(request.base_url).rstrip("/")
    redirect_uri = f"{base_url}/api/google/callback"

    try:
        exchange_code_for_token(code=code, redirect_uri=redirect_uri, code_verifier=verifier)
        agent.reload_config()
    except Exception as e:
        return HTMLResponse(
            content=f"""
            <!DOCTYPE html>
            <html>
            <head><title>Google Token Exchange Error</title>
            <style>
              body {{ background: #0d0f1a; color: #f87171; font-family: sans-serif; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }}
              .card {{ background: #171a2e; border: 1px solid rgba(239, 68, 68, 0.4); border-radius: 12px; padding: 32px; max-width: 480px; text-align: center; }}
            </style>
            </head>
            <body>
              <div class="card">
                <h2>❌ Token Exchange Failed</h2>
                <p style="color: #cbd5e1; font-size: 0.9rem;">{html.escape(str(e))}</p>
                <button onclick="window.close()" style="background: #374151; color: white; border: none; padding: 8px 16px; border-radius: 6px; cursor: pointer; margin-top: 12px;">Close Window</button>
              </div>
            </body>
            </html>
            """,
            status_code=400
        )

    # Return success page that notifies parent window and closes itself
    return HTMLResponse(
        content="""
        <!DOCTYPE html>
        <html>
        <head>
          <meta charset="utf-8">
          <title>Google Workspace Connected</title>
          <style>
            body {
              background: #0a0b12;
              color: #f1f5f9;
              font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
              display: flex;
              align-items: center;
              justify-content: center;
              height: 100vh;
              margin: 0;
            }
            .card {
              background: #121422;
              border: 1px solid rgba(139, 92, 246, 0.35);
              border-radius: 16px;
              padding: 36px 40px;
              text-align: center;
              box-shadow: 0 10px 40px rgba(0,0,0,0.6);
              max-width: 460px;
              animation: fadeIn 0.3s ease-out;
            }
            .icon { font-size: 3.2rem; margin-bottom: 14px; }
            h1 { font-size: 1.45rem; margin: 0 0 10px; color: #f8fafc; font-weight: 700; }
            p { font-size: 0.92rem; color: #94a3b8; line-height: 1.5; margin-bottom: 20px; }
            .scopes-box {
              background: rgba(16, 185, 129, 0.08);
              border: 1px solid rgba(16, 185, 129, 0.25);
              border-radius: 8px;
              padding: 12px 16px;
              font-size: 0.85rem;
              color: #34d399;
              text-align: left;
              margin-bottom: 24px;
            }
            .btn {
              background: #8b5cf6;
              color: white;
              border: none;
              padding: 10px 24px;
              border-radius: 8px;
              font-weight: 600;
              cursor: pointer;
              transition: all 0.2s;
            }
            .btn:hover { background: #7c3aed; }
          </style>
        </head>
        <body>
          <div class="card">
            <div class="icon">✅</div>
            <h1>Google Workspace Connected!</h1>
            <p>AlwaysOnAgent Lite is now connected to your Gmail and Calendar with strict read-only permissions.</p>
            <div class="scopes-box">
              🔒 <strong>Granted Read-Only Scopes:</strong><br>
              • <code>gmail.readonly</code> (Search &amp; read emails)<br>
              • <code>calendar.readonly</code> (View schedule &amp; upcoming events)
            </div>
            <button class="btn" onclick="closeAndReturn()">Return to AlwaysOnAgent</button>
          </div>
          <script>
            function closeAndReturn() {
              if (window.opener) {
                window.opener.postMessage({ type: "google_connected" }, window.location.origin);
              }
              window.close();
            }
            // Auto close after notifying opener
            if (window.opener) {
              window.opener.postMessage({ type: "google_connected" }, window.location.origin);
              setTimeout(() => { window.close(); }, 1400);
            }
          </script>
        </body>
        </html>
        """
    )


@app.post("/api/google/client_credentials")
def set_google_client_credentials(req: GoogleClientCredentialsRequest):
    """Save user-provided custom Google OAuth Client ID and Secret."""
    if not req.client_id.strip():
        raise HTTPException(status_code=400, detail="Client ID cannot be empty.")
    save_client_credentials(
        client_id=req.client_id.strip(),
        client_secret=req.client_secret.strip(),
        project_id=req.project_id.strip() if req.project_id else "",
    )
    return {"status": "saved", "client_id": req.client_id.strip()}


@app.post("/api/google/upload_credentials")
def upload_google_credentials(req: GoogleCredentialsJsonRequest):
    """Upload and parse client credentials JSON file."""
    try:
        res = save_credentials_file_content(req.content)
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/google/connect")
def connect_google(token_data: Dict[str, Any]):
    """Directly save Google OAuth token data."""
    save_google_token(token_data)
    with editing_config() as current_cfg:
        current_cfg.setdefault("integrations", {}).setdefault("google", {})["enabled"] = True
    agent.reload_config()
    return {"status": "connected"}


@app.post("/api/google/disconnect")
def disconnect_google_endpoint():
    """Disconnect Google integration and delete stored token."""
    disconnect_google()
    agent.reload_config()
    return {"status": "disconnected"}


# ---------------- Tasks Endpoints (Separate from notes) ----------------

@app.get("/api/tasks")
def get_tasks(status: Optional[str] = None):
    return {"tasks": memory.list_tasks(status=status)}


@app.post("/api/tasks")
def create_task(req: TaskCreateRequest):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Task title cannot be empty.")
    tid = memory.add_task(
        title=req.title,
        description=req.description,
        priority=req.priority,
        due_date=req.due_date,
    )
    return {"id": tid, "title": req.title}


@app.post("/api/tasks/{task_id}/complete")
def complete_task(task_id: int):
    ok = memory.complete_task(task_id)
    return {"completed": ok}


@app.post("/api/tasks/{task_id}/reopen")
def reopen_task(task_id: int):
    ok = memory.reopen_task(task_id)
    return {"reopened": ok}


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int):
    ok = memory.delete_task(task_id)
    return {"deleted": ok}


# ---------------- Open Loops & Proactive Notices ----------------

@app.get("/api/loops")
def get_loops(status: str = "open"):
    return {"loops": memory.list_open_loops(status=status)}


@app.post("/api/loops")
def create_loop(req: OpenLoopCreateRequest):
    if not req.subject.strip():
        raise HTTPException(status_code=400, detail="Loop subject cannot be empty.")
    lid = memory.add_open_loop(
        subject=req.subject,
        details=req.details,
        check_after_hours=req.check_after_hours,
    )
    return {"id": lid, "subject": req.subject}


@app.post("/api/loops/{loop_id}/done")
def finish_loop(loop_id: int):
    return {"done": memory.resolve_open_loop(loop_id)}


@app.delete("/api/loops/{loop_id}")
def delete_loop(loop_id: int):
    return {"deleted": memory.delete_open_loop(loop_id)}


# ---------------- Reminders ----------------

@app.get("/api/reminders")
def get_reminders():
    return {"reminders": memory.list_reminders()}


@app.patch("/api/reminders/{reminder_id}")
def change_reminder(reminder_id: int, req: ReminderChangeRequest):
    if req.message is not None and not req.message.strip():
        raise HTTPException(status_code=400, detail="Say what the reminder is for.")
    if req.trigger_at is not None and req.trigger_at <= time.time():
        raise HTTPException(status_code=400, detail="That time has already passed. Pick a later one.")
    changed = memory.change_reminder(reminder_id, message=req.message, trigger_at=req.trigger_at)
    if changed is None:
        raise HTTPException(status_code=404, detail="That reminder has already gone off or was cancelled.")
    return changed


@app.delete("/api/reminders/{reminder_id}")
def cancel_reminder(reminder_id: int):
    return {"deleted": memory.delete_reminder(reminder_id)}


@app.get("/api/proactive/notices")
def get_proactive_notices(limit: int = 20):
    return {"notices": memory.list_proactive_notices(limit=limit)}


@app.post("/api/proactive/notices/{notice_id}/read")
def mark_notice_read(notice_id: int):
    ok = memory.mark_notice_read(notice_id)
    return {"read": ok}


# ---------------- Local Documents Endpoints ----------------

@app.get("/api/documents/search")
def api_search_documents(query: str):
    if not is_local_files_enabled():
        return {"documents": [], "enabled": False}
    return {"documents": search_documents(query=query), "enabled": True}


@app.get("/api/documents/recent")
def api_recent_documents(days: int = 7):
    if not is_local_files_enabled():
        return {"documents": [], "enabled": False}
    return {"documents": get_recent_documents(days=days), "enabled": True}


# ---------------- Ollama Endpoints ----------------

@app.get("/api/ollama/status")
def get_ollama_status():
    current_cfg = load_config()
    running = is_ollama_running()
    has_model = is_model_available(DEFAULT_EMBED_MODEL) if running else False
    return {
        "running": running,
        "has_model": has_model,
        "model": DEFAULT_EMBED_MODEL,
        "use_semantic_memory": current_cfg.get("use_semantic_memory", False),
    }


@app.post("/api/ollama/setup")
def trigger_ollama_setup():
    _start_semantic_setup()
    return {"status": "started", "message": "Ollama and semantic memory setup running in background."}


# ---------------- Backup & restore (this computer only: a backup holds everything Lite knows) ----------------

@app.get("/api/backup")
def download_backup():
    tmp_dir = Path(tempfile.mkdtemp(prefix="lite-backup-"))
    path = backup.create_backup(tmp_dir / backup.file_name())
    return FileResponse(path, media_type="application/zip", filename=path.name,
                        background=BackgroundTask(shutil.rmtree, tmp_dir, True))


@app.post("/api/backup/restore")
def restore_from_backup(file: UploadFile = File(...)):
    try:
        result = backup.restore_backup(file.file)
    except backup.BackupError as e:
        raise HTTPException(status_code=400, detail=str(e))
    memory._init_db()                      # a backup from an older Lite may lack a newer column
    agent.reload_config()
    return {"status": "restored", **result}


# ---------------- Updates ----------------

@app.get("/api/updates")
def get_updates(force: bool = False):
    """Is a newer Lite out? Off when the user turned update checks off (then nothing is asked of GitHub)."""
    if not load_config().get("check_for_updates", True):
        return {"version": __version__, "latest": None, "update_available": False, "url": updates.RELEASES_PAGE,
                "checked": False, "disabled": True}
    return updates.check(force=force)


# ---------------- Chat & Messages ----------------

@app.post("/api/chat")
def post_chat(req: ChatRequest):
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    result = agent.chat(user_text=req.message, source=req.source)
    return result


@app.post("/api/chat/approvals/{approval_id}")
def decide_approval(approval_id: str, req: ApprovalRequest):
    """Allow or Don't for a tool that waited because the chat had read email, files or web pages."""
    result = agent.decide(approval_id, req.allow)
    if result is None:
        raise HTTPException(status_code=404, detail="That request has already been answered or is too old.")
    return result


@app.get("/api/messages")
def get_messages(limit: int = 50):
    return {"messages": memory.get_recent_messages(limit=limit)}


@app.delete("/api/messages")
def clear_messages():
    memory.clear_messages()
    return {"status": "cleared"}


# ---------------- Memories & Notes ----------------

@app.get("/api/memories")
def get_memories():
    return {"memories": memory.get_all_memories()}


@app.post("/api/memories")
def add_memory(req: MemoryCreateRequest):
    if not req.fact.strip():
        raise HTTPException(status_code=400, detail="Fact cannot be empty.")
    mid = memory.add_memory(fact=req.fact, category=req.category)
    return {"id": mid, "fact": req.fact}


@app.delete("/api/memories/{memory_id}")
def delete_memory(memory_id: int):
    ok = memory.delete_memory(memory_id)
    return {"deleted": ok}


@app.get("/api/notes")
def get_notes():
    return {"notes": memory.list_notes()}


@app.post("/api/notes")
def add_note(req: NoteCreateRequest):
    nid = memory.save_note(title=req.title, content=req.content)
    return {"id": nid, "title": req.title}


@app.get("/api/lessons")
def list_lessons():
    """The "How do I…?" lessons that went well and are kept (core/my_lessons.py)."""
    return {"lessons": [{"id": f["id"], "goal": f["goal"], "uses": f.get("uses", 0), "steps": len(f["steps"]),
                         "aliases": aliases(f)}
                        for f in Lessons(CONFIG_DIR / "lessons").all()]}


@app.delete("/api/lessons/{lesson_id}/aliases")
def clear_lesson_aliases(lesson_id: str):
    if not Lessons(CONFIG_DIR / "lessons").clear_aliases(lesson_id):
        raise HTTPException(status_code=404, detail="That lesson isn't here any more.")
    return {"status": "deleted"}


@app.delete("/api/lessons/{lesson_id}")
def forget_lesson(lesson_id: str):
    if not Lessons(CONFIG_DIR / "lessons").forget(lesson_id):
        raise HTTPException(status_code=404, detail="That lesson isn't here any more.")
    return {"status": "deleted"}


@app.delete("/api/notes/{note_id}")
def delete_note(note_id: int):
    ok = memory.delete_note(note_id)
    return {"deleted": ok}


# ---------------- Onboarding & Pairing ----------------

@app.post("/api/onboarding/test_key")
def test_key(req: TestKeyRequest):
    result = LiteLLM.test_key(provider=req.provider, key=req.key)
    return result


@app.post("/api/onboarding/save")
def save_onboarding(req: OnboardingRequest):
    with editing_config() as current:
        current["user_name"] = req.user_name.strip() or "Friend"
        current["assistant_name"] = req.assistant_name.strip() or "Nova"
        if req.gemini_api_key.strip():
            current["gemini_api_key"] = req.gemini_api_key.strip()
        if req.groq_api_key.strip():
            current["groq_api_key"] = req.groq_api_key.strip()
        current["theme"] = req.theme
        current["configured"] = True
        current["use_semantic_memory"] = req.use_semantic_memory
    agent.reload_config()

    if req.use_semantic_memory:
        _start_semantic_setup()

    return {"status": "saved", "onboarded": True, "semantic_memory": req.use_semantic_memory}


# ---------------- Setup's guide: the plane shows where to click for the free Google key (core/setup_guide.py) ----------------
# All four are this computer only (server/security.py): they read the screen and the clipboard, and hand over the key.

_setup_guide = None


def _guide():
    global _setup_guide
    if _setup_guide is None:
        from core.setup_guide import SetupGuide
        _setup_guide = SetupGuide()
    return _setup_guide


class GuideStartRequest(BaseModel):
    provider: str = "gemini"
    auto: bool = False              # "Do it for me": Lite clicks the key buttons too (not sign-in, not terms)


@app.get("/api/setup/guide")
def setup_guide_available():
    """available: the plane can show them where to click. plane: the plane and its bar are running."""
    from core import setup_guide
    return {"available": setup_guide.available(), "plane": plane_hook is not None}


# run.py sets this to its PointMeUI: "Meet your agent's plane" (core/tour.py) plays over the desktop
plane_hook = None


@app.get("/api/plane/tour")
def plane_tour_state():
    """available: the plane is running on this computer. met: they've been introduced. running: it's on now."""
    met = bool((load_config().get("point_me") or {}).get("met"))
    return {"available": plane_hook is not None, "met": met, "running": plane_hook is not None and plane_hook.tour.running}


@app.post("/api/plane/tour")
def plane_tour():
    """The windows step aside and the plane introduces itself on the desktop. Everything comes back after."""
    if plane_hook is None or not plane_hook.tour.start():
        return {"started": False}
    with editing_config() as current:
        current["point_me"] = {**(current.get("point_me") or {}), "met": True}
    return {"started": True}


@app.post("/api/setup/agree")
def setup_agree():
    """They've read that Lite reads the screen when asked, and pressed the button that says yes (the bar's own first
    question, asked here instead)."""
    with editing_config() as current:
        current["point_me"] = {**(current.get("point_me") or {}), "agreed": True}
    return {"agreed": True}


class CopiedRequest(BaseModel):
    provider: str


@app.post("/api/setup/copied")
def setup_copied(req: CopiedRequest):
    """The AI key they've just copied, if that's what's on the clipboard, so they needn't paste it."""
    from core import setup_guide
    return {"key": setup_guide.copied_key(req.provider)}


@app.post("/api/setup/guide/start")
def setup_guide_start(req: GuideStartRequest):
    from core import setup_guide
    if not setup_guide.available() or req.provider not in setup_guide.STAGES:
        return {"started": False}
    _guide().start(req.provider, auto=req.auto)
    return {"started": True}


@app.get("/api/setup/guide/status")
def setup_guide_status():
    if _setup_guide is None:
        return {"running": False, "stage": "stopped", "say": "", "key": None}
    return _setup_guide.status()


@app.post("/api/setup/guide/stop")
def setup_guide_stop():
    if _setup_guide is not None:
        _setup_guide.stop()
    return {"stopped": True}


# ---------------- Reading lessons aloud (core/voice.py). This computer only: it's the one that would talk ----------------
class VoiceTryRequest(BaseModel):
    voice: str = ""
    speed: str = "normal"


@app.get("/api/voice")
def voice_choices():
    """The voices on this computer. None means there's nothing to offer, and the page doesn't."""
    return {"voices": voice.names() if plane_hook is not None else [], "favorite": voice.FAVORITE}


@app.post("/api/voice/try")
def voice_try(req: VoiceTryRequest):
    voice.VOICE.read(voice.SAMPLE, req.voice, req.speed)
    return {"reading": True}


# ---------------- Tell the maker (core/report.py): they read it, change it, and press Send ----------------
class ReportRequest(BaseModel):
    text: str
    reply: str = ""
    number: str = ""


@app.get("/api/report")
def report_words():
    return {"text": report.words(), "to": report.TO}


@app.post("/api/report")
def report_send(req: ReportRequest):
    """They read it and pressed Send it. problem: what to tell them when it didn't go."""
    problem = report.send(req.text, req.reply, req.number)
    return {"sent": not problem, "problem": problem}


@app.post("/api/report/email")
def report_email(req: ReportRequest):
    """Opens a new email in their own email program. Nothing is sent from here."""
    return {"opened": report.open_email(req.text)}


POINT_ME_SETTINGS = {"enabled", "hotkey", "button", "aloud", "voice", "speed"}          # "agreed" is set only by the bar itself, after the privacy note


@app.post("/api/settings")
def save_settings(req: SettingsUpdateRequest, request: Request):
    """Saves what's filled in. A blank API key means "leave it as it is": the keys are never sent to the page, so the
    boxes start empty, and saving the form used to wipe both keys. Keys can be changed only on this computer."""
    gemini = (req.gemini_api_key or "").strip()
    groq = (req.groq_api_key or "").strip()
    if (gemini or groq) and not security.is_loopback(request.client.host if request.client else ""):
        raise HTTPException(status_code=403, detail="API keys can only be changed on the computer Lite runs on.")
    with editing_config() as current:
        if req.user_name is not None and req.user_name.strip():
            current["user_name"] = req.user_name.strip()
        if req.assistant_name is not None and req.assistant_name.strip():
            current["assistant_name"] = req.assistant_name.strip()
        if gemini:
            current["gemini_api_key"] = gemini
        if groq:
            current["groq_api_key"] = groq
        if req.minimize_to_tray is not None:
            current["minimize_to_tray"] = req.minimize_to_tray
        if req.check_for_updates is not None:
            current["check_for_updates"] = req.check_for_updates
        if req.point_me is not None:
            merged = {"enabled": True, "hotkey": "ctrl+alt+space", "agreed": False}
            merged.update(current.get("point_me") or {})
            merged.update({k: v for k, v in req.point_me.items() if k in POINT_ME_SETTINGS})
            current["point_me"] = merged
    agent.reload_config()
    return {"status": "saved"}          # never the config: it holds the API keys, and this server is on the LAN


@app.get("/api/pair")
def get_pairing_info(request: Request):
    """The phone link and its QR code. With Tailscale on, the link is this computer's Tailscale address, which works
    anywhere the phone has Tailscale on (at home too); otherwise the Wi-Fi address, which only works at home."""
    current = load_config()
    if not current.get("phone_access"):
        return {"enabled": False}
    token = current.get("pair_token", "")
    port = phone_port or request.url.port or current.get("port", 8080)     # the phones' door (run.py)
    wifi_url = get_pairing_url(port=port, token=token)
    ts = tailscale.get_status()
    anywhere_url = tailscale.get_companion_url(port=port, token=token, status=ts)
    url = anywhere_url or wifi_url
    return {
        "url": url,
        "qr_image": generate_qr_base64(url),
        "token": token,
        "enabled": True,
        "anywhere": bool(anywhere_url),
        "wifi_url": wifi_url,
        "tailscale": {"state": ts["state"], "phones": ts["phones"]},
    }


# run.py sets this to its window's show(), so opening Lite while it's already running brings the window up
show_window_hook = None

# Phone access (run.py): phones reach Lite on its own port, opened only while phone access is on
phone_access_hook = None
phone_port: Optional[int] = None


class PhoneAccessRequest(BaseModel):
    enabled: bool


@app.post("/api/phone_access")
def set_phone_access(req: PhoneAccessRequest):
    """Turn phone access on (setup's Phone step, Connect Phone) or off. On makes Windows ask whether Lite may use the
    network, the first time. This computer only."""
    with editing_config() as current:
        current["phone_access"] = req.enabled
    if phone_access_hook is not None:
        phone_access_hook(req.enabled)
    return {"enabled": req.enabled}


@app.post("/api/window/show")
def show_window():
    """Opening Lite again (desktop icon, Start menu) while it runs: show the window. This computer only."""
    if show_window_hook is None:
        return {"shown": False}
    show_window_hook()
    return {"shown": True}


@app.post("/api/pair/reset")
def reset_pairing():
    """Disconnect all phones: a new pairing token, so every phone's cookie (a lost phone's too) stops working until
    it scans the new code. This computer only (server/security.py)."""
    with editing_config() as current:
        current["pair_token"] = secrets.token_hex(16)
    return {"status": "reset"}


@app.get("/api/tailscale/status")
def get_tailscale_status():
    """How far Tailscale setup has got: installed, signed in, which phones have joined. Never changes anything."""
    status = tailscale.get_status()
    if not status["auth_url"].startswith("https://"):        # setup shows it as a sign-in link: web links only
        status["auth_url"] = ""
    return status


@app.get("/api/tailscale/phone_qr")
def get_tailscale_phone_qr():
    """A QR code that opens Tailscale's download page on the phone (it sends phones to their app store)."""
    return {"url": tailscale.DOWNLOAD_URL, "qr_image": generate_qr_base64(tailscale.DOWNLOAD_URL)}


@app.post("/api/shutdown")
def shutdown_app():
    """Trigger clean shutdown of proactive engine and background server."""
    logger.info("Received /api/shutdown request.")
    try:
        proactive_engine.stop()
    except Exception:
        pass
    def _delayed_exit():
        time.sleep(0.5)
        os._exit(0)
    threading.Thread(target=_delayed_exit, daemon=True).start()
    return {"status": "shutting_down"}


# ---------------- Frontend Routing ----------------

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def root():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse("<h1>AlwaysOnAgent Lite Backend Online</h1>")


@app.get("/companion")
def companion(token: Optional[str] = None):
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse("<h1>AlwaysOnAgent Lite Mobile Companion</h1>")
