"""Desktop Launcher and System Tray Runner for AlwaysOnAgent Lite."""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional, Sequence, Tuple

# --fresh: Lite as if just installed (the setup wizard from the start) in a throwaway settings folder, so the real one
# (~/.alwayson_lite) isn't touched. It has to be set before core.config reads ALWAYSON_HOME on import, and it's wiped
# at the start of each --fresh run (the app can exit without running cleanup code)
FRESH_HOME = Path(tempfile.gettempdir()) / "alwayson-lite-fresh"
if "--fresh" in sys.argv[1:]:
    shutil.rmtree(FRESH_HOME, ignore_errors=True)
    os.environ["ALWAYSON_HOME"] = str(FRESH_HOME)

# The installed app (a windowed build) has no console: sys.stdout and sys.stderr are None, and uvicorn and logging
# crash writing to them. They go to a log file in the settings folder instead, which also helps when something's wrong.
if sys.stdout is None or sys.stderr is None:
    _log_dir = Path(os.environ.get("ALWAYSON_HOME", Path.home() / ".alwayson_lite"))
    _log_dir.mkdir(parents=True, exist_ok=True)
    _log_file = open(_log_dir / "lite.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _log_file
    sys.stderr = sys.stderr or _log_file

import urllib.request
import uvicorn
import webview
from core.config import is_onboarded, load_config
from core.network import get_pairing_url, port_is_free
import server.app as server_app
from core.tray_icon import create_tray_image
from server.app import app, reminder_watcher

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("AlwaysOnLite")


def borderless(width: int, height: int) -> dict:
    """Size and centered position for a borderless window whose page is width x height. On Windows, pywebview takes
    a normal window's border and title bar (16 x 39 px at 100%) off a frameless window too (measured 2026-10-28:
    640x480 came out 624x441), so they're added back."""
    if sys.platform == "win32":
        width, height = width + 16, height + 39
    place = {"width": width, "height": height}
    try:
        screen = webview.screens[0]
        place["x"] = max(0, (screen.width - width) // 2)
        place["y"] = max(0, (screen.height - height) // 2)
    except Exception:
        pass                                      # no screen info: pywebview places it
    return place


class WindowBridge:
    """What the splash and setup pages can call (pywebview's js_api: window.pywebview.api.<name>). The app is kept
    in an underscore attribute, which pywebview doesn't hand to the page."""

    def __init__(self, app_instance: "DesktopApp"):
        self._app = app_instance

    def splash_loaded(self):
        self._app._splash_seen = True

    def enter(self):
        self._app.enter()

    def setup_done(self, semantic=False):
        self._app.setup_done(bool(semantic))

    def quit(self):
        self._app.exit_app()


class DesktopApp:
    def __init__(self, port: int = 8080, headless: bool = False, start_in_tray: bool = False):
        self.port = port
        self.headless = headless
        self.start_in_tray = start_in_tray        # started with Windows: wait in the tray, no splash
        self.window: Optional[webview.Window] = None
        self.splash: Optional[webview.Window] = None    # the borderless launch window (open_splash_and_setup)
        self.url = ""
        self.tray = None
        self.server_thread = None
        self.server = None
        self.phone_server = None                  # the phones' door: only while phone access is on
        self.phone_port = port + 100
        self.point_me = None                      # "Where is…?" (core/point_me_ui.py)

    def start_server(self):
        """The app's own server, for this computer only (so Windows never asks about the network for it), and the
        phones' door if phone access is on."""
        self.server = uvicorn.Server(uvicorn.Config(app=app, host="127.0.0.1", port=self.port, log_level="warning",
                                                   access_log=False))
        self.server_thread = threading.Thread(target=self.server.run, daemon=True)
        self.server_thread.start()
        logger.info(f"AlwaysOnAgent Lite running on http://127.0.0.1:{self.port}")
        # The phones' usual port, or the next one when another program has it (the phone's code then says that one)
        self.phone_port = next((p for p in range(self.phone_port, self.phone_port + 10) if port_is_free(p)), self.phone_port)
        server_app.phone_port = self.phone_port
        server_app.phone_access_hook = self.set_phone_access
        if load_config().get("phone_access"):
            self.set_phone_access(True)

    def set_phone_access(self, on: bool):
        """Opens or closes the phones' door: the same app on its own port, on every network (Wi-Fi and Tailscale).
        Opening it the first time is what makes Windows ask whether Lite may use the network; setup shows that box
        just before. The desktop keeps its own private server, so nothing restarts."""
        if on and not self.phone_server:
            self.phone_server = uvicorn.Server(uvicorn.Config(app=app, host="0.0.0.0", port=self.phone_port,
                                                              log_level="warning", access_log=False))
            threading.Thread(target=self.phone_server.run, daemon=True).start()
            logger.info(f"Phone access on: {get_pairing_url(port=self.phone_port)}")
        elif not on and self.phone_server:
            self.phone_server.should_exit = True
            self.phone_server = None
            logger.info("Phone access off")

    def show_window(self):
        if self.window:
            try:
                self.window.restore()
                self.window.show()
            except Exception:
                pass

    def tell_the_maker(self):
        """The button on a lesson that got stuck: Lite's window, with the report to read and send (core/report.py)."""
        self.show_window()
        try:
            self.window.evaluate_js("openReport()")
        except Exception as e:
            logger.warning(f"Couldn't open the report: {e}")

    def hide_window(self):
        if self.window:
            try:
                self.window.hide()
            except Exception:
                pass

    def start_point_me(self, url: str):
        """ "Where is…?": a hotkey from any app opens a small chat bar; the plane circles what they ask about."""
        try:
            from core.point_me_ui import PointMeUI

            ui = PointMeUI()
            if ui.setup():
                self.point_me = server_app.plane_hook = ui
                ui.teacher.tell = self.tell_the_maker
        except Exception as e:                    # never lets this stop Lite from starting
            logger.warning(f"Where is…? couldn't start: {e}")

    def open_in_browser(self):
        webbrowser.open(f"http://localhost:{self.port}")

    def exit_app(self):
        logger.info("Exiting AlwaysOnAgent Lite...")
        if self.point_me:
            self.point_me.stop()
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        if self.window:
            try:
                self.window.destroy()
            except Exception:
                pass
        for server in (self.server, self.phone_server):
            if server:
                try:
                    server.should_exit = True
                except Exception:
                    pass
        import os
        os._exit(0)

    # ------------------------------------------------ the borderless splash and setup windows
    def open_splash_and_setup(self, url: str):
        """One borderless launch window, no title bar or border, like installed software: the splash, and on first
        run setup in the same window, so Enter can carry one into the other (two windows can't animate between
        them). Closing it before the app opens quits."""
        self._entered = False
        self._splash_seen = False
        self._gate = threading.Lock()
        # Not on_top: setup sends people to their browser, and pywebview on Windows changes TopMost from the calling
        # thread, which froze the window when the page asked to turn it off (2026-10-28)
        self.splash = webview.create_window(
            title="AlwaysOnAgent Lite", url=f"{url}/?window=splash", **borderless(980, 700),
            frameless=True, easy_drag=False, resizable=False, background_color="#05040a",
            text_select=True, js_api=WindowBridge(self),
        )
        # Closed by the user (Alt+F4, setup's ×) rather than by going on to the app: quit
        self.splash.events.closed += lambda: None if self._entered else self.exit_app()
        # If the splash page never loads (no Enter to click), the app opens anyway
        threading.Timer(20, self._splash_check).start()

    def _splash_check(self):
        if not self._splash_seen:
            logger.warning("The splash page didn't load: going on without it")
            self.enter()

    def enter(self):
        """Already set up: Enter (after the splash fades out) opens the app window."""
        self._open_app()

    def setup_done(self, semantic: bool = False):
        """Setup finished: the app window reloads (now set up), shows the welcome, and opens."""
        if self.window:
            self.window.load_url(f"{self.url}/?window=main&welcomed={'semantic' if semantic else '1'}")
        self._open_app()

    def _open_app(self):
        with self._gate:
            if self._entered:                     # already gone on (a second click, or the safety timer)
                return
            self._entered = True
            self.show_window()
            self._close(self.splash)
            self.splash = None

    @staticmethod
    def _close(window):
        if window:
            try:
                window.destroy()
            except Exception:
                pass

    def setup_tray(self):
        try:
            import pystray

            menu = pystray.Menu(
                pystray.MenuItem("Open Assistant", lambda: self.show_window(), default=True),
                pystray.MenuItem("Open in Browser", lambda: self.open_in_browser()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit AlwaysOnAgent", lambda: self.exit_app()),
            )
            self.tray = pystray.Icon(
                "AlwaysOnAgentLite",
                create_tray_image(),
                "AlwaysOnAgent Lite (Active)",
                menu,
            )
            tray_thread = threading.Thread(target=self.tray.run, daemon=True)
            tray_thread.start()
            reminder_watcher.add_listener(self.notify)
        except Exception as e:
            logger.warning(f"System tray could not be initialized: {e}")

    def notify(self, title: str, message: str):
        """A desktop notification from the tray icon (pystray: a Windows notification, kept in the notification
        center). Reminders also show in the app's banner, so nothing is lost where this can't show."""
        if self.tray and getattr(self.tray, "HAS_NOTIFICATION", False):
            self.tray.notify(message, title)

    def run(self):
        self.start_server()
        time.sleep(1.0)  # Wait for server to bind

        if self.headless:
            logger.info("Running in headless mode. Press Ctrl+C to stop.")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                self.exit_app()
            return

        self.setup_tray()

        url = f"http://127.0.0.1:{self.port}"
        self.url = url
        # Settings > Backup downloads a .zip: with this on, pywebview asks where to save it (a Windows Save box);
        # off, the window drops downloads silently. Links to other sites still open in the browser.
        webview.settings["ALLOW_DOWNLOADS"] = True
        try:
            # The app window loads hidden behind the splash, so it's ready the moment Enter is clicked
            self.window = webview.create_window(
                title="AlwaysOnAgent Lite",
                url=f"{url}/?window=main",
                width=1100,
                height=780,
                min_size=(420, 600),
                background_color="#0f111a",
                text_select=True,
                hidden=True,
            )
            server_app.show_window_hook = self.show_window     # opening Lite again brings this window up
            self.start_point_me(url)
            if self.start_in_tray and is_onboarded():
                # Started with Windows: Lite waits in the tray (Open Assistant shows it); setup still shows if not done
                logger.info("Started in the tray")
            else:
                self.open_splash_and_setup(url)

            def on_closing():
                cfg_now = load_config()
                if cfg_now.get("minimize_to_tray", True):
                    logger.info("Window close requested: minimizing to system tray (server remains active).")
                    self.hide_window()
                    return False  # Cancels destroy, keeps tray & server alive
                else:
                    logger.info("Window close requested: full exit (closing connections and server).")
                    self.exit_app()
                    return True

            self.window.events.closing += on_closing

            # Start pywebview loop
            webview.start()
            # If pywebview loop finishes naturally
            self.exit_app()
        except Exception as e:
            logger.warning(f"PyWebView failed to launch native window ({e}). Opening in default browser...")
            self.open_in_browser()
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                self.exit_app()


def already_running(port: int) -> bool:
    """Is Lite already running here (in the tray, say)? If so it's asked to show its window, so opening Lite twice
    brings it up instead of starting a second copy that can't get the port."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/window/show", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.status == 200 and "shown" in json.loads(resp.read(1000))    # another program may say 200 too
    except Exception:
        return False


def find_port(ports: Sequence[int]) -> Tuple[Optional[int], bool]:
    """(the port to use, whether Lite is already running there). The first port is Lite's own; the rest are for when
    another program has it, which used to leave Lite's window showing that program. None when they're all taken."""
    free = None
    for port in ports:
        if port_is_free(port):
            free = free or port
        elif already_running(port):
            return port, True
    return free, False


def main():
    parser = argparse.ArgumentParser(description="AlwaysOnAgent Lite")
    parser.add_argument("--port", type=int, default=None, help="Port to listen on (default 8080; 8081 with --fresh)")
    parser.add_argument("--headless", action="store_true", help="Run without UI window")
    parser.add_argument("--browser", action="store_true", help="Launch in default browser instead of webview")
    parser.add_argument("--tray", action="store_true",
                        help="Start in the system tray without a window (how Lite starts with Windows)")
    parser.add_argument("--fresh", action="store_true",
                        help="Start as if just installed (setup from the beginning) without touching your own setup")
    args = parser.parse_args()
    if args.fresh:
        logger.info(f"Fresh start: settings in {FRESH_HOME}, your own setup isn't touched")
    first = 8081 if args.fresh else 8080                   # --fresh can run beside your own Lite
    port, running = find_port([args.port] if args.port else [first, *range(first + 10, first + 100, 10)])
    if running and not args.headless and not args.browser:
        logger.info("Lite is already running: brought its window up instead of starting again")
        return
    if port is None or running:
        logger.error(f"Port {port or args.port or first} is already in use. Start Lite with --port and another number.")
        sys.exit(1)
    if port != (args.port or first):
        logger.info(f"Another program is using port {first}, so Lite is on {port}")

    app_instance = DesktopApp(port=port, headless=args.headless or args.browser, start_in_tray=args.tray)
    if args.browser:
        app_instance.start_server()
        app_instance.open_in_browser()
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            app_instance.exit_app()
    else:
        app_instance.run()


if __name__ == "__main__":
    main()
