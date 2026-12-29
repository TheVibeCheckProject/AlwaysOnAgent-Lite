"""Google's new "AQ." keys (core/llm.py): they go to Google's own address, with the messages translated there and back.
Made-up keys; the network is faked."""
import io
import json
import threading
import time
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from core.llm import ROUTES, SKIP_SIGNATURE, LiteLLM, LLMUnavailable, from_native, native_key, to_native

AQ = "AQ.Ab8RN6" + "x7_Q-" * 9
AIZA = "AIza" + "B" * 35


def _resp(body):
    r = MagicMock()
    r.read.return_value = json.dumps(body).encode("utf-8")
    return r


def setup_function():
    ROUTES.reset()


def test_which_keys_go_native():
    assert native_key(AQ) and native_key(" " + AQ + "\n")
    assert not native_key(AIZA) and not native_key("") and not native_key("gsk_abc")


def test_messages_tools_and_pictures_translate():
    tools = [
        {"type": "function", "function": {"name": "search_web", "description": "Search",
                                          "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                                                         "required": ["query"]}}},
        {"type": "function", "function": {"name": "get_system_status", "description": "Status",
                                          "parameters": {"type": "object", "properties": {}}}},
    ]
    messages = [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Weather?"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "search_web", "arguments": "{\"query\": \"weather\"}"},
             "extra_content": {"google": {"thought_signature": "SIG"}}},
            {"id": "c2", "type": "function", "function": {"name": "get_system_status", "arguments": "{}"}},
        ]},
        {"role": "tool", "tool_call_id": "c1", "name": "search_web", "content": "Sunny"},
        {"role": "tool", "tool_call_id": "c2", "content": "CPU 5%"},
        {"role": "user", "content": [{"type": "text", "text": "And this?"},
                                     {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]},
    ]
    body = to_native(messages, tools, 100, 0.5)
    assert body["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert body["generationConfig"] == {"maxOutputTokens": 100, "temperature": 0.5}
    roles = [c["role"] for c in body["contents"]]
    assert roles == ["user", "model", "user"]                     # the two answers and the next question: one turn
    calls = body["contents"][1]["parts"]
    assert calls[0] == {"functionCall": {"name": "search_web", "args": {"query": "weather"}}, "thoughtSignature": "SIG"}
    assert calls[1]["thoughtSignature"] == SKIP_SIGNATURE
    answers = body["contents"][2]["parts"]
    assert answers[0] == {"functionResponse": {"name": "search_web", "response": {"result": "Sunny"}}}
    assert answers[1]["functionResponse"]["name"] == "get_system_status"      # found from the call's id
    assert answers[2] == {"text": "And this?"}
    assert answers[3] == {"inlineData": {"mimeType": "image/png", "data": "AAAA"}}
    decls = body["tools"][0]["functionDeclarations"]
    assert decls[0]["parameters"]["required"] == ["query"]
    assert "parameters" not in decls[1]                           # Google refuses an empty "properties"


def test_answers_translate_back():
    data = {"candidates": [{"content": {"role": "model", "parts": [
        {"text": "thinking…", "thought": True},
        {"text": "Let me look."},
        {"functionCall": {"name": "search_web", "args": {"query": "x"}}, "thoughtSignature": "S1"},
    ]}}]}
    msg = from_native(data)
    assert msg["content"] == "Let me look."
    tc = msg["tool_calls"][0]
    assert tc["function"] == {"name": "search_web", "arguments": json.dumps({"query": "x"})}
    assert tc["extra_content"] == {"google": {"thought_signature": "S1"}}
    assert from_native({"candidates": []}) == {"role": "assistant", "content": None}
    # and the signature goes back the next time
    again = to_native([{"role": "assistant", "content": None, "tool_calls": msg["tool_calls"]}], None, 10, 0)
    assert again["contents"][0]["parts"][0]["thoughtSignature"] == "S1"


@patch("urllib.request.urlopen")
def test_test_key_uses_google_s_own_address_for_aq_keys(mock_urlopen):
    mock_urlopen.return_value.__enter__.return_value = _resp(
        {"candidates": [{"content": {"parts": [{"text": "po"}]}, "finishReason": "MAX_TOKENS"}]})
    res = LiteLLM.test_key("gemini", AQ)
    assert res["valid"] is True
    req = mock_urlopen.call_args[0][0]
    assert req.full_url.endswith("/models/gemini-3.5-flash-lite:generateContent")
    assert req.get_header("X-goog-api-key") == AQ
    assert req.get_header("Authorization") is None


@patch("urllib.request.urlopen")
def test_old_keys_keep_the_openai_style_route(mock_urlopen):
    mock_urlopen.return_value.__enter__.return_value = _resp({"choices": [{"message": {"content": "pong"}}]})
    assert LiteLLM.test_key("gemini", AIZA)["valid"] is True
    req = mock_urlopen.call_args[0][0]
    assert "/openai/chat/completions" in req.full_url
    assert req.get_header("Authorization") == f"Bearer {AIZA}"


@patch("urllib.request.urlopen")
def test_chat_with_an_aq_key(mock_urlopen):
    mock_urlopen.return_value.__enter__.return_value = _resp(
        {"candidates": [{"content": {"parts": [{"text": "Hello!"}]}}]})
    msg, route = LiteLLM(gemini_key=AQ).complete([{"role": "user", "content": "Hi"}])
    assert msg["content"] == "Hello!" and route == "gemini:gemini-3.5-flash-lite"
    req = mock_urlopen.call_args[0][0]
    assert ":generateContent" in req.full_url and req.get_header("X-goog-api-key") == AQ


@patch("urllib.request.urlopen")
def test_model_list_for_an_aq_key(mock_urlopen):
    mock_urlopen.return_value.__enter__.return_value = _resp({"models": [
        {"name": "models/gemini-9-flash", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-embedding-001", "supportedGenerationMethods": ["embedContent"]},
        {"name": "models/gemini-9-flash-image", "supportedGenerationMethods": ["generateContent"]},
    ]})
    assert LiteLLM._list_models("gemini", AQ) == ["gemini-9-flash"]
    assert mock_urlopen.call_args[0][0].get_header("X-goog-api-key") == AQ

# ---------------------------------------------------------------- testing a key (setup, Settings)

GROQ = "gsk_" + "x" * 52


def _refusal(code, message, wrap=False):
    body = {"error": {"code": code, "message": message}}
    return urllib.error.HTTPError("u", code, "no", {}, io.BytesIO(json.dumps([body] if wrap else body).encode()))


@patch("urllib.request.urlopen")
def test_a_groq_key_is_tested_without_any_model(mock_urlopen):
    """2026-12-29: Groq had retired the one model this asked for, so every good key was called bad."""
    mock_urlopen.return_value.__enter__.return_value = _resp({"data": [{"id": "openai/gpt-oss-120b"}]})
    assert LiteLLM.test_key("groq", GROQ)["valid"] is True
    assert mock_urlopen.call_args[0][0].full_url.endswith("/v1/models")


@pytest.mark.parametrize("first", [_refusal(404, "model not found"), _refusal(503, "overloaded"), _refusal(429, "slow down")])
@patch("urllib.request.urlopen")
def test_a_model_that_can_t_answer_says_nothing_about_the_key(mock_urlopen, first):
    ok = MagicMock()
    ok.__enter__.return_value = _resp({"candidates": [{}], "usageMetadata": {"totalTokenCount": 1}})
    mock_urlopen.side_effect = [first, ok]
    assert LiteLLM.test_key("gemini", AQ)["valid"] is True


@patch("urllib.request.urlopen")
def test_a_key_over_its_limit_is_still_a_good_key(mock_urlopen):
    mock_urlopen.side_effect = lambda *a, **k: (_ for _ in ()).throw(_refusal(429, "Quota exceeded, limit: 20"))
    assert LiteLLM.test_key("gemini", AQ)["valid"] is True


@pytest.mark.parametrize("error,reason", [
    (lambda: _refusal(400, "API key not valid. Please pass a valid API key.", wrap=True), "key"),
    (lambda: _refusal(401, "Invalid API Key"), "key"),
    (lambda: _refusal(403, "The Gemini API free tier is not available for this project."), "account"),
    (lambda: _refusal(429, "Quota exceeded for metric: free_tier_requests, limit: 0"), "account"),
    (lambda: _refusal(500, "Internal error"), "other"),
    (lambda: urllib.error.URLError("getaddrinfo failed"), "offline"),
])
@patch("urllib.request.urlopen")
def test_why_a_key_didn_t_work(mock_urlopen, error, reason):
    mock_urlopen.side_effect = lambda *a, **k: (_ for _ in ()).throw(error())
    res = LiteLLM.test_key("gemini", AIZA)
    assert (res["valid"], res["reason"]) == (False, reason)


# ---------------------------------------------------------------- models that think before they answer

def _sent(mock_urlopen, k=0):
    return json.loads(mock_urlopen.call_args_list[k][0][0].data)


def _ok():
    ok = MagicMock()
    ok.__enter__.return_value = _resp({"candidates": [{"content": {"parts": [{"text": "Yes"}]}}],
                                       "choices": [{"message": {"content": "Yes"}}]})
    return ok


@patch("urllib.request.urlopen")
def test_a_short_ask_leaves_room_for_thinking(mock_urlopen):
    """2026-12-29, live: with a limit of 320 a backup model used it all up thinking, and the answer was cut off."""
    mock_urlopen.side_effect = lambda *a, **k: _ok()
    ask = [{"role": "user", "content": "Next step?"}]
    LiteLLM(AQ, "").complete(ask, max_tokens=320)
    sent = _sent(mock_urlopen)["generationConfig"]
    assert sent["maxOutputTokens"] >= 320 + 1000 and sent["thinkingConfig"] == {"thinkingLevel": "low"}
    LiteLLM("", GROQ).complete(ask, max_tokens=40)
    sent = _sent(mock_urlopen, 1)
    assert sent["max_tokens"] >= 1000 and sent["reasoning_effort"] == "low"


@patch("urllib.request.urlopen")
def test_a_chat_thinks_as_much_as_the_model_likes(mock_urlopen):
    mock_urlopen.side_effect = lambda *a, **k: _ok()
    ask = [{"role": "user", "content": "Plan my week"}]
    LiteLLM(AQ, "").complete(ask)
    assert "thinkingConfig" not in _sent(mock_urlopen)["generationConfig"]
    LiteLLM("", GROQ).complete(ask)
    sent = _sent(mock_urlopen, 1)
    assert "reasoning_effort" not in sent and sent["max_tokens"] == 2048      # Groq counts it against the free limit


@patch("urllib.request.urlopen")
def test_a_model_that_doesn_t_take_the_setting_is_asked_without_it(mock_urlopen):
    mock_urlopen.side_effect = [_refusal(400, "Thinking level is not supported for this model."), _ok()]
    msg, route = LiteLLM(AQ, "").complete([{"role": "user", "content": "Hi"}], max_tokens=40)
    assert msg["content"] == "Yes" and route == "gemini:gemini-3.5-flash-lite"
    assert "thinkingConfig" not in _sent(mock_urlopen, 1)["generationConfig"]


# ---------------------------------------------------------------- a slow model isn't waited for alone

def _models_that(monkeypatch, does):
    asked = []

    def fake(self, provider, model, key, messages, tools, max_tokens, temperature, timeout=30):
        asked.append(model)
        return does(len(asked), model)
    monkeypatch.setattr(LiteLLM, "_request_completion", fake)
    monkeypatch.setattr("core.llm.HURRY_S", 0.05)
    return asked


def test_when_a_model_is_slow_the_next_is_asked_too(monkeypatch):
    """2026-12-29, live: Google was busy, and a lesson waited for one model after another, up to a minute."""
    late = threading.Event()

    def does(k, model):
        if k == 1:
            late.wait(5)
        return {"content": f"answer {k}"}
    asked = _models_that(monkeypatch, does)
    msg, route = LiteLLM(AQ, "").complete([], max_tokens=320)
    late.set()
    assert msg["content"] == "answer 2" and len(asked) == 2 and route == f"gemini:{asked[1]}"


def test_a_quick_answer_costs_one_request(monkeypatch):
    asked = _models_that(monkeypatch, lambda k, model: {"content": "Yes"})
    LiteLLM(AQ, GROQ).complete([], max_tokens=320)
    assert len(asked) == 1


def test_a_slow_chat_answer_is_waited_for(monkeypatch):
    def does(k, model):
        time.sleep(0.2)
        return {"content": "A long plan"}
    asked = _models_that(monkeypatch, does)
    LiteLLM(AQ, "").complete([])
    assert len(asked) == 1


def test_never_more_than_a_few_at_once(monkeypatch):
    go, most, now, lock = threading.Event(), [0], [0], threading.Lock()

    def does(k, model):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        go.wait(0.6)
        with lock:
            now[0] -= 1
        raise TimeoutError("timed out")
    _models_that(monkeypatch, does)
    with pytest.raises(LLMUnavailable):
        LiteLLM(AQ, GROQ).complete([], max_tokens=320)
    assert most[0] == 3
