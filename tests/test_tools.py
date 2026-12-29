"""Tests for desktop agent tools."""
import os
import tempfile
import time
import pytest
from core.memory import MemoryDB
from core.tools import AgentTools


@pytest.fixture
def agent_tools():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = MemoryDB(db_path=path)
    tools = AgentTools(memory=db)
    yield tools
    del tools
    del db
    time.sleep(0.05)
    for _ in range(5):
        try:
            if os.path.exists(path):
                os.remove(path)
            break
        except PermissionError:
            time.sleep(0.05)


def test_tool_definitions(agent_tools):
    defs = agent_tools.get_tool_definitions()
    names = [d["function"]["name"] for d in defs]
    assert "search_web" in names
    assert "get_system_status" in names
    assert "save_note" in names
    assert "remember_fact" in names


def test_system_status(agent_tools):
    status = agent_tools.execute_tool("get_system_status", {})
    assert "CPU Usage:" in status
    assert "RAM Usage:" in status


def test_save_and_list_notes(agent_tools):
    res = agent_tools.execute_tool("save_note", {"title": "Todo", "content": "Finish lite release"})
    assert "Note saved" in res
    notes_str = agent_tools.execute_tool("list_notes", {})
    assert "Finish lite release" in notes_str


def test_remember_fact(agent_tools):
    res = agent_tools.execute_tool("remember_fact", {"fact": "User prefers dark mode", "category": "theme"})
    assert "Remembered in long-term memory" in res
