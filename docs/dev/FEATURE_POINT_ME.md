# Feature plan: "Where is…?" — the plane points at things on screen

Status: **working from source** (2026-11-11). Written so any agent can pick it up cold.

## Progress and decisions (read before the plan below)

Built and seen working on the owner's PC: Ctrl+Alt+Space opens the bar, they type, Enter, the plane takes off from
the bar's send key and circles the thing. Files: `core/hotkey.py`, `core/screen_read.py`, `core/point_me.py`,
`core/overlay.py`, `core/neon_bar.py`, `core/point_me_ui.py` (run.py's `start_point_me`), `tests/test_point_me.py`.

What changed from the plan, and why (measured 2026-11-11):
- **List first, picture second.** The accessibility list + OCR names go to the AI as text and it picks a number:
  5/5 exact on taskbar asks at ~1 s, with either free key, no picture sent. Screenshot-to-Gemini scored 3/5
  (Flash-Lite) or 5/5 but 5-44 s (3.8 Flash), so it's only the fallback when the list has no match.
- **The overlay is a native layered window** (`core/overlay.py`: Pillow frames, `UpdateLayeredWindow`), not a
  web page: pywebview's `transparent=True` came out solid grey. Frames render in ~11 ms (60 fps).
- **The bar** is the owner's pick, "neon handwriting", and is drawn by Lite (`core/neon_bar.py`): a native layered
  window like the overlay, painted with Pillow: a small 60 px dark pill with a real glow that grows as you type,
  Gochi Hand text (`static/fonts/gochi_hand.ttf`) on a gold line that draws itself in, the paper plane as the send
  key. Lite handles the typing itself. A pywebview window cut to a pill (`SetWindowRgn`) still showed a box: don't
  go back to that. The owner wants nothing generic-looking here: keep any change in Lite's own hand.
- **Reading is capped at 2 s** for the window in front (an editor's whole tree took 6 s), and starts the moment the
  hotkey is pressed, so it's ready by the time they've typed. The screenshot is taken before the bar appears.
- The plane is drawn in Python (`overlay._plane_sprite`, the setup plane's shape); setup.js wasn't refactored (step 5).

Still to do:
- [ ] Look at the first-use note on screen (tests pre-agreed it), and clicking the plane by hand (Esc works).
- [ ] The ring starts ~3 s after Enter while the screen reading finishes: try a shorter cap or asking with what's
      read so far.
- [ ] Settings: an on/off switch and the hotkey in plain words; tell people it exists (setup's Done step or the
      welcome message).
- [ ] Try at 125% and 150% display scaling, and on a second monitor (the bar opens on the main one).
- [ ] The installed build: PyInstaller likely needs `--collect-submodules winrt` and `comtypes` for uiautomation
      (scripts/build_executable.py); then check the hotkey and a real ask in `dist`.
- [ ] Asks inside apps (File Explorer, Settings, Edge, Notepad), not only the taskbar.


## What the user gets

1. Anywhere in Windows, the user presses a hotkey (default **Ctrl+Alt+Space**).
2. A small chat bar appears in the middle of the screen, with Lite's small logo under it. Nothing else of Lite opens.
3. They type in plain words: *"Where is the print button?"*, *"Where's the Wi-Fi setting?"*.
4. Lite takes a screenshot, works out where that thing is, and the **paper plane** (the one from setup) flies out of
   the chat bar and circles it on the real screen. The ring stays a few seconds.
5. Clicks go straight through the drawing to the app below. Esc, a click, or a few seconds clears it.
6. If it can't find it, the chat bar says so in plain words ("I couldn't find a print button on this screen.").

Who it's for: people who have never coded and get lost in apps. Every word on screen is plain language. No jargon,
no error codes.

## Read this first: how this repo works

- **Desktop shell:** [run.py](../../run.py). `DesktopApp` owns the pywebview windows, the tray (pystray), and the
  servers. Pattern to copy: `set_phone_access()` (a feature the server turns on through a hook that run.py sets on
  `server.app`) and `notify()` (tray notification).
- **Server:** [server/app.py](../../server/app.py), FastAPI, served on `127.0.0.1:<port>` (8080; 8081 with `--fresh`).
  Every request passes the `guard` middleware ([server/security.py](../../server/security.py)). Any new route that
  touches the screen **must** be in `LOCAL_ONLY` (this computer only: a paired phone must never be able to take a
  screenshot of the PC).
- **AI calls:** [core/llm.py](../../core/llm.py) `LiteLLM`. Gemini goes through Google's OpenAI-compatible endpoint;
  free-tier models are in `GEMINI_MODELS`. It sends text today; images need adding (step 3).
- **Frontend:** one page, [static/index.html](../../static/index.html), behaving differently per window by the
  `?window=` query (`WINDOW_MODE` in [static/js/app.js](../../static/js/app.js)): `splash`, `main`, and the phone
  (none). New windows here follow that pattern: `?window=bar`, `?window=overlay`.
- **The plane:** [static/js/setup.js](../../static/js/setup.js). `const plane` (~line 300), `setupFly`,
  `setupPlaneTick`, `setupPlaneDraw`, the stunts in `SETUP_STUNTS`, the trail. It's setup-specific today (it reads
  setup's layout to pick a perch). Step 5 pulls the flying and drawing out so the overlay can use it.
- **Settings:** [core/config.py](../../core/config.py) `DEFAULT_CONFIG`; new keys get a default there.
- **Tests:** `python -m pytest -q` (75 pass at time of writing). Tests run in a throwaway settings folder
  ([tests/conftest.py](../../tests/conftest.py)); call the server as this computer or a phone with
  [tests/clients.py](../../tests/clients.py). Never let a test touch `~/.alwayson_lite`.
- **Try it for real:** `python run.py --fresh` (a clean, throwaway setup on port 8081; your own isn't touched).
- **Installer:** [scripts/build_executable.py](../../scripts/build_executable.py) excludes `tkinter`, `numpy` and
  `matplotlib`, and keeps only the Gmail and Calendar Google API files. A new dependency may need a PyInstaller
  `--hidden-import` / `--collect-submodules` there. After the feature works from source, build and run
  `dist\AlwaysOnAgent-Lite\AlwaysOnAgent-Lite.exe --fresh` to check it in the packaged app too.
- **House style:** code comments say *why* in plain words; commit messages are a plain-language title plus a short
  why. User-facing text is short and friendly.

## Borrow, don't rebuild

The owner's other project, AgentComputerUse (public copy:
github.com/TheVibeCheckProject/AgentComputerUse-Showcase), already reads the screen precisely on Windows:

| Need | Where it's solved | Library |
|---|---|---|
| Real pixels on scaled screens (125%, 150%, 4K) | `screen.py` `init_dpi_awareness()` (Per-Monitor V2), `display.py` `_dpi_aware()` | ctypes |
| Every button/label with its exact box and name | `screen.py` `read_accessibility()` | `uiautomation==2.0.29` |
| Text drawn as pictures, with boxes | `ocr.py` `read_image()` / `read()` (~0.6 s for 1920x1080) | `winrt-Windows.Media.Ocr==3.2.1` + `winrt-Windows.Graphics.Imaging`, `.Storage.Streams`, `.Foundation`, `.Foundation.Collections`, `.Globalization` (all 3.2.1) |
| Merging the two lists, dropping duplicates | `screen.py` `merge()`, `number()` | — |
| Screenshots | `ocr.py` `grab()` | `mss` (or Pillow's `ImageGrab`, already in Lite) |

Copy the pieces needed into a new `core/screen_read.py` in Lite (don't import across repos), trimmed to what this
feature uses, with a header comment saying where they came from.

## Build it in this order

Each step ends with something you can see working. Don't start a step before the one before it works.

### Step 1 — Spike: prove the two risky parts (throwaway script, not app code)

Put it in `scripts/spike_point_me.py`; delete it or keep it as a dev tool when done.

**1a. A see-through, click-through, full-screen overlay.**
- pywebview's Windows backend has `transparent=True` support for the Edge (Chromium) view (see
  `webview/platforms/winforms.py`, "hack to make transparent window work"). Create a window with
  `transparent=True, frameless=True, on_top=True, easy_drag=False`, sized to the whole screen, page background
  `transparent`.
- Make it click-through: get its window handle (`window.native.Handle.ToInt64()` on the WinForms backend) and add
  `WS_EX_LAYERED (0x80000) | WS_EX_TRANSPARENT (0x20) | WS_EX_TOOLWINDOW (0x80)` to `GWL_EXSTYLE (-20)` with
  `GetWindowLongW` / `SetWindowLongW` (ctypes). TOOLWINDOW keeps it out of Alt+Tab and the taskbar.
- Draw a gold ring at a fixed spot. **Pass:** the desktop shows through everywhere except the ring, and clicking
  the ring's area clicks the app underneath.
- **If transparency fails** (black or white background): fall back to a native layered window with
  `UpdateLayeredWindow` + a Pillow-drawn RGBA image per frame (ctypes, no new dependency), and draw the plane in
  Python. Note which way you went in this document.

**1b. Can the AI find things?**
- Take a screenshot with Pillow `ImageGrab.grab()` **after** setting DPI awareness (copy `init_dpi_awareness`).
- Send it to Gemini with *"Find: the print button. Reply only with JSON: {"found": bool, "box_2d":
  [ymin, xmin, ymax, xmax], "label": "..."}"*. Gemini returns boxes normalized to 0–1000 (check this against
  Google's current docs). Convert: `x = xmin / 1000 * width`, etc.
- Run it on 10 real asks across apps (File Explorer, Edge, Settings, Word or Notepad) and record hits and misses
  here. **Pass:** the big, labelled things land; note what misses (expect tiny icons).

### Step 2 — The hotkey

- New `core/hotkey.py`: `GlobalHotkey(modifiers, key, on_press)`. Use Windows' `RegisterHotKey` via ctypes in its
  own thread with a `GetMessageW` loop, handling `WM_HOTKEY (0x0312)`. Default `MOD_CONTROL (0x2) | MOD_ALT (0x1) |
  MOD_NOREPEAT (0x4000)` + `VK_SPACE (0x20)`. **Not** a keyboard hook (`keyboard`/`pynput` listeners): those
  watch every key and antivirus flags them.
- If `RegisterHotKey` fails (another app has it), log it and tell the user in Settings, in plain words.
- Config: `"point_me": {"enabled": true, "hotkey": "ctrl+alt+space"}` in `DEFAULT_CONFIG`. A Settings row to change
  it can come later; the key must at least be configurable in config.
- run.py: start it in `DesktopApp.run()` (not in `--headless`/`--browser`), and stop it in `exit_app()`.
- **Test:** unit-test parsing `"ctrl+alt+space"` → modifiers and key code; the Win32 part is manual.

### Step 3 — Images to the AI

- `LiteLLM`: add `locate(image_png: bytes, ask: str) -> dict` that sends one user message with content
  `[{"type": "text", "text": ...}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}]`
  to Gemini, trying `GEMINI_MODELS` in order like `complete()` does. Groq only if its current models take images
  (check; otherwise Gemini only, and say "Where is…? needs the Google key" if there's none).
- Shrink the screenshot before sending (long side ≤ 1600 px, keep the scale factor to map back) to stay fast and
  inside free-tier limits.
- Parse defensively: models wrap JSON in code fences or prose. Anything unparseable = "not found".
- **Tests:** a fake HTTP response → parsed box; fenced JSON; garbage → not found; the request body has the image part.

### Step 4 — Find it precisely: candidates first, AI picks

This is what makes small things land.
- `core/screen_read.py` (borrowed, see the table above): `candidates()` = the accessibility list of the window in
  front, merged with OCR lines, each `{n, name, role, rect}` in **screen pixels**.
- `core/point_me.py` `find(ask) -> {"found", "rect", "label"}`:
  1. Hide the chat bar, wait ~150 ms, take the screenshot and read the candidates.
  2. Ask the AI with the screenshot **and** the numbered candidate list: *"Which number is <ask>? Reply
     {"n": <number>} or {"n": null, "box_2d": [...]} if it's not in the list."*
  3. A number → circle that candidate's exact rect. Otherwise use `box_2d` from the picture. Neither → not found.
- **Tests:** `find()` with candidates and the AI faked: picks by number; falls back to the box; maps scaled
  coordinates back to screen pixels correctly at 1.0, 1.25 and 1.5 scale.

### Step 5 — The plane, shared

- Move the plane's flying and drawing out of `setup.js` into `static/js/plane.js`: the `plane` state, `leg`,
  `along`, the stunts, `setupFly` / tick / draw (rename to `planeFly`, etc.). Setup keeps its perch-picking and
  calls into plane.js. Load plane.js before setup.js in index.html.
- **Setup must look and behave exactly as before** (check with `python run.py --fresh` and walk every step).
- Add `planeCircle(rect, from)`: fly from the chat bar to the target, one loop around the rect (an ellipse a bit
  larger than it), then leave a glowing gold ring that fades after ~4 s. Respect `prefers-reduced-motion`: just
  the ring, no flight.

### Step 6 — The chat bar and the overlay windows

- run.py creates two hidden windows at start (fast to show later):
  - **bar**: `?window=bar`, frameless, on top, transparent background, ~640x120, centered; shows/hides on the
    hotkey. One text box, Lite's small logo under it, and a line for answers ("Looking…", "I couldn't find…").
    Enter sends; Esc hides.
  - **overlay**: `?window=overlay`, full screen, transparent, click-through (step 1a), on top; hidden until there's
    something to circle.
- Flow: hotkey → show bar and focus the box → Enter → POST `/api/point_me` `{"ask": "..."}` → server calls
  `point_me.find()` → returns `{found, rect, label}` → the bar tells the overlay (through run.py's js_api
  `WindowBridge`, or `evaluate_js` on the overlay) to `planeCircle(rect)` from the bar's position → the bar hides →
  the ring fades → the overlay hides.
- **Coordinates:** the overlay page is in CSS pixels, rects are in screen pixels. Divide by
  `window.devicePixelRatio` in the overlay. Multiple monitors: v1 covers the monitor the mouse is on; note it.
- `/api/point_me` goes in `LOCAL_ONLY`. Add a test that a phone gets 403.

### Step 7 — Privacy, first use, and settings

- The first time the bar is used, before any screenshot, show once: *"To find things, Lite sends a picture of your
  screen to Google's AI. Don't use it with passwords or bank details showing."* with **OK** / **Not now**. Save
  `point_me.agreed: true`. Never take a screenshot before that.
- Screenshots are only ever taken when the user asks, held in memory, never saved to disk or memory.db.
- Settings: an on/off switch for the feature and the hotkey shown in plain words ("Ctrl + Alt + Space").
- Tell people it exists: one line on setup's Done step or in the welcome chat message ("Press Ctrl + Alt + Space
  anywhere and ask where something is").

### Step 8 — Package and check

- Add the new dependencies (`uiautomation`, the `winrt-*` OCR packages, `mss` if used) to `requirements.txt` and
  `pyproject.toml`. Build with `python scripts/build_executable.py`; fix missing imports with
  `--hidden-import`/`--collect-submodules` (winrt and uiautomation's comtypes are the likely ones).
- In the built app: hotkey works, bar shows, a real ask circles the right thing, Esc clears it.

### Do mode (2026-11-12)

The same bar also does things, not just finds them — immediately, one shot, never through the agent's task
system. `core/doer.py` (`parse_action` + `do`), wired into `PointMeUI.ask()` before the find path.

- "go to Amazon" / "go to amazon.com" / "open https://example.com": understands a site NAME, not only a URL
  (a built-in list of common sites; any other is searched for and the person picks, since 2026-12-29: the LLM is
  never asked for an address). If a browser window is
  already open it comes to the front and opens a NEW TAB in it (Ctrl+T), so the open page is never clobbered;
  if none is open it opens the default browser straight to the address. Either way the plane flies to the
  address bar, the real mouse follows, and the address is typed there.
- "click the print button": finds it like a "where is", the plane flies to it, the real mouse clicks it.
- "type hello world": types it where the cursor is. "type hello in the search box" clicks the box first.
- "press enter": presses a key (enter, escape, tab, space, backspace, delete, arrows, home, end, page up/down).
  Enter, Space and Delete are refused where they could send, press or delete something (`_may_press`).
- Only those four kinds, and nothing destructive. No closing windows or apps, no running programs, no buying,
  no sending, no passwords. Anything it can't do says so in plain words in the bar. The real mouse and keys
  still need a live try on a PC; the tests fake them.

### Fill in the form (2026-11-12)

"fill in the form" reads the form on screen and fills each box from the user's profile
(`config["profile"]` in the local config file, never in the repo). It matches boxes by
their label, every word of which has to fit (`_match_field`): email, name (first/last/middle/full), phone, address, city, state, zip,
country, date of birth, company, nickname. It clicks each box, selects all, and types
the value, top to bottom, like a person. Two hard rules: it never types a password
(a password/passcode/PIN box is skipped, never clicked and never asked about), and it
never submits the form — the filled form is left for the owner to review and submit.

A box it doesn't know (or one the profile has no value for yet) becomes a pending
question (`pending_questions.json` in the app's data dir). The agent chat asks one at
a time, oldest first, appended to a reply; the owner's answer is saved into
`config["profile"]` and the question is removed, so the box is filled next time.
Asked at most twice, so it doesn't nag.

### Assist mode: short chains, the person in charge (2026-11-16)

The owner's direction: the doer helps someone **sitting at their computer**, one step or a short chain, never an
automation flow (that's the separate AgentComputerUse project). `doer.parse_steps` + `doer.run`, called from
`PointMeUI.ask()`.

- **Up to 3 steps**, split at "and" / "then" / commas only when every part is an action ("go to Amazon and search
  for headphones", "type hello, then press enter"; "type salt and pepper" stays one step). The screen is read again
  between steps (`screen_read.snapshot`), after a pause for it to settle (3 s after a page opens). More than 3: it
  says so and does nothing. A part it doesn't understand is said, never dropped (before, "go to X and <anything>"
  silently did only the first part).
- **"search for X"**: the page's or app's own search box: click, replace, type, Enter.
- **Moving the mouse takes over**: between steps and between form boxes, if the mouse is more than 40 px from where
  Lite put it, it stops and says what it got done.
- **Risky clicks are the person's**: a click on something that buys, sends, deletes, submits, signs up… (the
  `RISKY_CLICK` words, from AgentComputerUse's rules.py) isn't made; the plane circles it instead.
- **Typing only into a text box**, never a password box, read back afterwards. Keys typed into a web page or an
  app set off its shortcuts (Gmail: "#" deletes). A web page is a read-only "Document"; Word's page isn't.

### Opening apps, notes, and asking which one (2026-11-16, the owner's call)

The owner decided the bar opens programs too, and asks when a request could mean more than one thing.

- **"open / launch / start X"** opens an app from the Start menu (`core/apps.py`: the shell's Apps folder, desktop
  and Store apps, read once in the background when "Where is…?" starts, ~1.7 s). "go to X" and anything that looks
  like an address are still websites. Not an app at all: the website, as before.
- **The chooser** (`NeonBar.choose`): when it's ambiguous, the options appear as neon chips under the bar, in the
  bar's own hand; a click or the number key picks, Esc or clicking away cancels. Asked when X is both an app and a
  known website ("Netflix: the app, or the website?"), or a few apps could be it ("teams").
- **"write a note saying …"** ("make a note: …", "jot down …"): where to? Notepad, Sticky Notes (the ones
  installed) or Lite's own notes (saved to Notes & Memory, no app). The pick is remembered (`point_me.note_app`) and
  offered first next time. "write X in Notepad" skips the question. A fresh note every time (Ctrl+N), and it checks
  the app is still in front before typing a word.
- **Command windows**: it opens one if asked, but never types into one (Command Prompt, PowerShell, Terminal):
  what's typed there runs.

Not yet, on purpose:
- **Clicking through UI Automation's Invoke** (more reliable than a mouse click, per test-automation practice and
  Microsoft's UFO²) changes how a click the owner has tried live behaves: try it live first.
- **Forms**: dropdowns, checkboxes, radio buttons and date pickers; fields matched by more than the label words.
- Gemini's computer-use model isn't usable: it has no free tier (GA 2026-10-30).

## Done when

- [ ] Hotkey opens the bar from any app; Esc closes it.
- [ ] "Where is the X?" circles the right thing in File Explorer, Edge, Settings and one Office/Notepad app, at
      100% and 125% or 150% display scaling.
- [ ] Clicks pass through the overlay; it never blocks the user.
- [ ] Not found and no-key cases say so in plain words.
- [ ] First use shows the privacy note; nothing is captured before OK.
- [ ] A paired phone gets 403 from `/api/point_me`.
- [ ] Setup's plane looks and behaves exactly as before.
- [ ] All tests pass; new code has tests where it isn't Win32 plumbing.
- [ ] Works in the installed build, not only from source.

## Open questions for the owner

- Hotkey: Ctrl+Alt+Space proposed. Some keyboard layouts use Ctrl+Alt as AltGr, so check that it doesn't
  interfere with typing.
- Later, step-by-step guidance ("How do I change my wallpaper?"): the plane points at each click in turn. Same
  pieces, one more loop. Out of scope for v1.
