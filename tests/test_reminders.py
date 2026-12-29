"""Reminders go off once, on time, in the app and as a desktop notification (core/reminders.py)."""
import datetime
import time
from pathlib import Path

import pytest

from core.memory import MemoryDB
from core.reminders import ReminderWatcher
from core.tools import AgentTools


@pytest.fixture
def memory(tmp_path):
    return MemoryDB(db_path=str(tmp_path / "reminders.db"))


def test_due_reminder_fires_once_everywhere(memory):
    seen = []
    watcher = ReminderWatcher(memory)
    watcher.add_listener(lambda title, msg: seen.append((title, msg)))
    now = time.time()
    memory.add_reminder("Call the pharmacy", trigger_at=now - 5)

    fired = watcher.check_once(now=now)
    assert [r["message"] for r in fired] == ["Call the pharmacy"]
    assert seen == [("Reminder", "Call the pharmacy")]
    notice = memory.list_proactive_notices(limit=1)[0]
    assert notice["kind"] == "reminder" and notice["content"] == "Call the pharmacy" and notice["status"] == "unread"

    assert watcher.check_once(now=now + 60) == []          # never twice
    assert len(seen) == 1


def test_not_yet_due_waits(memory):
    watcher = ReminderWatcher(memory)
    now = time.time()
    memory.add_reminder("Later", trigger_at=now + 300)
    assert watcher.check_once(now=now) == []
    assert [r["message"] for r in watcher.check_once(now=now + 301)] == ["Later"]


def test_missed_while_closed_says_when_it_was_due(memory):
    watcher = ReminderWatcher(memory)
    now = time.time()
    memory.add_reminder("Stretch", trigger_at=now - 3600)
    fired = watcher.check_once(now=now)
    assert fired[0]["late"]
    assert memory.list_proactive_notices(limit=1)[0]["content"].startswith("Stretch (was due at ")


def test_a_broken_notification_doesnt_stop_the_rest(memory):
    watcher = ReminderWatcher(memory)
    watcher.add_listener(lambda t, m: (_ for _ in ()).throw(RuntimeError("no tray")))
    now = time.time()
    memory.add_reminder("One", trigger_at=now - 2)
    memory.add_reminder("Two", trigger_at=now - 1)
    assert [r["message"] for r in watcher.check_once(now=now)] == ["One", "Two"]
    assert memory.get_pending_reminders(now=now) == []


def test_set_reminder_tool_then_it_goes_off(memory):
    tools = AgentTools(memory=memory)
    reply = tools.execute_tool("set_reminder", {"message": "Take out the trash", "minutes": 2})
    assert "Reminder set" in reply
    watcher = ReminderWatcher(memory)
    assert watcher.check_once() == []
    assert [r["message"] for r in watcher.check_once(now=time.time() + 121)] == ["Take out the trash"]


def test_background_thread_fires(memory):
    seen = []
    watcher = ReminderWatcher(memory, interval_seconds=0.05)
    watcher.add_listener(lambda t, m: seen.append(m))
    memory.add_reminder("Now", trigger_at=time.time() - 1)
    watcher.start()
    try:
        for _ in range(40):
            if seen:
                break
            time.sleep(0.05)
    finally:
        watcher.stop()
    assert seen == ["Now"]


def test_notice_banner_never_renders_html():
    app_js = (Path(__file__).resolve().parent.parent / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "proactiveBannerText.innerHTML" not in app_js


def test_a_reminder_for_a_clock_time_is_at_that_time(memory):
    """2026-12-29, filmed: "tomorrow at 10" was saved for 12:00, because the AI had to work out the minutes, and it told
    the person 10:00."""
    tools, day = AgentTools(memory), datetime.date.today() + datetime.timedelta(days=1)
    clock = lambda: datetime.datetime.fromtimestamp(memory.list_reminders()[-1]["trigger_at"])
    ten = datetime.datetime.combine(day, datetime.time(10))
    for said in (f"{day}T10:00", f"{day} 10:00", f"{day}T10:00:00Z"):
        for r in memory.list_reminders():
            memory.delete_reminder(r["id"])
        reply = tools.execute_tool("set_reminder", {"message": "Call the dentist", "at": said, "minutes": 1282})
        assert clock() == ten and "10:00 AM" in reply and ten.strftime("%A") in reply
    rid = memory.list_reminders()[0]["id"]
    assert "03:30 PM" in tools.execute_tool("change_reminder", {"reminder_id": rid, "at": f"{day}T15:30"})
    assert clock() == datetime.datetime.combine(day, datetime.time(15, 30))
    offered = {d["function"]["name"]: d["function"]["parameters"] for d in tools.get_tool_definitions()}
    assert all("at" in offered[n]["properties"] for n in ("set_reminder", "change_reminder"))
    assert offered["set_reminder"]["required"] == ["message"]


def test_a_time_alone_is_the_next_one_and_a_past_or_missing_one_is_said(memory):
    tools, now = AgentTools(memory), datetime.datetime.now()
    for form in ("%H:%M", "%I:%M %p"):
        said = (now - datetime.timedelta(minutes=5)).strftime(form)              # gone today: tomorrow
        tools.execute_tool("set_reminder", {"message": "x", "at": said})
        at = datetime.datetime.fromtimestamp(memory.list_reminders()[-1]["trigger_at"])
        assert now < at <= now + datetime.timedelta(days=1) and at.strftime(form) == said
    had = len(memory.list_reminders())
    for args in ({"at": "2020-01-01T10:00"}, {"at": "soonish"}, {}):
        assert tools.execute_tool("set_reminder", {"message": "x", **args}).startswith("No reminder was set")
    assert len(memory.list_reminders()) == had
