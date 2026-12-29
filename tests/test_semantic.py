"""Semantic fallback: embeddings first, Gemini as backup. No network: the
embedding function and the LLM are both fakes with deterministic vectors."""
import pytest

from core import semantic


def _unit(kind):
    kinds = list(semantic.ALLOWLIST)
    return [1.0 if k == kind else 0.0 for k in kinds]


# Commands the fake embed maps that are not example phrases themselves.
_COMMAND_KIND = {
    "navigate to wikipedia": "goto",
    "select the settings icon": "click",
    "write sam into the first name box": "type_in",
    "enter my address": "type",
    "press the spacebar": "press",
}


class FakeEmbed:
    """Each example phrase's kind vector; anything else is noise (zeros)."""

    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []

    def __call__(self, texts, task_type="CLASSIFICATION", output_dimensionality=768):
        if self.fail:
            raise RuntimeError("no network")
        self.calls.append(list(texts))
        out = []
        for t in texts:
            kind = None
            for k, phrases in semantic.EXAMPLES.items():
                if t in phrases:
                    kind = k
                    break
            if kind is None:
                kind = _COMMAND_KIND.get(t.lower())
            out.append(_unit(kind) if kind else [0.0] * len(semantic.ALLOWLIST))
        return out


class FakeLLM:
    def __init__(self, reply=None, fail=False):
        self.reply, self.fail = reply, fail
        self.asked = []

    def complete(self, messages, max_tokens=0, temperature=0, **kw):
        self.asked.append(messages[-1]["content"])
        if self.fail:
            raise RuntimeError("no network")
        return {"content": self.reply}, "fake"


@pytest.fixture(autouse=True)
def _fresh_cache():
    semantic._reset_example_cache()
    yield
    semantic._reset_example_cache()


@pytest.mark.parametrize(
    "command, want",
    [
        ("take me to YouTube", {"kind": "goto", "target": "YouTube"}),
        ("navigate to Wikipedia", {"kind": "goto", "target": "Wikipedia"}),
        ("tap the print button", {"kind": "click", "what": "the print button"}),
        ("select the settings icon", {"kind": "click", "what": "the settings icon"}),
        ("put hello in the search box", {"kind": "type_in", "text": "hello", "field": "the search box"}),
        ("write Sam into the first name box", {"kind": "type_in", "text": "Sam", "field": "the first name box"}),
        ("enter my address", {"kind": "type", "text": "my address"}),
        ("complete the form", {"kind": "fill_form"}),
        ("review this form for mistakes", {"kind": "check_form"}),
        ("hit tab", {"kind": "press", "key": "tab"}),
        ("press the spacebar", {"kind": "press", "key": "spacebar"}),
    ],
)
def test_embedding_hit_maps_kind_and_args(command, want):
    llm = FakeLLM(reply='{"kind": "none"}')
    assert semantic.parse_action(command, llm, FakeEmbed()) == want
    assert llm.asked == []  # the embedding hit means the Gemini backup is never asked


def test_embedding_examples_are_embedded_once():
    embed = FakeEmbed()
    semantic.parse_action("take me to YouTube", None, embed)
    semantic.parse_action("complete the form", None, embed)
    wide = [c for c in embed.calls if len(c) > 1]
    assert len(wide) == 1 and len(wide[0]) == sum(len(v) for v in semantic.EXAMPLES.values())
    assert [len(c) for c in embed.calls] == [len(wide[0]), 1, 1]


def test_low_similarity_falls_through_to_gemini_backup():
    llm = FakeLLM(reply='{"kind": "goto", "target": "time.anddate.com"}')
    got = semantic.parse_action("what time is it in Paris", llm, FakeEmbed())
    assert got == {"kind": "goto", "target": "what time is it in Paris"}     # looked up: never an address the AI chose
    assert len(llm.asked) == 1


def test_embedding_failure_still_uses_backup():
    llm = FakeLLM(reply='{"kind": "fill_form"}')
    assert semantic.parse_action("complete the form", llm, FakeEmbed(fail=True)) == {"kind": "fill_form"}
    assert len(llm.asked) == 1


def test_both_fail_returns_none():
    assert semantic.parse_action("complete the form", FakeLLM(fail=True), FakeEmbed(fail=True)) is None


def test_gemini_disallowed_kind_returns_none():
    assert semantic.parse_action("delete everything", FakeLLM(reply='{"kind": "delete"}'), FakeEmbed()) is None


def test_gemini_empty_fields_returns_none():
    assert semantic.parse_action("click it", FakeLLM(reply='{"kind": "click", "what": ""}'), FakeEmbed()) is None


def test_gemini_fenced_reply_parses():
    got = semantic.parse_action("look it over", FakeLLM(reply='```json\n{"kind": "check_form"}\n```'), FakeEmbed())
    assert got == {"kind": "check_form"}


def test_password_and_submit_never_reach_the_llm():
    llm = FakeLLM(reply='{"kind": "fill_form"}')
    embed = FakeEmbed()
    assert semantic.parse_action("fill the form and submit it", llm, embed) is None
    assert semantic.parse_action("type my password in the password box", llm, embed) is None
    assert llm.asked == []
    assert embed.calls == []


def test_parse_action_never_raises():
    assert semantic.parse_action("", None) is None
    assert semantic.parse_action(None, None) is None
    assert semantic.parse_action("!!!", FakeLLM(fail=True), FakeEmbed(fail=True)) is None
    assert semantic.parse_action("take me to YouTube", None, lambda texts: "not a list") is None
