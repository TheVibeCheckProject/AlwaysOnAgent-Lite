"""Reminders that actually go off.

`set_reminder` (core/tools.py) saves a reminder with its time; this watcher checks every few seconds and, when one is
due, shows it three ways: a notice in the app (the banner, on the computer and the phone), a desktop notification
from the tray icon (run.py registers it), and it marks it done so it fires once. A reminder that came due while Lite
was closed goes off at the next start, saying when it was due.
"""
from __future__ import annotations

import datetime
import logging
import threading
import time
from typing import Callable, Dict, List, Optional

from core.memory import MemoryDB

logger = logging.getLogger("Reminders")

LATE_AFTER_S = 120          # more than this past its time: it came due while Lite wasn't running

Listener = Callable[[str, str], None]          # (title, message)


def _clock(ts: float) -> str:
    when = datetime.datetime.fromtimestamp(ts)
    text = when.strftime("%I:%M %p").lstrip("0")
    if when.date() != datetime.date.today():
        text = f"{when.strftime('%a %b')} {when.day}, {text}"
    return text


class ReminderWatcher:
    def __init__(self, memory: MemoryDB, interval_seconds: float = 10):
        self.memory = memory
        self.interval = interval_seconds
        self._listeners: List[Listener] = []
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()            # one check at a time, so nothing fires twice

    def add_listener(self, fn: Listener) -> None:
        """Called with (title, message) for each reminder that goes off, e.g. a desktop notification."""
        self._listeners.append(fn)

    def check_once(self, now: Optional[float] = None) -> List[Dict]:
        """Fires every reminder that's due. Returns what fired."""
        now = time.time() if now is None else now
        fired = []
        with self._lock:
            for r in self.memory.get_pending_reminders(now=now):
                message = r["message"].strip() or "Reminder"
                late = now - r["trigger_at"] > LATE_AFTER_S
                content = f"{message} (was due at {_clock(r['trigger_at'])})" if late else message
                self.memory.add_proactive_notice(
                    subject="Reminder", content=content, kind="reminder",
                    why="You asked to be reminded" + (", and it came due while Lite was closed" if late else ""),
                )
                self.memory.mark_reminder_done(r["id"])
                fired.append({**r, "late": late})
                for fn in self._listeners:
                    try:
                        fn("Reminder", content)
                    except Exception as e:                     # a notification failing never stops the rest
                        logger.warning("Reminder notification failed: %s", e)
        return fired

    def start(self, delay_seconds: float = 0) -> None:
        """Checks every `interval` seconds, the first after `delay_seconds` (time for the tray icon to appear, so a
        reminder missed while Lite was closed still gets its notification)."""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(delay_seconds,), name="reminders", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, delay: float) -> None:
        if self._stop.wait(delay):
            return
        while not self._stop.is_set():
            try:
                self.check_once()
            except Exception as e:
                logger.error("Checking reminders failed: %s", e)
            self._stop.wait(self.interval)
