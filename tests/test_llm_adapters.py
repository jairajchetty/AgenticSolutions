"""Offline tests for the model adapters and refusal handling (no network)."""
import builtins

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool

from agentic_solutions.agents.chat_agent import graph as chat
from agentic_solutions.common import llm as llm_mod
from agentic_solutions.common.llm import check_provider_available, declined_or, make_model
from agentic_solutions.web.config import Settings
from agentic_solutions.web.models import ModelEntry

CLAUDE = ModelEntry("claude-haiku", "Claude Haiku 5.5", "anthropic", "claude-haiku-5-5")
ROUTER = ModelEntry("deepseek", "DeepSeek", "openrouter", "deepseek/deepseek-chat")


@tool
def ping() -> str:
    """Dummy tool."""
    return "pong"


class _Captured(Exception):
    pass


def streamed_payload(m):
    """The payload a streamed call would send: captured, then stopped before any request."""
    seen = {}
    build = type(m)._get_request_payload

    def capture(self, *a, **k):
        seen["payload"] = build(self, *a, **k)
        raise _Captured

    cls = type(m)
    cls._get_request_payload = capture
    try:
        with pytest.raises(_Captured):
            next(m._stream([HumanMessage("hi")]))
    finally:
        cls._get_request_payload = build
    return seen["payload"]


def test_anthropic_entry_builds_with_max_tokens_and_no_temperature(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-key")
    m = make_model(CLAUDE, Settings())
    assert m.model == "claude-haiku-5-5"
    assert m.max_tokens == 4096
    assert m.temperature is None


def test_openrouter_payload_has_base_url_routing_and_headers(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    s = Settings(openrouter_zdr=True, openrouter_site_url="https://example.org", openrouter_app_title="Studio")
    m = make_model(ROUTER, s)
    assert m.openai_api_base == "https://openrouter.ai/api/v1"
    assert m.default_headers == {"HTTP-Referer": "https://example.org", "X-Title": "Studio"}
    payload = m._get_request_payload([HumanMessage("hi")])
    assert payload["extra_body"]["provider"] == {
        "data_collection": "deny", "require_parameters": True, "zdr": True}
    assert payload["max_completion_tokens"] == 4096         # OpenRouter's current field
    assert "max_tokens" not in payload                      # deprecated there
    assert "temperature" not in payload
    assert streamed_payload(m)["stream_options"]["include_usage"] is True   # else runs report 0 tokens

    plain = make_model(ROUTER, Settings())
    assert plain._get_request_payload([HumanMessage("hi")])["extra_body"]["provider"] == {
        "data_collection": "deny", "require_parameters": True}
    assert not plain.default_headers or "X-Title" not in plain.default_headers


def test_openrouter_tool_choice_none_is_openai_form(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    m = make_model(ROUTER, Settings())
    for choice in ({"type": "none"}, "none"):
        bound = m.bind_tools([ping], tool_choice=choice)
        payload = m._get_request_payload([HumanMessage("hi")], **bound.kwargs)
        assert payload["tool_choice"] == "none"


def test_missing_provider_package_message(monkeypatch):
    monkeypatch.setattr(llm_mod, "_openrouter_cls", None)
    real = builtins.__import__

    def fake(name, *a, **k):
        if name.startswith("langchain_openai"):
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(RuntimeError, match=r"Install the providers extra: pip install -e '\.\[providers\]'"):
        check_provider_available(ROUTER)
    with pytest.raises(RuntimeError, match="providers extra"):
        make_model(ROUTER, Settings())
    check_provider_available(CLAUDE)  # anthropic needs no extra


def test_unknown_provider_raises():
    with pytest.raises(ValueError):
        make_model(ModelEntry("x", "X", "nope", "m"), Settings())  # type: ignore[arg-type]


def test_declined_or_maps_refusal_and_passes_others():
    usage = {"input_tokens": 3, "output_tokens": 0, "total_tokens": 3}
    for meta in ({"stop_reason": "refusal"}, {"finish_reason": "content_filter"}):
        out = declined_or(AIMessage("secret", response_metadata=meta, usage_metadata=usage))
        assert out.content == "The model declined this request."
        assert not out.tool_calls
        assert out.usage_metadata == usage
    ok = AIMessage("fine", response_metadata={"stop_reason": "end_turn"})
    assert declined_or(ok) is ok
    assert declined_or(AIMessage("plain")).content == "plain"


class RefusingModel(FakeListChatModel):
    def _generate(self, *a, **k):
        r = super()._generate(*a, **k)
        r.generations[0].message.response_metadata = {"stop_reason": "refusal"}
        return r


def test_live_graph_uses_declined_text(monkeypatch):
    inputs = iter(["hello", "stop"])
    monkeypatch.setattr("builtins.input", lambda _p="": next(inputs))
    fake = RefusingModel(responses=["I will not say"])
    out = chat.build_graph(llm_factory=lambda: fake).invoke({"messages": []}, {"recursion_limit": 25})
    assert [m.content for m in out["messages"] if m.type == "ai"] == ["The model declined this request."]


def test_openrouter_reasoning_effort_is_sent_only_when_set(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    low = ModelEntry("deepseek", "DeepSeek", "openrouter", "deepseek/deepseek-chat", reasoning_effort="low")
    body = make_model(low, Settings())._get_request_payload([HumanMessage("hi")])["extra_body"]
    assert body["reasoning"] == {"effort": "low"}
    assert body["provider"]["require_parameters"] is True
    plain = make_model(ROUTER, Settings())._get_request_payload([HumanMessage("hi")])["extra_body"]
    assert "reasoning" not in plain


DSML = ('<｜DSML｜ calls>\n<｜DSML｜ invoke name="query">\n<｜DSML｜ parameter name="sparql" string="true">'
        'SELECT ?s WHERE { ?s ?p ?o }</｜DSML｜ parameter>\n</｜DSML｜ invoke>\n</｜DSML｜ calls>')


GARBLED = "<｜DSML｜ calls>\n<｜DSML｜ invoke name=\"query\">"  # cut off: no readable call


def _queue_replies(monkeypatch, replies):
    """Answer ChatOpenAI calls from a queue, without the network; returns the call log."""
    from langchain_openai import ChatOpenAI
    calls = []

    async def fake_ainvoke(self, input, config=None, **kwargs):
        calls.append(kwargs)
        return replies.pop(0)

    def fake_invoke(self, input, config=None, **kwargs):
        calls.append(kwargs)
        return replies.pop(0)

    monkeypatch.setattr(ChatOpenAI, "ainvoke", fake_ainvoke)
    monkeypatch.setattr(ChatOpenAI, "invoke", fake_invoke)
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-key")
    return calls


def _usage(n):
    return {"input_tokens": n, "output_tokens": n, "total_tokens": 2 * n}


@pytest.mark.anyio
async def test_leaked_tool_markup_is_retried(monkeypatch):
    good = AIMessage("", tool_calls=[{"name": "ping", "args": {}, "id": "p1"}], usage_metadata=_usage(5))
    calls = _queue_replies(monkeypatch, [AIMessage(GARBLED, usage_metadata=_usage(10)), good])
    reply = await make_model(ROUTER, Settings()).bind_tools([ping]).ainvoke([HumanMessage("hi")])
    assert reply.tool_calls and reply.tool_calls[0]["name"] == "ping"
    assert len(calls) == 2 and "tools" in calls[1]          # the retry keeps the bound tools
    assert reply.usage_metadata["total_tokens"] == 30       # the failed attempt's tokens still count


@pytest.mark.anyio
async def test_markup_every_time_becomes_a_plain_message(monkeypatch):
    calls = _queue_replies(monkeypatch, [AIMessage(GARBLED, usage_metadata=_usage(1)) for _ in range(3)])
    reply = await make_model(ROUTER, Settings()).ainvoke([HumanMessage("hi")])
    assert len(calls) == 3
    assert reply.content == llm_mod.MALFORMED and "DSML" not in reply.content
    assert reply.usage_metadata["total_tokens"] == 6


@pytest.mark.anyio
async def test_normal_replies_pass_straight_through(monkeypatch):
    plain = AIMessage("Order to Cash.")
    calls = _queue_replies(monkeypatch, [plain])
    assert await make_model(ROUTER, Settings()).ainvoke([HumanMessage("hi")]) is plain
    assert len(calls) == 1


def test_sync_invoke_retries_too(monkeypatch):
    _queue_replies(monkeypatch, [AIMessage(GARBLED), AIMessage("Done.")])
    assert make_model(ROUTER, Settings()).invoke([HumanMessage("hi")]).content == "Done."


def test_markup_is_read_as_the_tool_calls_it_spells():
    two = ('Let me look.\n<｜DSML｜ calls>\n<｜DSML｜ invoke name="describe_entity">\n'
           '<｜DSML｜ parameter name="entity" string="true">ex:SalesBU</｜DSML｜ parameter>\n</｜DSML｜ invoke>\n'
           '<｜DSML｜ invoke name="find_entities">\n<｜DSML｜ parameter name="text" string="true">CRM</｜DSML｜ parameter>\n'
           '<｜DSML｜ parameter name="limit" string="false">5</｜DSML｜ parameter>\n</｜DSML｜ invoke>\n</｜DSML｜ calls>')
    msg = llm_mod.tool_calls_from_markup(AIMessage(two, usage_metadata=_usage(3)))
    assert [(c["name"], c["args"]) for c in msg.tool_calls] == [
        ("describe_entity", {"entity": "ex:SalesBU"}), ("find_entities", {"text": "CRM", "limit": 5})]
    assert all(c["id"] for c in msg.tool_calls) and len({c["id"] for c in msg.tool_calls}) == 2
    assert msg.content == "Let me look." and msg.usage_metadata["total_tokens"] == 6
    assert llm_mod.tool_calls_from_markup(AIMessage("<｜DSML｜ calls> garbled")) is None


@pytest.mark.anyio
async def test_readable_markup_needs_no_retry(monkeypatch):
    calls = _queue_replies(monkeypatch, [AIMessage(DSML)])
    reply = await make_model(ROUTER, Settings()).ainvoke([HumanMessage("hi")])
    assert len(calls) == 1
    assert reply.tool_calls[0]["name"] == "query" and reply.tool_calls[0]["args"] == {
        "sparql": "SELECT ?s WHERE { ?s ?p ?o }"}
