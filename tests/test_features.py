"""Unit tests for expanded capabilities: tasks, local files, google, and proactive engine."""
import os
import tempfile
from unittest.mock import patch
import pytest

from core.local_files import read_document_content
from core.memory import MemoryDB
from core.proactive import ProactiveEngine
from core.tools import AgentTools


@pytest.fixture
def temp_memory():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = MemoryDB(db_path=path)
    yield db
    del db
    if os.path.exists(path):
        try:
            os.remove(path)
        except Exception:
            pass


def test_tasks_crud_in_memory(temp_memory):
    tid = temp_memory.add_task(
        title="Deploy AlwaysOnAgent Lite v1",
        description="Verify public release readiness",
        priority="high",
        due_date="2026-10-15",
    )
    assert tid > 0

    pending = temp_memory.list_tasks(status="pending")
    assert len(pending) == 1
    assert pending[0]["title"] == "Deploy AlwaysOnAgent Lite v1"

    ok = temp_memory.complete_task(tid)
    assert ok is True

    completed = temp_memory.list_tasks(status="completed")
    assert len(completed) == 1


def test_open_loops_and_fresh_evidence(temp_memory):
    lid = temp_memory.add_open_loop(
        subject="Waiting on court ruling for IFP",
        details="Court motion for leave to proceed",
        check_after_hours=0.0,  # Due immediately
    )
    assert lid > 0

    due = temp_memory.get_due_open_loops()
    assert len(due) == 1
    assert due[0]["id"] == lid

    # Simulate proactive evaluation with mock evidence
    engine = ProactiveEngine(memory=temp_memory)
    with patch("core.proactive.documents_modified_since",
               return_value=[{"filename": "order_ifp.txt", "path": "/docs/order_ifp.txt"}]) as fresh:
        engine.evaluate_open_loops()
    # Only documents changed since the loop was opened count as evidence
    assert fresh.call_args.kwargs["since"] == pytest.approx(due[0]["created_at"])

    # What matched is shown and asked about; only the person closes it (a match used to close it by itself)
    still_open = temp_memory.list_open_loops(status="open")
    assert len(still_open) == 1
    assert "order_ifp.txt" in still_open[0]["evidence"]

    notices = temp_memory.list_proactive_notices()
    assert len(notices) >= 1
    assert notices[0]["subject"] == "About 'Waiting on court ruling for IFP'"
    assert notices[0]["loop_id"] == lid and "order_ifp.txt" in notices[0]["content"]


def test_local_files_reading(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    inside = docs / "summary.txt"
    inside.write_text("Important quarterly business summary.", encoding="utf-8")
    outside = tmp_path / "elsewhere.txt"
    outside.write_text("Not in a document folder.", encoding="utf-8")

    with patch("core.local_files.is_local_files_enabled", return_value=True), \
            patch("core.local_files.get_default_document_dirs", return_value=[docs]):
        assert "Important quarterly business summary." in read_document_content(str(inside))
        assert "outside the folders" in read_document_content(str(outside))


def test_agent_tools_with_tasks_and_loops(temp_memory):
    tools = AgentTools(memory=temp_memory)

    # 1. Add Task via tool
    res_add = tools.execute_tool("add_task", {"title": "File annual report", "priority": "high"})
    assert "Task #" in res_add

    # 2. List Tasks via tool
    res_list = tools.execute_tool("list_tasks", {"status": "pending"})
    assert "File annual report" in res_list

    # 3. Track Open Loop via tool
    res_loop = tools.execute_tool("track_open_loop", {"subject": "Waiting on package delivery", "check_after_hours": 12})
    assert "Tracking open loop #" in res_loop
