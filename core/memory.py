"""Persistent SQLite Memory and Storage with FTS5 Keyword & Ollama Semantic Search."""
from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple
from core.config import get_data_dir, load_config
from core.ollama_installer import cosine_similarity, get_embedding

DB_PATH = get_data_dir() / "memory.db"


def _answered(conn: sqlite3.Connection, loop_id: int) -> None:
    conn.execute("UPDATE proactive_notices SET status = 'read' WHERE loop_id = ? AND status = 'unread'", (loop_id,))


class MemoryDB:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = str(db_path or DB_PATH)
        self._init_db()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._conn() as conn:
            # Chat history table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT DEFAULT 'desktop',
                    metadata TEXT DEFAULT '{}'
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_time ON messages(timestamp)")

            # Long-term semantic/fact memories
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL,
                    category TEXT DEFAULT 'general',
                    fact TEXT NOT NULL,
                    relevance_score REAL DEFAULT 1.0
                )
            """)

            # Embeddings table for semantic similarity search
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memory_embeddings (
                    memory_id INTEGER PRIMARY KEY,
                    embedding TEXT NOT NULL,
                    FOREIGN KEY(memory_id) REFERENCES memories(id) ON DELETE CASCADE
                )
            """)

            # FTS5 full-text search index for keyword memory search
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    fact,
                    content='memories',
                    content_rowid='id'
                )
            """)

            # Triggers to keep FTS updated
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts(rowid, fact) VALUES (new.id, new.fact);
                END;
            """)
            conn.execute("""
                CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, fact) VALUES('delete', old.id, old.fact);
                    DELETE FROM memory_embeddings WHERE memory_id = old.id;
                END;
            """)

            # Notes table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL,
                    updated_at REAL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL
                )
            """)

            # Reminders table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL,
                    trigger_at REAL,
                    message TEXT NOT NULL,
                    completed INTEGER DEFAULT 0
                )
            """)

            # Tasks table (separate from notes)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL,
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    priority TEXT DEFAULT 'medium',
                    due_date TEXT DEFAULT '',
                    status TEXT DEFAULT 'pending',
                    completed_at REAL DEFAULT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)")

            # Open Loops table (waiting on outcomes, decisions, fresh evidence)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS open_loops (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL,
                    subject TEXT NOT NULL,
                    details TEXT DEFAULT '',
                    status TEXT DEFAULT 'open',
                    check_after REAL,
                    last_checked REAL DEFAULT 0,
                    evidence TEXT DEFAULT '',
                    resolved_at REAL DEFAULT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_loops_status ON open_loops(status)")

            # Proactive notices feed
            conn.execute("""
                CREATE TABLE IF NOT EXISTS proactive_notices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL,
                    kind TEXT DEFAULT 'notice',
                    subject TEXT NOT NULL,
                    content TEXT NOT NULL,
                    why TEXT DEFAULT '',
                    status TEXT DEFAULT 'unread'
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_notices_status ON proactive_notices(status)")
            # Which open loop a notice asks about (2026-12-29), so it can be answered where it's shown
            if "loop_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(proactive_notices)")}:
                conn.execute("ALTER TABLE proactive_notices ADD COLUMN loop_id INTEGER DEFAULT NULL")

    # ---------------- Chat history ----------------
    def add_message(self, role: str, content: str, source: str = "desktop",
                    metadata: Optional[Dict[str, Any]] = None) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO messages (timestamp, role, content, source, metadata) VALUES (?, ?, ?, ?, ?)",
                (time.time(), role, content, source, json.dumps(metadata or {})),
            )
            return cur.lastrowid or 0

    def get_recent_messages(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, timestamp, role, content, source FROM messages ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            messages = [dict(r) for r in reversed(rows)]
            return messages

    def outside_text_in(self, message_ids: List[int]) -> Dict[int, List[str]]:
        """Which of these messages can hold text from outside (email, files, web pages), and the tools it came from."""
        found: Dict[int, List[str]] = {}
        with self._conn() as conn:
            marks = ",".join("?" * len(message_ids))
            for r in conn.execute(f"SELECT id, metadata FROM messages WHERE id IN ({marks})", list(message_ids)):
                try:
                    tools = [str(t) for t in json.loads(r["metadata"] or "{}").get("outside", [])]
                except (ValueError, TypeError, AttributeError):
                    continue
                if tools:
                    found[r["id"]] = tools
        return found

    def count_messages(self) -> int:
        with self._conn() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])

    def clear_messages(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM messages")

    # ---------------- Long term memories ----------------
    def add_memory(self, fact: str, category: str = "general") -> int:
        fact = fact.strip()
        if not fact:
            return 0
        # The embedding first, outside the database: Ollama can take seconds, and holding the write open that long
        # left every other writer waiting ("database is locked")
        emb = None
        cfg = load_config()
        if cfg.get("use_semantic_memory"):
            emb = get_embedding(fact, model_name=cfg.get("embedding_model", "all-minilm"))
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO memories (created_at, category, fact) VALUES (?, ?, ?)",
                (time.time(), category, fact),
            )
            mid = cur.lastrowid or 0
            if emb:
                conn.execute(
                    "INSERT OR REPLACE INTO memory_embeddings (memory_id, embedding) VALUES (?, ?)",
                    (mid, json.dumps(emb)),
                )
            return mid

    def backfill_embeddings(self, limit: int = 500) -> int:
        """Embeds memories that have no embedding yet (saved before semantic memory was on, or while Ollama was
        down), so semantic search sees every memory. Returns how many it added; stops at the first failure."""
        cfg = load_config()
        if not cfg.get("use_semantic_memory"):
            return 0
        model = cfg.get("embedding_model", "all-minilm")
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT m.id, m.fact FROM memories m
                LEFT JOIN memory_embeddings e ON e.memory_id = m.id
                WHERE e.memory_id IS NULL
                ORDER BY m.id LIMIT ?
                """,
                (limit,),
            ).fetchall()
        added = 0
        for r in rows:
            emb = get_embedding(r["fact"], model_name=model)        # one at a time, never inside a write
            if not emb:
                break
            with self._conn() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO memory_embeddings (memory_id, embedding) VALUES (?, ?)",
                    (r["id"], json.dumps(emb)),
                )
            added += 1
        return added

    def search_memories(self, query: str, limit: int = 6, use_semantic: Optional[bool] = None) -> List[str]:
        """
        Search memories. If semantic memory is opted in, uses vector embeddings (dog = puppy).
        If semantic search is skipped or unavailable, falls back to SQLite FTS5 keyword search.
        Either choice leaves the user with a fully working agent.
        """
        cfg = load_config()
        should_use_semantic = cfg.get("use_semantic_memory", False) if use_semantic is None else use_semantic

        if should_use_semantic:
            semantic_matches = self._search_memories_semantic(query, limit=limit, cfg=cfg)
            if semantic_matches:
                return semantic_matches

        # Fallback to FTS5 keyword search
        return self._search_memories_keyword(query, limit=limit)

    def _search_memories_semantic(self, query: str, limit: int, cfg: Dict[str, Any]) -> List[str]:
        """Search using local Ollama embedding cosine similarity."""
        model_name = cfg.get("embedding_model", "all-minilm")
        query_emb = get_embedding(query, model_name=model_name)
        if not query_emb:
            return []

        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT m.id, m.fact, e.embedding
                FROM memories m
                JOIN memory_embeddings e ON m.id = e.memory_id
                """
            ).fetchall()

            if not rows:
                return []

            scored: List[Tuple[float, str]] = []
            for r in rows:
                try:
                    fact_emb = json.loads(r["embedding"])
                    sim = cosine_similarity(query_emb, fact_emb)
                    # Filter out low-confidence matches (threshold 0.30)
                    if sim >= 0.30:
                        scored.append((sim, r["fact"]))
                except Exception:
                    continue

            scored.sort(key=lambda x: x[0], reverse=True)
            return [fact for _, fact in scored[:limit]]

    def _search_memories_keyword(self, query: str, limit: int = 6) -> List[str]:
        """Search memories using SQLite FTS5 keyword matching."""
        clean_q = "".join(c if c.isalnum() or c.isspace() else " " for c in query).strip()
        if not clean_q:
            return self.get_latest_memories(limit)

        terms = [f'"{w}"*' for w in clean_q.split() if len(w) > 1]
        if not terms:
            return self.get_latest_memories(limit)
        fts_query = " OR ".join(terms)

        with self._conn() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT m.fact FROM memories m
                    JOIN memories_fts f ON m.id = f.rowid
                    WHERE memories_fts MATCH ?
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (fts_query, limit),
                ).fetchall()
                return [r["fact"] for r in rows]
            except Exception:
                return []

    def get_latest_memories(self, limit: int = 10) -> List[str]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT fact FROM memories ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [r["fact"] for r in rows]

    def get_all_memories(self) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, created_at, category, fact FROM memories ORDER BY id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_memory(self, memory_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cur.rowcount > 0

    # ---------------- Notes ----------------
    def save_note(self, title: str, content: str) -> int:
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO notes (created_at, updated_at, title, content) VALUES (?, ?, ?, ?)",
                (now, now, title, content),
            )
            return cur.lastrowid or 0

    def list_notes(self) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, created_at, updated_at, title, content FROM notes ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_note(self, note_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            return cur.rowcount > 0

    # ---------------- Reminders ----------------
    def add_reminder(self, message: str, trigger_at: float) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO reminders (created_at, trigger_at, message, completed) VALUES (?, ?, ?, 0)",
                (time.time(), trigger_at, message),
            )
            return cur.lastrowid or 0

    def get_pending_reminders(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        """Reminders due by `now` (default: this moment) that haven't gone off yet, oldest first."""
        now = time.time() if now is None else now
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, trigger_at, message FROM reminders WHERE completed = 0 AND trigger_at <= ? ORDER BY trigger_at",
                (now,),
            ).fetchall()
            return [dict(r) for r in rows]

    def mark_reminder_done(self, reminder_id: int) -> None:
        with self._conn() as conn:
            conn.execute("UPDATE reminders SET completed = 1 WHERE id = ?", (reminder_id,))

    def list_reminders(self) -> List[Dict[str, Any]]:
        """The reminders that haven't gone off yet, the next one first."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, created_at, trigger_at, message FROM reminders WHERE completed = 0 ORDER BY trigger_at, id"
            ).fetchall()
            return [dict(r) for r in rows]

    def change_reminder(self, reminder_id: int, message: Optional[str] = None,
                        trigger_at: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """A new wording, a new time, or both. The reminder as it is now; None if it's gone or has gone off."""
        with self._conn() as conn:
            conn.execute(
                "UPDATE reminders SET message = COALESCE(?, message), trigger_at = COALESCE(?, trigger_at) "
                "WHERE id = ? AND completed = 0",
                ((message or "").strip() or None, trigger_at, reminder_id),
            )
            row = conn.execute(
                "SELECT id, created_at, trigger_at, message FROM reminders WHERE id = ? AND completed = 0", (reminder_id,)
            ).fetchone()
            return dict(row) if row else None

    def delete_reminder(self, reminder_id: int) -> bool:
        with self._conn() as conn:
            return conn.execute("DELETE FROM reminders WHERE id = ? AND completed = 0", (reminder_id,)).rowcount > 0

    # ---------------- Tasks (separate from notes) ----------------
    def add_task(
        self,
        title: str,
        description: str = "",
        priority: str = "medium",
        due_date: str = "",
    ) -> int:
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks (created_at, title, description, priority, due_date, status)
                VALUES (?, ?, ?, ?, ?, 'pending')
                """,
                (now, title.strip(), description.strip(), priority.lower(), due_date.strip()),
            )
            return cur.lastrowid or 0

    def list_tasks(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY id DESC", (status.lower(),)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    def complete_task(self, task_id: int) -> bool:
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE tasks SET status = 'completed', completed_at = ? WHERE id = ?",
                (now, task_id),
            )
            return cur.rowcount > 0

    def reopen_task(self, task_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE tasks SET status = 'pending', completed_at = NULL WHERE id = ?",
                (task_id,),
            )
            return cur.rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cur.rowcount > 0

    # ---------------- Open Loops ----------------
    def add_open_loop(
        self,
        subject: str,
        details: str = "",
        check_after_hours: float = 24.0,
    ) -> int:
        now = time.time()
        check_after = now + (check_after_hours * 3600.0)
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO open_loops (created_at, subject, details, status, check_after, last_checked)
                VALUES (?, ?, ?, 'open', ?, 0)
                """,
                (now, subject.strip(), details.strip(), check_after),
            )
            return cur.lastrowid or 0

    def list_open_loops(self, status: str = "open") -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM open_loops WHERE status = ? ORDER BY check_after ASC",
                (status,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_due_open_loops(self) -> List[Dict[str, Any]]:
        now = time.time()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM open_loops WHERE status = 'open' AND check_after <= ? ORDER BY check_after ASC",
                (now,),
            ).fetchall()
            return [dict(r) for r in rows]

    def resolve_open_loop(self, loop_id: int, evidence: str = "") -> bool:
        """The person says it's done. Any question still waiting about it goes too."""
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                """
                UPDATE open_loops
                SET status = 'resolved', evidence = CASE WHEN ? = '' THEN evidence ELSE ? END,
                    resolved_at = ?, last_checked = ?
                WHERE id = ? AND status = 'open'
                """,
                (evidence, evidence, now, now, loop_id),
            )
            _answered(conn, loop_id)
            return cur.rowcount > 0

    def delete_open_loop(self, loop_id: int) -> bool:
        with self._conn() as conn:
            _answered(conn, loop_id)
            return conn.execute("DELETE FROM open_loops WHERE id = ?", (loop_id,)).rowcount > 0

    def set_loop_evidence(self, loop_id: int, evidence: str) -> None:
        """What's been found and shown so far, so the same email isn't asked about twice."""
        with self._conn() as conn:
            conn.execute("UPDATE open_loops SET evidence = ? WHERE id = ?", (evidence, loop_id))

    def update_open_loop_check(self, loop_id: int, next_check_hours: float = 24.0, note: str = "") -> bool:
        now = time.time()
        next_check = now + (next_check_hours * 3600.0)
        with self._conn() as conn:
            cur = conn.execute(
                """
                UPDATE open_loops 
                SET check_after = ?, last_checked = ?,
                    details = CASE WHEN ? = '' THEN details ELSE details || ' ' || ? END
                WHERE id = ?
                """,
                (next_check, now, note, note, loop_id),
            )
            return cur.rowcount > 0

    # ---------------- Proactive Notices ----------------
    def add_proactive_notice(
        self,
        subject: str,
        content: str,
        kind: str = "notice",
        why: str = "",
        loop_id: Optional[int] = None,
    ) -> int:
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO proactive_notices (created_at, kind, subject, content, why, status, loop_id)
                VALUES (?, ?, ?, ?, ?, 'unread', ?)
                """,
                (now, kind, subject.strip(), content.strip(), why.strip(), loop_id),
            )
            return cur.lastrowid or 0

    def list_proactive_notices(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM proactive_notices ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def has_unread_notice(self, subject: str) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM proactive_notices WHERE subject = ? AND status = 'unread' LIMIT 1", (subject.strip(),)
            ).fetchone()
            return row is not None

    def mark_notice_read(self, notice_id: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE proactive_notices SET status = 'read' WHERE id = ?", (notice_id,)
            )
            return cur.rowcount > 0

