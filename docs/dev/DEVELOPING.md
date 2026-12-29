# Developing AlwaysOnAgent Lite

For people working on Lite's code. Users start with the [README](../../README.md).

## What it is

- A Python 3.10+ desktop app: `run.py` starts a FastAPI server (`server/app.py`) on `127.0.0.1`, a pywebview window
  that shows the web UI in `static/`, and a tray icon (pystray).
- Tested and built with Python 3.13 on Windows 11. Windows is the main platform: the installer, "Where is…?"
  (`core/point_me*.py`, `core/doer.py`, `core/screen_read.py`, `core/neon_bar.py`, `core/overlay.py`) and the
  automatic Ollama install are Windows-only. On macOS and Linux it runs from source; on Linux without GTK or Qt
  bindings, pywebview can't open a window, so Lite opens in the default browser instead.
- Settings, memory and logs live in `~/.alwayson_lite` (or `ALWAYSON_HOME` if that's set).

## Run it from source

Windows (PowerShell, in the repo folder):

```
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python run.py
```

Mac and Linux: `bash scripts/install_unix.sh --no-start` makes `.venv` with `requirements.txt`; then
`.venv/bin/python -m pip install -r requirements-dev.txt` adds the test tools, and `.venv/bin/python run.py` starts it.

`run.py` options:

| Option | What it does |
|---|---|
| `--fresh` | Starts as if just installed (setup from the beginning) in a throwaway settings folder, on port 8081. Your own `~/.alwayson_lite` isn't touched. |
| `--port N` | Serves on port N and no other. Without it: 8080, or 8090, 8100 and so on when another program has it. Phone access uses the port + 100, or the next free one. |
| `--tray` | Starts in the tray with no window (how Windows starts it at sign-in). |
| `--browser` | Opens the UI in the default browser instead of a window. |
| `--headless` | Server only, no window or tray. |

On Windows you can also double-click `scripts/run_desktop.bat` (it uses `python` on PATH).

## Tests and lint

```
python -m pytest -q
python -m pyflakes run.py core server scripts tests
```

Tests run in a throwaway settings folder (`tests/conftest.py`) and never touch `~/.alwayson_lite`.

To try setup's plane guide without making a real Google key, point it at a practice page that has the same buttons
("Create API key", "Create key", "Copy key"): set `LITE_SETUP_GUIDE_URL` to its address before
`python run.py --fresh`, choose **Show me** on the "Connect to Google's free AI" step, then copy any text shaped like a
Google key (`AQ.` and about 50 more letters or digits, as AI Studio issues them now, or the older `AIza` and 35
more). An `AQ.` key talks to Google's own `generateContent` address (core/llm.py `to_native`/`from_native`); an
`AIza` key keeps the OpenAI-style one. Setup will say the key didn't work, which is expected for a
made-up one. The guide's lens is left out of screenshots and screen recordings (so it can't fool its own reading of
the screen); the plane's flight back to Lite's window does show.

pyflakes still reports two kinds of lines, both on purpose: `fakes` in `tests/test_doer_apps.py` and
`tests/test_doer_assist.py` (a pytest fixture, imported so the tests can use it), and `qrcode.image.pil.PilImage` in
`core/network.py` (kept so PyInstaller is sure to bundle qrcode's image module).

## Build the Windows app and installer

Needs `requirements-dev.txt` installed, and Inno Setup 6 (`winget install JRSoftware.InnoSetup`).

```
python scripts/build_executable.py
```

- `dist/AlwaysOnAgent-Lite/AlwaysOnAgent-Lite.exe`: the app (PyInstaller, one folder; no Python needed to run it).
- `dist/AlwaysOnAgent-Lite-Setup-<version>.exe`: the installer people download.

Only files git tracks go into the app from `static/`. To check a build, run
`dist\AlwaysOnAgent-Lite\AlwaysOnAgent-Lite.exe --headless --fresh --port 8095` and open
`http://127.0.0.1:8095/api/status`; it should answer with `"status":"online"`.

## Releasing

See [RELEASING.md](RELEASING.md).

## Project layout

```
run.py                   Desktop launcher: windows, tray, phone access
core/
  agent.py               Reasoning and tool-calling loop
  config.py              Settings (~/.alwayson_lite/config.json), saved atomically
  llm.py                 Gemini / Groq client with free-tier failover
  memory.py              SQLite: chat, memories (FTS5 + embeddings), notes, tasks, loops
  tools.py               The agent's tools (web search, system, notes, tasks, Gmail, files)
  proactive.py           Open loops re-checked against fresh evidence
  reminders.py           Reminders that go off on time
  local_files.py         Documents / Desktop / Downloads access (opt-in)
  google_integration.py  Gmail and Calendar, read-only OAuth (PKCE)
  ollama_installer.py    Ollama setup and local embeddings (semantic memory)
  network.py, tailscale.py   Phone access: LAN address, QR codes, Tailscale
  point_me*.py, screen_read.py, doer.py, apps.py, semantic.py, overlay.py, neon_bar.py, hotkey.py
                         "Where is…?" (Windows): find, click, type and fill forms on screen
  teach.py, watch_hands.py, eyes.py, explain.py
                         "How do I…?" lessons (one step per AI request, the person does each click), noticing that
                         they've done it, and "What's this?"
  plane_art.py, lesson_frames.py   How the plane, its circle and its notes look (Pillow only: numpy isn't packed)
  my_lessons.py          Lessons that went well, kept so the same question repeats them without the AI (the rules come from
                         AgentComputerUse's retasks; here the person still does every click)
  plane_button.py        The plane at the edge of the screen: click to ask, drag to move, never takes the focus
  setup_guide.py         Setup's "Show me" (Windows): the plane and a magnifying lens point at each button on
                         Google AI Studio, and the key is taken from the clipboard when they click Copy
  profile_questions.py   Form boxes it didn't know, asked in the chat
  backup.py, updates.py, version.py, tray_icon.py
server/app.py            FastAPI backend; server/security.py decides who may use it
static/                  The desktop and phone UI (index.html, css/, js/)
installer/               Inno Setup script for the Windows installer
scripts/                 build_executable.py, install_unix.sh, run_desktop.bat, walkthrough capture tools
tests/                   pytest suite
docs/dev/                Developer docs: this file, RELEASING.md, FEATURE_POINT_ME.md
docs/img/                Pictures used by the README
```
