"""Integration tests for FastAPI server endpoints."""
from clients import local_client

client = local_client()


def test_api_status():
    resp = client.get("/api/status")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "online"
    assert "user_name" in data
    assert "assistant_name" in data
    assert "total_tasks" in data


def test_api_pair():
    client.post("/api/phone_access", json={"enabled": True})
    resp = client.get("/api/pair")
    assert resp.status_code == 200
    data = resp.json()
    assert "url" in data
    assert "qr_image" in data
    assert data["qr_image"].startswith("data:image/png;base64,")


def test_api_memories_crud():
    post_resp = client.post("/api/memories", json={"fact": "Test fact about music", "category": "music"})
    assert post_resp.status_code == 200
    mid = post_resp.json()["id"]

    get_resp = client.get("/api/memories")
    assert get_resp.status_code == 200
    memories = get_resp.json()["memories"]
    assert any(m["id"] == mid for m in memories)

    del_resp = client.delete(f"/api/memories/{mid}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True


def test_api_notes_crud():
    post_resp = client.post("/api/notes", json={"title": "Test Title", "content": "Test Body"})
    assert post_resp.status_code == 200
    nid = post_resp.json()["id"]

    get_resp = client.get("/api/notes")
    assert get_resp.status_code == 200
    notes = get_resp.json()["notes"]
    assert any(n["id"] == nid for n in notes)

    del_resp = client.delete(f"/api/notes/{nid}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True


def test_tasks_crud():
    # 1. Add Task
    add_resp = client.post(
        "/api/tasks",
        json={"title": "Review financial statements", "priority": "high", "due_date": "2026-10-20"},
    )
    assert add_resp.status_code == 200
    tid = add_resp.json()["id"]

    # 2. List Tasks
    list_resp = client.get("/api/tasks?status=pending")
    assert list_resp.status_code == 200
    tasks = list_resp.json()["tasks"]
    assert any(t["id"] == tid for t in tasks)

    # 3. Complete Task
    comp_resp = client.post(f"/api/tasks/{tid}/complete")
    assert comp_resp.status_code == 200
    assert comp_resp.json()["completed"] is True

    # 4. Reopen Task
    reopen_resp = client.post(f"/api/tasks/{tid}/reopen")
    assert reopen_resp.status_code == 200
    assert reopen_resp.json()["reopened"] is True

    # 5. Delete Task
    del_resp = client.delete(f"/api/tasks/{tid}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True


def test_integrations_hub():
    get_resp = client.get("/api/integrations")
    assert get_resp.status_code == 200
    intgs = get_resp.json()["integrations"]
    ids = [i["id"] for i in intgs]
    assert "semantic_memory" in ids
    assert "google" in ids
    assert "local_files" in ids
    assert "proactive" in ids

    # Toggle an integration
    toggle_resp = client.post("/api/integrations/local_files", json={"enabled": True})
    assert toggle_resp.status_code == 200
    assert toggle_resp.json()["enabled"] is True


def test_open_loops_and_notices():
    # Create loop
    loop_resp = client.post(
        "/api/loops",
        json={"subject": "Waiting on permit approval", "details": "City building department", "check_after_hours": 12},
    )
    assert loop_resp.status_code == 200
    lid = loop_resp.json()["id"]

    # List loops
    list_resp = client.get("/api/loops")
    assert list_resp.status_code == 200
    loops = list_resp.json()["loops"]
    assert any(l["id"] == lid for l in loops)

    # List notices
    notices_resp = client.get("/api/proactive/notices")
    assert notices_resp.status_code == 200
    assert "notices" in notices_resp.json()


def test_root_index_html():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "AlwaysOnAgent Lite" in resp.text


def test_api_ollama_status():
    resp = client.get("/api/ollama/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "running" in data
    assert "model" in data


def test_api_onboarding_save_with_semantic():
    payload = {
        "user_name": "Alex",
        "assistant_name": "Nova",
        "gemini_api_key": "fake_gemini_key",
        "groq_api_key": "",
        "use_semantic_memory": True,
    }
    resp = client.post("/api/onboarding/save", json=payload)
    assert resp.status_code == 200
    assert resp.json()["onboarded"] is True
    assert resp.json()["semantic_memory"] is True


def test_kept_lessons_are_listed_and_can_be_removed():
    from core.config import CONFIG_DIR
    from core.my_lessons import Lessons

    kept = Lessons(CONFIG_DIR / "lessons")
    kept.went_well("print this", [{"do": "press", "say": "Hold Ctrl and press P"}])
    client = local_client()
    mine = [f for f in client.get("/api/lessons").json()["lessons"] if f["goal"] == "print this"]
    assert mine[0]["steps"] == 1
    assert client.delete(f"/api/lessons/{mine[0]['id']}").status_code == 200
    assert client.delete(f"/api/lessons/{mine[0]['id']}").status_code == 404 and kept.find("print this") is None
