"""Proactive engine: tracks open loops and re-checks them against fresh evidence."""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional
from core.config import load_config
from core.google_integration import GoogleClient, is_google_connected
from core.local_files import documents_modified_since
from core.memory import MemoryDB

logger = logging.getLogger("ProactiveEngine")


def is_proactive_enabled() -> bool:
    cfg = load_config()
    return bool(cfg.get("integrations", {}).get("proactive", {}).get("enabled", True))


class ProactiveEngine:
    def __init__(self, memory: MemoryDB):
        self.memory = memory
        self.google = GoogleClient()
        self.running = False
        self._thread: Optional[threading.Thread] = None

    def start(self, interval_seconds: int = 180):
        """Start the background proactive evaluation loop."""
        if self._thread and self._thread.is_alive():
            return
        self.running = True
        self._thread = threading.Thread(target=self._run_loop, args=(interval_seconds,), daemon=True)
        self._thread.start()
        logger.info("ProactiveEngine started.")

    def stop(self):
        self.running = False

    def _run_loop(self, interval: int):
        while self.running:
            try:
                if is_proactive_enabled():
                    self.evaluate_open_loops()
                    self.check_schedule_and_tasks()
            except Exception as e:
                logger.error(f"Error in proactive evaluation loop: {e}")
            time.sleep(interval)

    def evaluate_open_loops(self):
        """Evaluate open loops that are due against fresh evidence: only email that arrived, and documents that
        changed, after the loop was opened. (It used to take any match ever, so an old email with the same words
        closed a loop the moment it came due.)"""
        due_loops = self.memory.get_due_open_loops()
        if not due_loops:
            return

        for loop in due_loops[:5]:
            loop_id = loop["id"]
            subject = loop["subject"]
            opened = float(loop.get("created_at") or 0)

            evidence_items = []

            # 1. Check recent emails for subject keywords (if Google integration enabled)
            if is_google_connected():
                try:
                    # Gmail's after: takes a Unix time in seconds
                    emails = self.google.search_emails(query=f"{subject} after:{int(opened)}", limit=3)
                    for em in emails:
                        evidence_items.append(" ".join(f"Email from {em['from']}: {em['subject']} - {em['snippet']}".split()))
                except Exception:
                    pass

            # 2. Check local documents for fresh mentions
            try:
                files = documents_modified_since(subject, since=opened, max_results=3)
                for f in files:
                    evidence_items.append(f"Document updated: {f['filename']} ({f['path']})")
            except Exception:
                pass

            # Something that matches may still not be the answer (a shop's newsletter, another letter from the same
            # office), so it's shown and asked about; only the person closes it. (2026-12-29: a match used to close it.)
            shown = str(loop.get("evidence") or "").split("\n")
            fresh = [e for e in evidence_items if e not in shown]
            self.memory.update_open_loop_check(loop_id, next_check_hours=48.0)
            if fresh:
                self.memory.set_loop_evidence(loop_id, "\n".join([e for e in shown if e] + fresh))
                self.memory.add_proactive_notice(
                    subject=f"About '{subject}'",
                    content="I found this. Is it what you were waiting for?\n" + "\n".join(fresh),
                    kind="question",
                    why="It came in after you asked me to keep an eye on this",
                    loop_id=loop_id,
                )
                continue
            # Ask once: not a new question every 48 hours while the last one is still sitting unread
            follow_up = f"Follow-up: {subject}"
            if self.memory.has_unread_notice(follow_up):
                continue
            self.memory.add_proactive_notice(
                subject=follow_up,
                content=f"You were waiting on '{subject}'. Has anything happened with it?",
                kind="question",
                why="It's time to check on this, and I haven't seen anything new",
                loop_id=loop_id,
            )

    def check_schedule_and_tasks(self):
        """Check for pending high-priority tasks and upcoming calendar events."""
        # Check high priority pending tasks
        pending_tasks = self.memory.list_tasks(status="pending")
        high_pri = [t for t in pending_tasks if t["priority"] == "high"]
        if high_pri and len(high_pri) <= 3:
            # Check if we already notified recently
            notices = self.memory.list_proactive_notices(limit=5)
            already_reminded = any("High Priority Task" in n["subject"] for n in notices)
            if not already_reminded:
                t = high_pri[0]
                self.memory.add_proactive_notice(
                    subject=f"High Priority Task: {t['title']}",
                    content=f"Friendly reminder to look at '{t['title']}'. Priority is marked High.",
                    kind="suggestion",
                    why="High priority task pending in your task list",
                )
