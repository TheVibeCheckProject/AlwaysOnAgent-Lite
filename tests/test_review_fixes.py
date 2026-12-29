"""Regression tests for the fixes from the 2026-11-16 code review: each test fails on the code before that fix."""
import inspect
import json
import threading
import zipfile
from unittest.mock import patch

import pytest
from clients import local_client, phone_client

from core import config, local_files
from core.config import editing_config, load_config


@pytest.fixture
def saved_config():
    """Puts config.json back the way it was after the test."""
    before = config.CONFIG_FILE.read_text(encoding="utf-8") if config.CONFIG_FILE.exists() else None
    yield
    if before is not None:
        config.CONFIG_FILE.write_text(before, encoding="utf-8")
    for leftover in config.CONFIG_DIR.glob("config.json.corrupt-*"):
        leftover.unlink()


# ---------------- config.json: reads racing saves ----------------

def test_a_read_during_a_save_never_wipes_the_settings(saved_config):
    """Before: a read that landed mid-write saw half a file, fell back to the defaults and saved them (94 of 200
    single saves lost the API key in the review's run)."""
    with editing_config() as cfg:
        cfg["gemini_api_key"] = "REAL-KEY"
        cfg["pad"] = "x" * 20000                              # a realistically sized file
    for _ in range(30):
        stop = threading.Event()
        seen = []

        def reader():
            while not stop.is_set():
                seen.append(load_config().get("gemini_api_key"))

        readers = [threading.Thread(target=reader) for _ in range(2)]
        for r in readers:
            r.start()
        with editing_config() as cfg:
            cfg["minimize_to_tray"] = not cfg.get("minimize_to_tray", True)
        stop.set()
        for r in readers:
            r.join()
        assert set(seen) <= {"REAL-KEY"}
        assert json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))["gemini_api_key"] == "REAL-KEY"
    with editing_config() as cfg:
        cfg.pop("pad", None)


def test_a_corrupt_config_is_kept_aside_not_overwritten(saved_config):
    config.CONFIG_FILE.write_text('{"gemini_api_key": "REAL-KEY", ', encoding="utf-8")      # cut off mid-write
    cfg = load_config()
    assert cfg["gemini_api_key"] == ""
    kept = list(config.CONFIG_DIR.glob("config.json.corrupt-*"))
    assert kept and "REAL-KEY" in kept[0].read_text(encoding="utf-8")


def test_changes_from_two_threads_both_land(saved_config):
    def set_flag(name):
        for _ in range(20):
            with editing_config() as cfg:
                cfg[name] = cfg.get(name, 0) + 1

    threads = [threading.Thread(target=set_flag, args=(n,)) for n in ("count_a", "count_b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    cfg = load_config()
    assert cfg["count_a"] == 20 and cfg["count_b"] == 20


def test_defaults_are_never_shared(saved_config):
    config.CONFIG_FILE.unlink()
    cfg = load_config()
    cfg["integrations"]["google"]["enabled"] = True
    assert config.DEFAULT_CONFIG["integrations"]["google"]["enabled"] is False


def test_environment_keys_are_not_written_to_disk(saved_config, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "FROM-ENV")
    assert load_config()["gemini_api_key"] == "FROM-ENV"
    with editing_config() as cfg:
        cfg["user_name"] = "Sam"
    assert json.loads(config.CONFIG_FILE.read_text(encoding="utf-8")).get("gemini_api_key") != "FROM-ENV"


# ---------------- local files: only the document folders ----------------

@pytest.fixture
def docs(tmp_path, monkeypatch):
    d = tmp_path / "Documents"
    d.mkdir()
    monkeypatch.setattr(local_files, "get_default_document_dirs", lambda: [d])
    monkeypatch.setattr(local_files, "is_local_files_enabled", lambda: True)
    return d


def test_the_agent_cannot_read_lites_settings(docs):
    """Before: read_local_document took any path, so a prompt in an email could read config.json (the API keys)."""
    assert "outside the folders" in local_files.read_document_content(str(config.CONFIG_FILE))
    assert "outside the folders" in local_files.read_document_content(str(docs / ".." / "elsewhere.txt")) or \
        "does not exist" in local_files.read_document_content(str(docs / ".." / "elsewhere.txt"))


def test_a_path_that_climbs_out_of_documents_is_refused(docs):
    secret = docs.parent / "secret.txt"
    secret.write_text("private", encoding="utf-8")
    assert "outside the folders" in local_files.read_document_content(str(docs / ".." / "secret.txt"))


def test_hidden_and_tool_folders_are_neither_read_nor_walked(docs):
    hidden = docs / ".ssh"
    hidden.mkdir()
    (hidden / "notes.txt").write_text("key material", encoding="utf-8")
    nm = docs / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "notes.txt").write_text("x", encoding="utf-8")
    (docs / "notes.txt").write_text("mine", encoding="utf-8")
    assert "outside the folders" in local_files.read_document_content(str(hidden / "notes.txt"))
    found = [r["path"] for r in local_files.search_documents("notes")]
    assert found == [str(docs / "notes.txt")]


def test_word_documents_are_read_as_text(docs):
    path = docs / "letter.docx"
    body = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            '<w:p><w:r><w:t>Dear Sam,</w:t></w:r></w:p><w:p><w:r><w:t>The invoice is attached.</w:t></w:r></w:p>'
            '</w:body></w:document>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", body)
    assert local_files.read_document_content(str(path)) == "Dear Sam,\nThe invoice is attached."


def test_documents_modified_since(docs):
    import os
    import time
    old = docs / "parcel_old.txt"
    old.write_text("x", encoding="utf-8")
    os.utime(old, (time.time() - 86400, time.time() - 86400))
    (docs / "parcel_new.txt").write_text("x", encoding="utf-8")
    found = local_files.documents_modified_since("parcel", since=time.time() - 3600)
    assert [d["filename"] for d in found] == ["parcel_new.txt"]


# ---------------- the server ----------------

def test_endpoints_run_off_the_event_loop():
    """Before: every endpoint was async def and blocked the loop (one chat froze all other requests)."""
    from server.app import app
    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        if getattr(route, "path", "").startswith("/api/"):
            assert not inspect.iscoroutinefunction(endpoint), route.path


def test_saving_settings_with_blank_keys_keeps_the_keys(saved_config, monkeypatch):
    """Before: the key boxes start empty (keys are never sent to the page), and saving wiped both keys."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)          # these would override what's saved
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with editing_config() as cfg:
        cfg["gemini_api_key"], cfg["groq_api_key"] = "G-KEY", "Q-KEY"
    r = local_client().post("/api/settings", json={"user_name": "Sam", "gemini_api_key": "", "groq_api_key": ""})
    assert r.status_code == 200
    cfg = load_config()
    assert (cfg["gemini_api_key"], cfg["groq_api_key"], cfg["user_name"]) == ("G-KEY", "Q-KEY", "Sam")
    local_client().post("/api/settings", json={"gemini_api_key": "NEW-KEY"})
    assert load_config()["gemini_api_key"] == "NEW-KEY"


def test_a_phone_cannot_change_the_api_keys(saved_config):
    token = load_config()["pair_token"]
    r = phone_client().post(f"/api/settings?token={token}", json={"gemini_api_key": "PHONE-KEY"})
    assert r.status_code == 403
    assert load_config()["gemini_api_key"] != "PHONE-KEY"
    assert phone_client().post(f"/api/settings?token={token}", json={"user_name": "Sam"}).status_code == 200


def test_integration_switch_cannot_change_other_settings(saved_config):
    """Before: a `config` dict was merged in, so the Google OAuth client (this computer only) could be swapped."""
    r = local_client().post("/api/integrations/google",
                            json={"enabled": True, "config": {"client_id": "attacker", "client_secret": "x"}})
    assert r.status_code == 200
    assert load_config()["integrations"]["google"].get("client_id", "") != "attacker"
    assert local_client().post("/api/integrations/made_up", json={"enabled": True}).status_code == 404


def test_google_sign_in_uses_pkce_and_one_time_states(saved_config):
    from urllib.parse import parse_qs, urlsplit

    from server import app as server_app
    with editing_config() as cfg:
        cfg.setdefault("integrations", {}).setdefault("google", {})["client_id"] = "test-client.apps.googleusercontent.com"
    with patch.dict("os.environ", {"GOOGLE_CLIENT_ID": "", "GOOGLE_BUILTIN_CLIENT_ID": ""}):
        url = local_client().get("/api/google/auth_url").json()["auth_url"]
    q = parse_qs(urlsplit(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["code_challenge"][0]
    state = q["state"][0]
    with patch.object(server_app, "exchange_code_for_token") as exchange:
        local_client().get("/api/google/callback", params={"code": "c", "state": state})
        assert exchange.call_args.kwargs["code_verifier"]
        second = local_client().get("/api/google/callback", params={"code": "c", "state": state})
    assert second.status_code == 400                         # a state works once


def test_status_counts_every_message():
    from server.app import memory
    with patch.object(memory, "count_messages", return_value=250):
        assert local_client().get("/api/status").json()["total_messages"] == 250


# ---------------- memory ----------------

def test_backfill_embeds_memories_saved_before_semantic_memory(tmp_path, saved_config):
    from core.memory import MemoryDB
    db = MemoryDB(db_path=str(tmp_path / "m.db"))
    db.add_memory("I have a puppy")                          # semantic memory off: no embedding
    with editing_config() as cfg:
        cfg["use_semantic_memory"] = True
    with patch("core.memory.get_embedding", return_value=[1.0, 0.0]):
        assert db.backfill_embeddings() == 1
        assert db.backfill_embeddings() == 0                 # nothing left to do
        assert db.search_memories("dog", use_semantic=True) == ["I have a puppy"]


# ---------------- typing on the screen ----------------

def test_typed_text_never_becomes_key_presses(monkeypatch):
    """Before: SendKeys read "{Win}r" as Win+R, and a lone "{" made it raise."""
    from core import doer
    sent = []
    monkeypatch.setattr(doer, "auto", type("A", (), {"SendKeys": staticmethod(lambda text, **kw: sent.append(text))}))
    doer._type_literally("a{Win}r } {")
    assert sent == ["a{{}Win{}}r {}} {{}"]


# ---------------- proactive engine ----------------

def test_open_loops_look_only_at_email_after_they_opened(tmp_path):
    from core.memory import MemoryDB
    from core.proactive import ProactiveEngine
    db = MemoryDB(db_path=str(tmp_path / "m.db"))
    db.add_open_loop("Parcel from Acme", check_after_hours=0)
    engine = ProactiveEngine(memory=db)
    with patch("core.proactive.is_google_connected", return_value=True), \
            patch.object(engine.google, "search_emails", return_value=[]) as search, \
            patch("core.proactive.documents_modified_since", return_value=[]):
        engine.evaluate_open_loops()
        assert " after:" in search.call_args.kwargs["query"]
        # Due again with nothing new: the unread question isn't asked a second time
        loop = db.list_open_loops()[0]
        with db._conn() as conn:
            conn.execute("UPDATE open_loops SET check_after = 0 WHERE id = ?", (loop["id"],))
        engine.evaluate_open_loops()
    questions = [n for n in db.list_proactive_notices() if n["subject"] == "Follow-up: Parcel from Acme"]
    assert len(questions) == 1
    assert "Checked:" not in db.list_open_loops()[0]["details"]


# ---------------- Ollama, Point Me, screen reading ----------------

@pytest.mark.parametrize("host, url", [
    ("", "http://127.0.0.1:11434"),
    ("0.0.0.0", "http://127.0.0.1:11434"),
    ("127.0.0.1:11434", "http://127.0.0.1:11434"),
    (":11500", "http://127.0.0.1:11500"),
    ("https://ollama.example.com", "https://ollama.example.com:443"),
    ("[::1]:11434", "http://[::1]:11434"),
])
def test_ollama_host_as_people_set_it(host, url):
    from core.ollama_installer import ollama_base_url
    assert ollama_base_url(host) == url


def test_ollama_isnt_installed_with_the_windows_installer_elsewhere(monkeypatch):
    from core import ollama_installer
    monkeypatch.setattr(ollama_installer.sys, "platform", "darwin")
    monkeypatch.setattr(ollama_installer, "find_ollama_executable", lambda: None)
    with patch.object(ollama_installer, "install_ollama_windows") as install:
        result = ollama_installer.setup_semantic_memory()
    assert not result["success"] and not install.called


def test_apostrophes_are_not_quotes():
    from core.point_me import extract_text_query
    assert extract_text_query("where's John's email") == "John's email"
    assert extract_text_query("find 'Save'") == "Save"


def test_shipping_address_box_is_not_a_pin():
    from core.screen_read import Item, _attach_values
    box = Item("Edit", "Shipping address", (0, 0, 300, 30))
    text = Item("Text", "12 Elm St", (10, 5, 100, 25), source="ocr")
    _attach_values([box, text])
    assert box.value == "12 Elm St"
    pin = Item("Edit", "Card PIN", (0, 40, 300, 70))
    _attach_values([pin, Item("Text", "1234", (10, 45, 60, 65), source="ocr")])
    assert pin.value == ""


# ---------------- the agent ----------------

def test_running_out_of_tool_turns_still_answers(tmp_path):
    from core.agent import Agent
    from core.memory import MemoryDB

    class ToolHappyLLM:
        gemini_key, groq_key = "k", ""

        def has_any_key(self):
            return True

        def complete(self, messages, tools=None, **kw):
            if tools:
                return {"tool_calls": [{"id": "1", "function": {"name": "list_notes", "arguments": "{}"}}]}, "m"
            return {"content": "You have no notes yet."}, "m"

    agent = Agent(memory=MemoryDB(db_path=str(tmp_path / "m.db")), llm=ToolHappyLLM(), config={})
    agent.reload_config = lambda: None
    with patch("core.agent.profile_questions.load", return_value=[]):
        assert agent.chat("what notes do I have?")["reply"] == "You have no notes yet."
