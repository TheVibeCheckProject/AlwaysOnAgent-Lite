"""Unit tests for LiteLLM failover and verification."""
import json
import urllib.request
from unittest.mock import MagicMock, patch
from core.llm import LiteLLM


def test_has_any_key():
    llm_empty = LiteLLM(gemini_key="", groq_key="")
    assert llm_empty.has_any_key() is False

    llm_gemini = LiteLLM(gemini_key="test_key", groq_key="")
    assert llm_gemini.has_any_key() is True


@patch("urllib.request.urlopen")
def test_test_key_success(mock_urlopen):
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({
        "choices": [{"message": {"role": "assistant", "content": "pong"}}]
    }).encode("utf-8")
    mock_urlopen.return_value.__enter__.return_value = mock_resp

    res = LiteLLM.test_key("gemini", "AIzaSyFakeKey123")
    assert res["valid"] is True
    assert "latency_ms" in res


@patch("urllib.request.urlopen")
def test_complete_model_failover(mock_urlopen):
    # First Gemini model fails, second Gemini model succeeds
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({
        "choices": [{"message": {"role": "assistant", "content": "Hello from 3.8 Flash"}}]
    }).encode("utf-8")

    side_effects = [
        urllib.error.HTTPError("http://example.com", 500, "Internal Server Error", {}, None),
        mock_resp,
    ]
    mock_urlopen.return_value.__enter__.side_effect = side_effects

    llm = LiteLLM(gemini_key="fake_gemini")
    msg, model = llm.complete(messages=[{"role": "user", "content": "Hi"}])
    assert msg["content"] == "Hello from 3.8 Flash"
    assert model == "gemini:gemini-3.8-flash"


@patch("urllib.request.urlopen")
def test_complete_provider_failover(mock_urlopen):
    # All 3 Gemini models fail, then Groq succeeds
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({
        "choices": [{"message": {"role": "assistant", "content": "Hello from Groq"}}]
    }).encode("utf-8")

    side_effects = [
        urllib.error.HTTPError("http://example.com", 500, "Gemini 3.5 Error", {}, None),
        urllib.error.HTTPError("http://example.com", 500, "Gemini 3.8 Error", {}, None),
        urllib.error.HTTPError("http://example.com", 500, "Gemini 3.6 Error", {}, None),
        mock_resp,
    ]
    mock_urlopen.return_value.__enter__.side_effect = side_effects

    llm = LiteLLM(gemini_key="fake_gemini", groq_key="fake_groq")
    msg, model = llm.complete(messages=[{"role": "user", "content": "Hi"}])
    assert msg["content"] == "Hello from Groq"
    assert "groq:" in model


@patch("core.llm.time.sleep")
@patch("urllib.request.urlopen")
def test_complete_retries_503_once(mock_urlopen, mock_sleep):
    # 3.5-flash-lite 503s once (overload), then answers on the retry: stay on the most-quota model.
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({
        "choices": [{"message": {"role": "assistant", "content": "Hello after retry"}}]
    }).encode("utf-8")
    side_effects = [
        urllib.error.HTTPError("http://example.com", 503, "Service Unavailable", {}, None),
        mock_resp,
    ]
    mock_urlopen.return_value.__enter__.side_effect = side_effects
    llm = LiteLLM(gemini_key="fake_gemini")
    msg, model = llm.complete(messages=[{"role": "user", "content": "Hi"}])
    assert msg["content"] == "Hello after retry"
    assert model == "gemini:gemini-3.5-flash-lite"
    mock_sleep.assert_called_once()
