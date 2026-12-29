"""Unit tests for Ollama installer and cosine similarity."""
from core.ollama_installer import cosine_similarity, DEFAULT_EMBED_MODEL


def test_cosine_similarity():
    v1 = [1.0, 0.0, 0.0]
    v2 = [1.0, 0.0, 0.0]
    assert abs(cosine_similarity(v1, v2) - 1.0) < 1e-5

    v3 = [0.0, 1.0, 0.0]
    assert abs(cosine_similarity(v1, v3) - 0.0) < 1e-5

    # Near vectors
    v4 = [0.8, 0.6]
    v5 = [0.79, 0.61]
    sim = cosine_similarity(v4, v5)
    assert sim > 0.99


def test_default_embed_model():
    assert DEFAULT_EMBED_MODEL == "all-minilm"
