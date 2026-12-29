"""Language Model integration with multi-provider failover for AlwaysOnAgent Lite."""
from __future__ import annotations

import base64
import json
import logging
import queue
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("LiteLLM")

# Free tier models in preferred priority order.
# 3.5-flash-lite first: its free tier is 500 requests/day, 25x the 20/day on 3.8/3.6 Flash
# (AI Studio readings, Oct 2026). It 503s when overloaded; _request_completion retries a 503
# once before falling through, so a transient outage doesn't burn the small-quota models.
GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
]

# Groq's own list, 2026-12-29. The Llama and Qwen 2.5 models that used to be first here are gone (they answer 404)
GROQ_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
]

MODELS_URL = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/models",
    "groq": "https://api.groq.com/openai/v1/models",
}
# A provider's own list of models, for when the ones above are retired: only chat models (not speech, images,
# embeddings or safety filters)
NOT_CHAT = re.compile(r"image|tts|audio|live|embed|whisper|guard|playai|vision|transcribe|native|aqa", re.I)

# Google's own way in. AI Studio now gives out "AQ." keys, which Google's OpenAI-style address turns away (it wants the
# older "AIza" keys) but its own address takes with the x-goog-api-key header (Google's developer forum and developer
# write-ups, Nov 2026). So an "AQ." key
# talks to Google's own address, with the messages translated there and back; an "AIza" key keeps the OpenAI-style
# route it has always used.
NATIVE_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
NATIVE_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"
# Gemini 3 wants a tool call it made sent back with the signature it came with; this is Google's documented stand-in
# for a call that has none (one from an older reply, say)
SKIP_SIGNATURE = "skip_thought_signature_validator"


# Most models now think before they answer, and what they think counts towards max_tokens: with a limit of 320, the
# backup models used it all up and stopped in the middle of the answer (2026-12-29, live, while Google was busy: a
# lesson ended "stuck"). So a short ask asks for little thinking, which is quicker too, and gets room for it on top.
# "low" is the least that every model above takes ("minimal" is refused by gemini-3.8-flash)
SHORT_ASK = 400
THINKING_ROOM = 1024
# Someone waits for a short ask with their eyes on the screen (a lesson's next step). A model usually takes a second or
# two; when Google is busy, each took its whole time limit, one after the other, for up to a minute. So one that hasn't
# answered by now isn't waited for alone: the next is asked as well, and the first answer counts
HURRY_S = 3.0
AT_ONCE = 3


def native_key(key: str) -> bool:
    """An "AQ." key, which only Google's own address takes."""
    return (key or "").strip().startswith("AQ.")


def _native_schema(params: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A tool's parameters for Google's own address: the same JSON schema, minus an empty "properties" (which it
    refuses for a tool that takes nothing: then there are no parameters at all)."""
    if not isinstance(params, dict) or not params.get("properties"):
        return None
    return params


def to_native(messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]], max_tokens: int,
              temperature: float, think: str = "") -> Dict[str, Any]:
    """OpenAI-style messages and tools -> a generateContent request. think: how much thinking to ask for ("low"), or
    nothing for the model's own way."""
    system: List[str] = []
    contents: List[Dict[str, Any]] = []
    names: Dict[str, str] = {}                     # tool call id -> tool name, for the answers that follow

    def add(role: str, parts: List[Dict[str, Any]]) -> None:
        if not parts:
            return
        if contents and contents[-1]["role"] == role:          # one turn per speaker: Google wants them alternating
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": parts})

    for m in messages:
        role, content = m.get("role"), m.get("content")
        if role == "system":
            if content:
                system.append(content if isinstance(content, str) else json.dumps(content))
        elif role == "tool":
            name = m.get("name") or names.get(m.get("tool_call_id") or "", "tool")
            add("user", [{"functionResponse": {"name": name, "response": {"result": str(content or "")}}}])
        elif role == "assistant":
            parts: List[Dict[str, Any]] = []
            if content:
                parts.append({"text": content if isinstance(content, str) else json.dumps(content)})
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function") or {}
                args = fn.get("arguments") or "{}"
                try:
                    args = json.loads(args) if isinstance(args, str) else args
                except ValueError:
                    args = {}
                names[tc.get("id") or ""] = fn.get("name") or "tool"
                sig = ((tc.get("extra_content") or {}).get("google") or {}).get("thought_signature")
                parts.append({"functionCall": {"name": fn.get("name") or "tool",
                                               "args": args if isinstance(args, dict) else {}},
                              "thoughtSignature": sig or SKIP_SIGNATURE})
            add("model", parts)
        else:
            parts = []
            if isinstance(content, list):
                for p in content:
                    if p.get("type") == "text":
                        parts.append({"text": p.get("text") or ""})
                    elif p.get("type") == "image_url":
                        url = (p.get("image_url") or {}).get("url") or ""
                        m_ = re.match(r"data:([^;]+);base64,(.*)", url, re.S)
                        if m_:
                            parts.append({"inlineData": {"mimeType": m_.group(1), "data": m_.group(2)}})
            elif content:
                parts.append({"text": str(content)})
            add("user", parts)

    body: Dict[str, Any] = {
        "contents": contents,
        "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
    }
    if think:
        body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": think}
    if system:
        body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
    if tools:
        decls = []
        for t in tools:
            fn = t.get("function") or {}
            d: Dict[str, Any] = {"name": fn.get("name"), "description": fn.get("description") or ""}
            params = _native_schema(fn.get("parameters"))
            if params:
                d["parameters"] = params
            decls.append(d)
        body["tools"] = [{"functionDeclarations": decls}]
    return body


def from_native(data: Dict[str, Any]) -> Dict[str, Any]:
    """A generateContent answer -> an OpenAI-style assistant message (text and tool calls)."""
    cands = data.get("candidates") or []
    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
    text, calls = [], []
    for p in parts:
        if p.get("thought"):
            continue
        if "functionCall" in p:
            fc = p["functionCall"] or {}
            call: Dict[str, Any] = {
                "id": fc.get("id") or f"call_{len(calls)}_{fc.get('name', 'tool')}",
                "type": "function",
                "function": {"name": fc.get("name", ""), "arguments": json.dumps(fc.get("args") or {})},
            }
            if p.get("thoughtSignature"):
                call["extra_content"] = {"google": {"thought_signature": p["thoughtSignature"]}}
            calls.append(call)
        elif p.get("text"):
            text.append(p["text"])
    msg: Dict[str, Any] = {"role": "assistant", "content": "".join(text) or None}
    if calls:
        msg["tool_calls"] = calls
    return msg


def _native_request(model: str, key: str, body: Dict[str, Any]) -> urllib.request.Request:
    return urllib.request.Request(
        NATIVE_URL.format(model=model),
        data=json.dumps(body).encode("utf-8"),
        headers={"x-goog-api-key": key, "Content-Type": "application/json", "User-Agent": "AlwaysOnAgent-Lite/1.0"},
        method="POST",
    )


QUOTA_BENCH = 10 * 60          # a model that said "limit reached" goes last this long, unless it said how long
RETIRED_BENCH = 24 * 3600      # a model the provider says doesn't exist
SLOW_BENCH = 2 * 60            # a model that timed out goes last this long
DISCOVERY_EVERY = 24 * 3600


class LLMUnavailable(RuntimeError):
    """No model answered. `kind` is why: "quota" (free limits used up), "key" (a key was refused or missing),
    "offline" (no internet) or "other"; str(e) is what to tell the user."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def explain_failure(errors: List[Tuple[str, Exception]]) -> LLMUnavailable:
    """One plain message for why every route failed, from (provider, error) pairs."""
    names = {"gemini": "Gemini", "groq": "Groq"}
    codes = {(prov, e.code) for prov, e in errors if isinstance(e, urllib.error.HTTPError)}
    providers = {prov for prov, _ in errors}
    refused = {prov for prov, code in codes if code in (401, 403)}
    limited = {prov for prov, code in codes if code == 429} - refused
    if errors and all(isinstance(e, urllib.error.URLError) and not isinstance(e, urllib.error.HTTPError)
                      for _, e in errors):
        return LLMUnavailable("offline", "I can't reach the AI right now. Check your internet connection and try "
                                         "again.")
    if refused and refused == providers:
        which = " and ".join(names[p] for p in sorted(refused))
        return LLMUnavailable("key", f"The {which} key was refused. It may have been deleted or mistyped: paste it "
                                     "again in Settings, then press Test Key.")
    if limited and limited | refused == providers:
        parts = []
        if "gemini" in limited:
            parts.append("Gemini's daily free limit resets at midnight Pacific time")
        if "groq" in limited:
            parts.append("Groq's limits free up within minutes to a day")
        tip = "" if providers == set(names) else " Adding the other free key (Gemini or Groq) in Settings gives you a backup."
        return LLMUnavailable("quota", "I've used up the free AI limits for now. " + "; ".join(parts) + "." + tip)
    last = errors[-1][1] if errors else None
    if isinstance(getattr(last, "reason", None), socket.gaierror):       # the address couldn't even be looked up
        return LLMUnavailable("offline", "I can't reach the internet. Check your connection, then try again.")
    return LLMUnavailable("other", f"The AI didn't answer ({last}). Try again in a minute.")


# What Google says on an account it gives no free use to
_NO_FREE_USE = re.compile(r"(?i)free tier is not available")


def _said(e: urllib.error.HTTPError) -> str:
    """What a provider said went wrong, in its own words (Google sometimes wraps its answer in a list)."""
    try:
        data = json.loads(e.read().decode("utf-8"))
        data = data[0] if isinstance(data, list) else data
        return str(data["error"]["message"])
    except Exception:
        return str(e)


def _timed_out(e: Exception) -> bool:
    reason = getattr(e, "reason", e)
    return isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(e).lower()


def _retry_after(e: urllib.error.HTTPError, body: str) -> Optional[float]:
    """How long a 429 said to wait: the Retry-After header, or Gemini's "retryDelay": "37s"."""
    try:
        header = e.headers.get("Retry-After") if e.headers else None
        if header:
            return float(header)
    except (TypeError, ValueError):
        pass
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', body or "")
    return float(m.group(1)) if m else None


class _Routes:
    """Which models go last for now (limit reached, or retired), and each provider's own model list. Shared by every
    LiteLLM in the process, so the chat and "Where is…?" learn from each other."""

    def __init__(self):
        self.lock = threading.Lock()
        self.bench: Dict[Tuple[str, str], float] = {}
        self.found: Dict[str, Tuple[float, List[str]]] = {}

    def benched(self, provider: str, model: str) -> bool:
        with self.lock:
            return self.bench.get((provider, model), 0) > time.time()

    def sit_out(self, provider: str, model: str, seconds: float) -> None:
        with self.lock:
            self.bench[(provider, model)] = time.time() + seconds

    def reset(self) -> None:
        with self.lock:
            self.bench.clear()
            self.found.clear()


ROUTES = _Routes()


class LiteLLM:
    def __init__(self, gemini_key: str = "", groq_key: str = ""):
        self.gemini_key = (gemini_key or "").strip()
        self.groq_key = (groq_key or "").strip()

    def has_any_key(self) -> bool:
        return bool(self.gemini_key or self.groq_key)

    @staticmethod
    def test_key(provider: str, key: str) -> Dict[str, Any]:
        """Whether a key works, for setup and Settings: {"valid": True} or {"valid": False, "error", "reason"}.

        Only what the provider says about the KEY makes it bad. A model that's busy, over its limit or retired says
        nothing about the key, so the next one is tried (2026-12-29: Groq had retired the one model this asked, and
        every good Groq key was turned away). reason: "key" (refused), "account" (a good key, but Google gives this
        account no free use: school, work and some new accounts), "offline", or "other"."""
        key = key.strip()
        if not key:
            return {"valid": False, "error": "API key cannot be empty.", "reason": "key"}
        if provider not in MODELS_URL:
            return {"valid": False, "error": f"Unknown provider '{provider}'.", "reason": "other"}
        start = time.time()
        if provider == "groq":                                   # its list of models answers for the key itself
            tries = [urllib.request.Request(MODELS_URL["groq"], headers={
                "Authorization": f"Bearer {key}", "User-Agent": "AlwaysOnAgent-Lite/1.0"})]
        else:
            ping = [{"role": "user", "content": "ping"}]
            tries = [_native_request(m, key, to_native(ping, None, 5, 0.0)) if native_key(key) else
                     urllib.request.Request(
                         "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                         data=json.dumps({"model": m, "messages": ping, "max_tokens": 5}).encode("utf-8"),
                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                  "User-Agent": "AlwaysOnAgent-Lite/1.0"}, method="POST")
                     for m in GEMINI_MODELS]
        busy, none_free, last = False, False, {"valid": False, "error": "No answer.", "reason": "other"}
        for req in tries:
            try:
                with urllib.request.urlopen(req, timeout=12) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if any(data.get(k) for k in ("choices", "candidates", "usageMetadata", "data")):
                    return {"valid": True, "latency_ms": int((time.time() - start) * 1000)}
                last = {"valid": False, "error": "Invalid response format from provider.", "reason": "other"}
            except urllib.error.HTTPError as e:
                msg = _said(e)
                last = {"valid": False, "error": f"HTTP {e.code}: {msg}", "reason": "other"}
                if _NO_FREE_USE.search(msg):
                    return {**last, "reason": "account"}
                if e.code == 429 and re.search(r"(?i)\blimit: 0\b", msg):      # this model isn't free here: is any?
                    none_free = True
                    continue
                if e.code in (401, 403) or e.code == 400 and re.search(r"(?i)api[ _]key", msg):
                    return {**last, "reason": "key"}
                busy = busy or e.code == 429                     # it knew whose limit was reached: the key is good
            except Exception as e:
                return {"valid": False, "error": str(e), "reason": "offline"}
        if busy:
            return {"valid": True, "busy": True}
        return {**last, "reason": "account"} if none_free else last

    def complete(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        max_tokens: int = 2048,
        temperature: float = 0.5,
        timeout: int = 30,
    ) -> Tuple[Dict[str, Any], str]:
        """
        Complete with fallback across available free routes.
        Returns: (assistant_message_dict, model_route_name)
        """
        keys = {"gemini": self.gemini_key, "groq": self.groq_key}
        if not any(keys.values()):
            raise LLMUnavailable("key", "No API key is set up yet. Add a free Gemini or Groq key in Settings.")

        # Models that recently said "limit reached" or "no such model" go last rather than first, so a used-up model
        # doesn't cost a failed request on every message, but is still tried if nothing else answers
        ready, resting = [], []
        for provider, models in (("gemini", GEMINI_MODELS), ("groq", GROQ_MODELS)):
            if not keys[provider]:
                continue
            for model in self._models(provider, models, keys[provider]):
                (resting if ROUTES.benched(provider, model) else ready).append((provider, model))

        def ask(provider: str, model: str) -> Dict[str, Any]:
            try:
                return self._request_completion(
                    provider=provider,
                    model=model,
                    key=keys[provider],
                    messages=messages,
                    tools=tools,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=timeout,
                )
            except Exception as e:
                self._note_failure(provider, model, e)
                raise

        errors: List[Tuple[str, Exception]] = []
        refused = set()                                   # that key was refused: its other models would be too
        waiting = ready + resting
        answers: "queue.Queue[Tuple[str, str, Optional[Dict[str, Any]], Optional[Exception]]]" = queue.Queue()

        def work(provider: str, model: str) -> None:
            try:
                answers.put((provider, model, ask(provider, model), None))
            except Exception as e:
                answers.put((provider, model, None, e))

        hurry = max_tokens <= SHORT_ASK
        running = 0
        while True:
            waiting = [w for w in waiting if w[0] not in refused]
            if waiting and running < (AT_ONCE if hurry else 1):
                threading.Thread(target=work, args=waiting.pop(0), name="ask-ai", daemon=True).start()
                running += 1
            if not running:
                break
            try:
                more = hurry and waiting and running < AT_ONCE
                provider, model, msg, error = answers.get(timeout=HURRY_S if more else None)
            except queue.Empty:                           # slow: ask the next one too
                continue
            running -= 1
            if error is None:
                return msg, f"{provider}:{model}"
            if isinstance(error, urllib.error.HTTPError) and error.code in (401, 403):
                refused.add(provider)
            errors.append((provider, error))

        raise explain_failure(errors)

    @staticmethod
    def _note_failure(provider: str, model: str, e: Exception) -> None:
        """Logs it, and has a model that can't answer for now go last for a while."""
        if isinstance(e, urllib.error.HTTPError):
            body = getattr(e, "body_text", "")
            logger.warning("Route %s:%s failed: HTTP %s %s", provider, model, e.code, body[:200])
            if e.code == 429:
                ROUTES.sit_out(provider, model, _retry_after(e, body) or QUOTA_BENCH)
            elif e.code == 404:
                ROUTES.sit_out(provider, model, RETIRED_BENCH)
            return
        logger.warning("Route %s:%s failed: %s. Trying next...", provider, model, e)
        if _timed_out(e):
            # A model that's this slow now is likely slow for the next ask too: others first for a bit
            ROUTES.sit_out(provider, model, SLOW_BENCH)

    def _models(self, provider: str, preferred: List[str], key: str) -> List[str]:
        """The preferred models, then, once every one of them has been retired, the provider's own current chat
        models (asked for at most once a day), so a retired model name doesn't break the app until an update."""
        if not all(ROUTES.benched(provider, m) for m in preferred):
            return list(preferred)
        with ROUTES.lock:
            at, found = ROUTES.found.get(provider, (0.0, []))
        if time.time() - at > DISCOVERY_EVERY:
            found = self._list_models(provider, key)
            with ROUTES.lock:
                ROUTES.found[provider] = (time.time(), found)
        return list(preferred) + [m for m in found if m not in preferred]

    @staticmethod
    def _list_models(provider: str, key: str) -> List[str]:
        native = provider == "gemini" and native_key(key)
        try:
            if native:
                req = urllib.request.Request(NATIVE_MODELS_URL, headers={
                    "x-goog-api-key": key, "User-Agent": "AlwaysOnAgent-Lite/1.0"})
            else:
                req = urllib.request.Request(MODELS_URL[provider], headers={
                    "Authorization": f"Bearer {key}", "User-Agent": "AlwaysOnAgent-Lite/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            logger.warning("Couldn't list %s models: %s", provider, e)
            return []
        if native:
            ids = [str(m.get("name", "")).removeprefix("models/") for m in data.get("models", [])
                   if isinstance(m, dict) and "generateContent" in (m.get("supportedGenerationMethods") or [])]
        else:
            ids = [str(m.get("id", "")).removeprefix("models/") for m in data.get("data", []) if isinstance(m, dict)]
        if provider == "gemini":
            ids = [i for i in ids if i.startswith("gemini-") and "flash" in i]
        return [i for i in ids if i and not NOT_CHAT.search(i)]

    def embed(
        self,
        texts: List[str],
        task_type: str = "CLASSIFICATION",
        output_dimensionality: int = 768,
    ) -> List[List[float]]:
        """Embeddings via the native Gemini endpoint (not the OpenAI-compatible
        chat route, which does not do embeddings). One embedContent call per
        text; raises when there is no Gemini key or a request fails."""
        if not self.gemini_key:
            raise RuntimeError("Embeddings need the Google (Gemini) key.")
        return [
            self._request_embedding(t, task_type, output_dimensionality) for t in texts
        ]

    def embed_batch(
        self,
        texts: List[str],
        task_type: str = "CLASSIFICATION",
        output_dimensionality: int = 768,
    ) -> List[List[float]]:
        """All texts in one batchEmbedContents call. Raises on failure."""
        if not self.gemini_key:
            raise RuntimeError("Embeddings need the Google (Gemini) key.")
        url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:batchEmbedContents"
        payload = {
            "requests": [
                {
                    "model": "models/gemini-embedding-001",
                    "content": {"parts": [{"text": t}]},
                    "taskType": task_type,
                    "outputDimensionality": output_dimensionality,
                }
                for t in texts
            ]
        }
        data = self._post_embedding(url, payload)
        embs = data.get("embeddings") or []
        if len(embs) != len(texts):
            raise RuntimeError("Batch embedding returned the wrong number of vectors.")
        return [e["values"] for e in embs]

    def _request_embedding(
        self, text: str, task_type: str, output_dimensionality: int
    ) -> List[float]:
        url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:embedContent"
        payload = {
            "model": "models/gemini-embedding-001",
            "content": {"parts": [{"text": text}]},
            "taskType": task_type,
            "outputDimensionality": output_dimensionality,
        }
        data = self._post_embedding(url, payload)
        return data["embedding"]["values"]

    def _post_embedding(
        self, url: str, payload: Dict[str, Any], timeout: int = 10
    ) -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "x-goog-api-key": self.gemini_key,
                "Content-Type": "application/json",
                "User-Agent": "AlwaysOnAgent-Lite/1.0",
            },
            method="POST",
        )
        for attempt in range(2):  # one retry on 503, mirroring _request_completion
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 503 and attempt == 0:
                    logger.warning("Embedding route 503 (overload), retrying once...")
                    time.sleep(1.0)
                    continue
                raise

    def look(self, image_png: bytes, prompt: str, models: Optional[List[str]] = None, timeout: int = 60) -> str:
        """Asks Gemini about a picture (Groq's free models don't take images). Returns the reply's text; tries each
        model in turn. Used by "Where is…?" (core/point_me.py) when the list of names doesn't have the answer."""
        if not self.gemini_key:
            raise RuntimeError("Looking at pictures needs the Google (Gemini) key.")
        data_url = "data:image/png;base64," + base64.b64encode(image_png).decode("ascii")
        messages = [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]}]
        last_err: Optional[Exception] = None
        for model in models or GEMINI_MODELS:
            try:
                msg = self._request_completion("gemini", model, self.gemini_key, messages, None, 300, 0.0,
                                               timeout=timeout)
                return msg.get("content") or ""
            except Exception as e:
                logger.warning("Picture route gemini:%s failed: %s", model, e)
                last_err = e
        raise RuntimeError(f"No model could look at the picture. Last error: {last_err}")

    def _request_completion(
        self,
        provider: str,
        model: str,
        key: str,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]],
        max_tokens: int,
        temperature: float,
        timeout: int = 30,
    ) -> Dict[str, Any]:
        native = provider == "gemini" and native_key(key)
        if native:
            url = NATIVE_URL.format(model=model)
        elif provider == "gemini":
            url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
        elif provider == "groq":
            url = "https://api.groq.com/openai/v1/chat/completions"
        else:
            raise ValueError(f"Unsupported provider: {provider}")

        # Groq counts the limit asked for against its free limit per minute, so a long ask there stays as it is
        short = max_tokens <= SHORT_ASK
        limit = max_tokens + (THINKING_ROOM if short or provider == "gemini" else 0)

        def request(think: str) -> urllib.request.Request:
            if native:
                return _native_request(model, key, to_native(messages, tools, limit, temperature, think))
            return self._compat_request(url, key, model, messages, tools, limit, temperature, think)

        think = "low" if short else ""
        retried = False
        while True:
            try:
                with urllib.request.urlopen(request(think), timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    return from_native(data) if native else data["choices"][0]["message"]
            except urllib.error.HTTPError as e:
                # One retry on 503: it's usually overload, so a brief pause often gets an answer on the same
                # (most-quota) model instead of falling to a small-quota one
                if e.code == 503 and not retried:
                    logger.warning("Route %s:%s 503 (overload), retrying once...", provider, model)
                    retried = True
                    time.sleep(1.0)
                    continue
                try:                                              # kept for the log and for retryDelay
                    e.body_text = e.read().decode("utf-8", "replace")
                except Exception:
                    e.body_text = ""
                if e.code == 400 and think and re.search(r"(?i)think|reasoning", e.body_text):
                    think = ""                                    # a model that doesn't take the setting
                    continue
                raise

    @staticmethod
    def _compat_request(url: str, key: str, model: str, messages: List[Dict[str, Any]],
                        tools: Optional[List[Dict[str, Any]]], max_tokens: int,
                        temperature: float, think: str = "") -> urllib.request.Request:
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if think:
            payload["reasoning_effort"] = think
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        return urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "User-Agent": "AlwaysOnAgent-Lite/1.0",
            },
            method="POST",
        )
