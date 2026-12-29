"""Built-in desktop tools for AlwaysOnAgent Lite."""
from __future__ import annotations

import datetime
import platform
import re
import time
from typing import Any, Dict, List, Optional
import psutil
try:
    from ddgs import DDGS                         # the package's current name
except ImportError:                               # an older install: duckduckgo-search, its name until 8.x
    from duckduckgo_search import DDGS

from core.google_integration import (EXPIRED_MESSAGE, GoogleClient, GoogleSignInExpired, is_google_connected,
                                      is_google_enabled, signin_expired)
from core.local_files import (
    get_recent_documents,
    is_local_files_enabled,
    read_document_content,
    search_documents,
)
from core.memory import MemoryDB


def _when(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%A, %B %d, %Y at %I:%M %p")


# The AI says which moment, and the arithmetic is done here: asked for "minutes from now", it got "tomorrow at 10" two
# hours wrong, and told the person 10:00 (2026-12-29)
_AT = ("The day and time they named, in their local time, as YYYY-MM-DDTHH:MM (\"tomorrow at 10\" is tomorrow's date with "
       "T10:00). Use this whenever they name a time or a day.")
_MINUTES = "Only when they say how long from now (\"in 20 minutes\", \"in 2 hours\"): that many minutes. Never worked out from a clock time."


def _trigger(minutes: Any, at: Any) -> Optional[float]:
    """When a reminder goes off, from a local day and time or a wait in minutes; None when neither is given."""
    text, now = str(at or "").strip(), datetime.datetime.now()
    if not text:
        return None if minutes in (None, "") else time.time() + max(0.0, float(minutes)) * 60
    try:
        when = datetime.datetime.fromisoformat(re.sub(r"(?i)z$", "", text)).replace(tzinfo=None)   # still their own clock
        dated = len(text) > 5 and "-" in text
    except ValueError:
        when = dated = None
        for form in ("%H:%M", "%I:%M %p", "%I %p"):
            try:
                when = datetime.datetime.combine(now.date(), datetime.datetime.strptime(text.upper(), form).time())
                break
            except ValueError:
                pass
        if when is None:
            raise ValueError(f"{text!r} isn't a day and time. Use YYYY-MM-DDTHH:MM.") from None
    if not dated and when <= now:                                               # only a time, and it's gone today
        when += datetime.timedelta(days=1)
    if when < now - datetime.timedelta(minutes=1):
        raise ValueError(f"{_when(when.timestamp())} has already passed. It is {_when(now.timestamp())} now. "
                         "Use the right date, or ask them which day they mean.")
    return when.timestamp()


class AgentTools:
    def __init__(self, memory: MemoryDB):
        self.memory = memory
        self.google = GoogleClient()

    def get_tool_definitions(self) -> List[Dict[str, Any]]:
        """Return OpenAI-compatible tool definitions."""
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "search_web",
                    "description": "Search the live web for recent information, facts, news, and guides.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "The search query to look up on the web",
                            }
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_system_status",
                    "description": "Check the user's laptop or desktop status: CPU usage, memory, disk, battery level.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "save_note",
                    "description": "Save a persistent quick note or draft for the user.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "Brief title for the note"},
                            "content": {"type": "string", "description": "Full text content of the note"},
                        },
                        "required": ["title", "content"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_notes",
                    "description": "List the user's saved notes.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "remember_fact",
                    "description": "Store an important personal fact or preference about the user in long-term memory.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "fact": {
                                "type": "string",
                                "description": "The standalone fact or preference to remember about the user",
                            },
                            "category": {
                                "type": "string",
                                "description": "Category such as work, personal, preferences, tech",
                            },
                        },
                        "required": ["fact"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "set_reminder",
                    "description": "Set a reminder notification for the user. Give either at or minutes, never both. "
                                   "Tell them the day and time this tool replies with.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "message": {"type": "string", "description": "What to remind the user about"},
                            "at": {"type": "string", "description": _AT},
                            "minutes": {"type": "number", "description": _MINUTES},
                        },
                        "required": ["message"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_reminders",
                    "description": "List the user's upcoming reminders, with their IDs.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "change_reminder",
                    "description": "Change an upcoming reminder's time or wording. Use list_reminders first for its ID.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "reminder_id": {"type": "integer", "description": "ID of the reminder"},
                            "at": {"type": "string", "description": _AT},
                            "minutes": {"type": "number", "description": _MINUTES},
                            "message": {"type": "string", "description": "New wording"},
                        },
                        "required": ["reminder_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "cancel_reminder",
                    "description": "Cancel an upcoming reminder. Use list_reminders first for its ID.",
                    "parameters": {
                        "type": "object",
                        "properties": {"reminder_id": {"type": "integer", "description": "ID of the reminder"}},
                        "required": ["reminder_id"],
                    },
                },
            },
            # --- Tasks (separate from notes) ---
            {
                "type": "function",
                "function": {
                    "name": "add_task",
                    "description": "Add an action item or todo to the user's task list (separate from notes).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "Task summary or action item"},
                            "priority": {
                                "type": "string",
                                "enum": ["low", "medium", "high"],
                                "description": "Priority level",
                            },
                            "due_date": {"type": "string", "description": "Optional due date or deadline"},
                            "description": {"type": "string", "description": "Optional details"},
                        },
                        "required": ["title"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_tasks",
                    "description": "View current task items (pending or completed).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "status": {
                                "type": "string",
                                "enum": ["pending", "completed", "all"],
                                "description": "Filter by status (default pending)",
                            }
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "complete_task",
                    "description": "Mark a task item as completed by ID.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "task_id": {"type": "integer", "description": "ID of task to complete"}
                        },
                        "required": ["task_id"],
                    },
                },
            },
            # --- Open Loops & Proactive tracking ---
            {
                "type": "function",
                "function": {
                    "name": "track_open_loop",
                    "description": "Track an open loop or pending outcome that the agent should proactively check on (e.g. waiting for email reply, decision, parcel, or event).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "subject": {"type": "string", "description": "What is being waited on or followed up"},
                            "details": {"type": "string", "description": "Context or keywords to watch for"},
                            "check_after_hours": {
                                "type": "number",
                                "description": "Hours to wait before first proactive evidence check (default 24)",
                            },
                        },
                        "required": ["subject"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_open_loops",
                    "description": "List currently tracked open loops and things being waited on.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "close_open_loop",
                    "description": "Stop tracking something the user was waiting on: it has happened, or they no longer "
                                   "want to be asked. Only when the user says so. Use list_open_loops first for its ID.",
                    "parameters": {
                        "type": "object",
                        "properties": {"loop_id": {"type": "integer", "description": "ID of the open loop"}},
                        "required": ["loop_id"],
                    },
                },
            },
        ]

        # Google Workspace tools when connected, and when the sign-in has expired, so asking about email gets
        # "reconnect Google" rather than the tools quietly missing
        if is_google_connected() or (is_google_enabled() and signin_expired()):
            tools.extend([
                {
                    "type": "function",
                    "function": {
                        "name": "get_unread_emails",
                        "description": "Check the user's unread emails from Gmail.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "limit": {"type": "integer", "description": "Number of emails to fetch (default 5)"}
                            },
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "search_emails",
                        "description": "Search Gmail for specific emails or senders.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "query": {"type": "string", "description": "Search query or sender name"}
                            },
                            "required": ["query"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "get_calendar_events",
                        "description": "Check upcoming events and schedule on the user's Google Calendar.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "days": {"type": "integer", "description": "Number of days ahead to look (default 3)"}
                            },
                        },
                    },
                },
            ])

        # Add Local File tools if enabled
        if is_local_files_enabled():
            tools.extend([
                {
                    "type": "function",
                    "function": {
                        "name": "search_local_documents",
                        "description": "Search for documents, code, or files on the user's computer (Documents, Desktop, Downloads).",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "query": {"type": "string", "description": "Filename or keyword to find"}
                            },
                            "required": ["query"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "read_local_document",
                        "description": "Read the text contents of a document on the user's computer.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "filepath": {"type": "string", "description": "Full file path to read"}
                            },
                            "required": ["filepath"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "list_recent_documents",
                        "description": "List documents modified recently on the user's computer.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "days": {"type": "integer", "description": "Days to look back (default 7)"}
                            },
                        },
                    },
                },
            ])

        return tools

    def execute_tool(self, name: str, args: Dict[str, Any]) -> str:
        """Execute a tool by name and return string output."""
        try:
            if name == "search_web":
                return self._search_web(args.get("query", ""))
            elif name == "get_system_status":
                return self._get_system_status()
            elif name == "save_note":
                return self._save_note(args.get("title", ""), args.get("content", ""))
            elif name == "list_notes":
                return self._list_notes()
            elif name == "remember_fact":
                return self._remember_fact(args.get("fact", ""), args.get("category", "general"))
            elif name == "set_reminder":
                return self._set_reminder(args.get("message", ""), args.get("minutes"), args.get("at"))
            elif name == "list_reminders":
                return self._list_reminders()
            elif name == "change_reminder":
                return self._change_reminder(int(args.get("reminder_id", 0)), args.get("minutes"), args.get("message"),
                                             args.get("at"))
            elif name == "cancel_reminder":
                ok = self.memory.delete_reminder(int(args.get("reminder_id", 0)))
                return "Reminder cancelled." if ok else "There's no upcoming reminder with that ID."
            # Tasks
            elif name == "add_task":
                return self._add_task(
                    title=args.get("title", ""),
                    priority=args.get("priority", "medium"),
                    due_date=args.get("due_date", ""),
                    description=args.get("description", ""),
                )
            elif name == "list_tasks":
                return self._list_tasks(status=args.get("status", "pending"))
            elif name == "complete_task":
                return self._complete_task(int(args.get("task_id", 0)))
            # Open Loops
            elif name == "track_open_loop":
                return self._track_open_loop(
                    subject=args.get("subject", ""),
                    details=args.get("details", ""),
                    check_after_hours=float(args.get("check_after_hours", 24)),
                )
            elif name == "list_open_loops":
                return self._list_open_loops()
            elif name == "close_open_loop":
                ok = self.memory.resolve_open_loop(int(args.get("loop_id", 0)))
                return "Done. It isn't being tracked any more." if ok else "There's no open loop with that ID."
            # Google Workspace
            elif name == "get_unread_emails":
                return self._get_unread_emails(limit=int(args.get("limit", 5)))
            elif name == "search_emails":
                return self._search_emails(args.get("query", ""))
            elif name == "get_calendar_events":
                return self._get_calendar_events(days=int(args.get("days", 3)))
            # Local Documents
            elif name == "search_local_documents":
                return self._search_local_documents(args.get("query", ""))
            elif name == "read_local_document":
                return self._read_local_document(args.get("filepath", ""))
            elif name == "list_recent_documents":
                return self._list_recent_documents(days=int(args.get("days", 7)))
            else:
                return f"Error: Unknown tool '{name}'."
        except GoogleSignInExpired:
            return EXPIRED_MESSAGE
        except Exception as e:
            return f"Error executing tool {name}: {str(e)}"

    def _search_web(self, query: str) -> str:
        if not query.strip():
            return "No query provided."
        try:
            with DDGS() as ddgs:
                results = list(ddgs.text(query, max_results=5))
            if not results:
                return f"No results found for '{query}'."
            formatted = []
            for idx, r in enumerate(results, 1):
                title = r.get("title", "Untitled")
                href = r.get("href", "")
                body = r.get("body", "")
                formatted.append(f"{idx}. [{title}]({href})\n{body}")
            return "\n\n".join(formatted)
        except Exception as e:
            return f"Search error: {e}"

    def _get_system_status(self) -> str:
        cpu = psutil.cpu_percent(interval=0.1)
        ram = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        battery = psutil.sensors_battery()

        lines = [
            f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
            f"CPU Usage: {cpu}%",
            f"RAM Usage: {ram.percent}% ({ram.used // (1024**2)} MB / {ram.total // (1024**2)} MB)",
            f"Disk Free: {disk.free // (1024**3)} GB of {disk.total // (1024**3)} GB",
        ]
        if battery:
            plugged = "Plugged in" if battery.power_plugged else "On battery"
            lines.append(f"Battery: {battery.percent:.0f}% ({plugged})")
        else:
            lines.append("Battery: Desktop / No battery detected")
        return "\n".join(lines)

    def _save_note(self, title: str, content: str) -> str:
        nid = self.memory.save_note(title=title, content=content)
        return f"Note saved successfully with ID #{nid}."

    def _list_notes(self) -> str:
        notes = self.memory.list_notes()
        if not notes:
            return "You have no saved notes yet."
        output = []
        for n in notes:
            dt = datetime.datetime.fromtimestamp(n["created_at"]).strftime("%Y-%m-%d %H:%M")
            output.append(f"#{n['id']} [{n['title']}] ({dt})\n{n['content']}")
        return "\n\n".join(output)

    def _remember_fact(self, fact: str, category: str) -> str:
        mid = self.memory.add_memory(fact=fact, category=category)
        return f"Remembered in long-term memory: '{fact}' (ID #{mid})"

    def _set_reminder(self, message: str, minutes: Any, at: Any = None) -> str:
        try:
            trigger_at = _trigger(minutes, at)
        except ValueError as e:
            return f"No reminder was set: {e}"
        if trigger_at is None:
            return "No reminder was set: it needs a time. Ask them when."
        rid = self.memory.add_reminder(message=message, trigger_at=trigger_at)
        return f"Reminder set for {_when(trigger_at)}: '{message}' (ID #{rid})"

    def _list_reminders(self) -> str:
        reminders = self.memory.list_reminders()
        if not reminders:
            return "There are no upcoming reminders."
        return "\n".join(f"#{r['id']} {_when(r['trigger_at'])}: {r['message']}" for r in reminders)

    def _change_reminder(self, reminder_id: int, minutes: Any, message: Any, at: Any = None) -> str:
        try:
            trigger_at = _trigger(minutes, at)
        except ValueError as e:
            return f"The reminder wasn't changed: {e}"
        r = self.memory.change_reminder(reminder_id, message=str(message or ""), trigger_at=trigger_at)
        return f"Changed. The reminder is now {_when(r['trigger_at'])}: '{r['message']}'" if r \
            else "There's no upcoming reminder with that ID."

    # --- Tasks implementation ---
    def _add_task(self, title: str, priority: str, due_date: str, description: str) -> str:
        tid = self.memory.add_task(title=title, description=description, priority=priority, due_date=due_date)
        due_str = f" (Due: {due_date})" if due_date else ""
        return f"Task #{tid} added: '{title}' [{priority.upper()}]{due_str}"

    def _list_tasks(self, status: str) -> str:
        st = None if status == "all" else status
        tasks = self.memory.list_tasks(status=st)
        if not tasks:
            return f"No {status or 'pending'} tasks found."
        lines = []
        for t in tasks:
            check = "[x]" if t["status"] == "completed" else "[ ]"
            due = f" (Due: {t['due_date']})" if t.get("due_date") else ""
            lines.append(f"{check} #{t['id']} [{t['priority'].upper()}] {t['title']}{due}")
        return "\n".join(lines)

    def _complete_task(self, task_id: int) -> str:
        ok = self.memory.complete_task(task_id)
        return f"Task #{task_id} marked as completed." if ok else f"Task #{task_id} not found."

    # --- Open Loops implementation ---
    def _track_open_loop(self, subject: str, details: str, check_after_hours: float) -> str:
        lid = self.memory.add_open_loop(subject=subject, details=details, check_after_hours=check_after_hours)
        return f"Tracking open loop #{lid}: '{subject}'. I will proactively check for fresh evidence in {check_after_hours:.0f} hours."

    def _list_open_loops(self) -> str:
        loops = self.memory.list_open_loops(status="open")
        if not loops:
            return "No active open loops currently being tracked."
        lines = []
        for l in loops:
            dt = datetime.datetime.fromtimestamp(l["check_after"]).strftime("%Y-%m-%d %H:%M")
            lines.append(f"#{l['id']} '{l['subject']}' (Next check: {dt})")
        return "\n".join(lines)

    # --- Google Workspace implementation ---
    def _get_unread_emails(self, limit: int) -> str:
        emails = self.google.get_unread_emails(limit=limit)
        if not emails:
            return "No unread emails found in your inbox."
        lines = []
        for idx, em in enumerate(emails, 1):
            lines.append(f"{idx}. From: {em['from']}\n   Subject: {em['subject']}\n   Snippet: {em['snippet']}")
        return "\n\n".join(lines)

    def _search_emails(self, query: str) -> str:
        emails = self.google.search_emails(query=query, limit=5)
        if not emails:
            return f"No emails found matching '{query}'."
        lines = []
        for idx, em in enumerate(emails, 1):
            lines.append(f"{idx}. From: {em['from']}\n   Subject: {em['subject']}\n   Snippet: {em['snippet']}")
        return "\n\n".join(lines)

    def _get_calendar_events(self, days: int) -> str:
        events = self.google.get_upcoming_events(days=days)
        if not events:
            return f"No upcoming calendar events found for the next {days} days."
        lines = []
        for idx, ev in enumerate(events, 1):
            loc = f" at {ev['location']}" if ev.get("location") else ""
            lines.append(f"{idx}. {ev['title']} - Start: {ev['start']}{loc}")
        return "\n".join(lines)

    # --- Local Documents implementation ---
    def _search_local_documents(self, query: str) -> str:
        files = search_documents(query=query, max_results=5)
        if not files:
            return f"No local documents found matching '{query}' in Documents, Desktop, or Downloads."
        lines = []
        for idx, f in enumerate(files, 1):
            dt = datetime.datetime.fromtimestamp(f["modified"]).strftime("%Y-%m-%d")
            lines.append(f"{idx}. {f['filename']} ({f['size'] // 1024} KB, modified {dt})\n   Path: {f['path']}")
        return "\n".join(lines)

    def _read_local_document(self, filepath: str) -> str:
        return read_document_content(filepath=filepath)

    def _list_recent_documents(self, days: int) -> str:
        docs = get_recent_documents(days=days, limit=10)
        if not docs:
            return f"No documents modified in the last {days} days."
        lines = []
        for idx, d in enumerate(docs, 1):
            dt = datetime.datetime.fromtimestamp(d["modified"]).strftime("%Y-%m-%d %H:%M")
            lines.append(f"{idx}. {d['filename']} ({dt})\n   Path: {d['path']}")
        return "\n".join(lines)
