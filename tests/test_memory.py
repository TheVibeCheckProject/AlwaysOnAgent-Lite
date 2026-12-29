"""Tests for MemoryDB with both Keyword and Semantic Search."""
from unittest.mock import patch
import os
import tempfile
import time
import pytest
from core.memory import MemoryDB


@pytest.fixture
def temp_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = MemoryDB(db_path=path)
    yield db
    del db
    time.sleep(0.05)
    for _ in range(5):
        try:
            if os.path.exists(path):
                os.remove(path)
            break
        except PermissionError:
            time.sleep(0.05)


def test_messages(temp_db):
    temp_db.add_message(role="user", content="Hello test")
    temp_db.add_message(role="assistant", content="Hi there!")
    msgs = temp_db.get_recent_messages(limit=10)
    assert len(msgs) == 2
    assert msgs[0]["content"] == "Hello test"
    assert msgs[1]["content"] == "Hi there!"

    temp_db.clear_messages()
    assert len(temp_db.get_recent_messages()) == 0


def test_long_term_memories_and_fts(temp_db):
    temp_db.add_memory("User loves Python and building AI desktop apps.", category="preferences")
    temp_db.add_memory("User has a pet dog named Buster.", category="personal")

    # Search with keyword
    results = temp_db.search_memories("Python", use_semantic=False)
    assert len(results) >= 1
    assert "Python" in results[0]

    dog_results = temp_db.search_memories("Buster", use_semantic=False)
    assert len(dog_results) >= 1
    assert "Buster" in dog_results[0]


def test_puppy_and_dog_semantic_recall(temp_db):
    """
    Demonstrates:
    Without semantic search (keyword only): puppy != dog.
    With semantic search (Ollama): dog = puppy.
    """
    # Vector simulation: puppy and dog have close embeddings, car has orthogonal embedding
    def mock_embed(text, model_name=None):
        t = text.lower()
        if "puppy" in t:
            return [0.85, 0.52, 0.05]
        if "dog" in t:
            return [0.84, 0.54, 0.04]
        if "car" in t:
            return [0.01, 0.02, 0.99]
        return [0.1, 0.1, 0.1]

    with patch("core.memory.load_config", return_value={"use_semantic_memory": True, "embedding_model": "all-minilm"}), \
         patch("core.memory.get_embedding", side_effect=mock_embed):

        # Add memory mentioning puppy
        temp_db.add_memory("I have a golden puppy named Charlie", category="pets")
        temp_db.add_memory("I drive an electric car", category="vehicles")

        # 1. Keyword search alone for 'dog' does NOT match 'puppy'
        kw_matches = temp_db.search_memories("dog", use_semantic=False)
        assert not any("puppy" in m for m in kw_matches)

        # 2. Semantic search for 'dog' DOES match 'puppy'! (dog = puppy)
        sem_matches = temp_db.search_memories("dog", use_semantic=True)
        assert len(sem_matches) >= 1
        assert "puppy" in sem_matches[0]


def test_notes(temp_db):
    nid = temp_db.save_note(title="Meeting Notes", content="Discuss release plan")
    assert nid > 0
    notes = temp_db.list_notes()
    assert len(notes) == 1
    assert notes[0]["title"] == "Meeting Notes"

    deleted = temp_db.delete_note(nid)
    assert deleted is True
    assert len(temp_db.list_notes()) == 0
