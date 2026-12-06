"""Shared LLM factory so every agent uses the same Claude configuration."""
import json
import logging
import os
import re
from uuid import uuid4
from collections.abc import Callable

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.messages.ai import add_usage

load_dotenv()

DEFAULT_MODEL = "claude-sonnet-5-5"

# A zero-argument callable that returns a chat model. Graphs accept one so a
# caller (e.g. a web layer or a test) can inject its own model.
LLMFactory = Callable[[], BaseChatModel]


def make_chat_model(model: str, **kwargs) -> BaseChatModel:
    """Build any provider's chat model from a "provider:model" string.

    A thin wrapper over LangChain's `init_chat_model`, e.g.
    `make_chat_model("anthropic:claude-haiku-5-5")`.
    """
    return init_chat_model(model, **kwargs)


def get_llm(model: str | None = None, **kwargs) -> ChatAnthropic:
    """Build the Claude client.

    No temperature is set by default: newer Claude models reject non-default
    values. Pass `temperature=...` explicitly only for models that allow it.
    """
    return ChatAnthropic(
        model=model or os.getenv("CLAUDE_MODEL", DEFAULT_MODEL),
        **kwargs,
    )


# ---- Model menu adapters (Task 2) -----------------------------------------

OPENROUTER_URL = "https://openrouter.ai/api/v1"
MAX_TOKENS = 4096
DECLINED = "The model declined this request."
PROVIDERS_HINT = "Install the providers extra: pip install -e '.[providers]'"
MALFORMED = "The model returned a malformed reply. Please ask again."
# DeepSeek's own tool-call syntax (<｜DSML｜ ...>, or the older <｜tool▁calls▁begin｜>). OpenRouter
# normally turns it into tool calls, but now and then passes it through as the reply's text.
_LEAKED_TOOL_MARKUP = re.compile(r"<｜(?:DSML｜|tool▁)")
MARKUP_RETRIES = 2

log = logging.getLogger(__name__)


def leaked_tool_markup(msg) -> bool:
    """True for a reply whose tool call came back as raw markup text instead of a tool call."""
    return (isinstance(msg, AIMessage) and not msg.tool_calls
            and bool(_LEAKED_TOOL_MARKUP.search(msg.text or "")))


_INVOKE = re.compile(r'<｜DSML｜\s*invoke\s+name="([^"]+)"\s*>(.*?)</｜DSML｜\s*invoke\s*>', re.S)
_PARAMETER = re.compile(r'<｜DSML｜\s*parameter\s+name="([^"]+)"(?:\s+string="(true|false)")?\s*>(.*?)'
                        r'</｜DSML｜\s*parameter\s*>', re.S)


def tool_calls_from_markup(msg: AIMessage) -> AIMessage | None:
    """Read DSML tool-call markup as the tool calls it spells, or None when it cannot be read.

    A parameter marked string="true" is taken as written; any other is parsed as JSON when it can be.
    """
    text = msg.text or ""
    calls = []
    for name, body in _INVOKE.findall(text):
        args = {}
        for key, is_string, raw in _PARAMETER.findall(body):
            if is_string == "true":
                args[key] = raw
            else:
                try:
                    args[key] = json.loads(raw)
                except ValueError:
                    args[key] = raw
        calls.append({"name": name, "args": args, "id": f"markup-{uuid4().hex[:12]}", "type": "tool_call"})
    if not calls:
        return None
    before = text.split("<｜", 1)[0].strip()
    return AIMessage(before, tool_calls=calls, usage_metadata=msg.usage_metadata,
                     response_metadata=msg.response_metadata)


def _recover(replies: list) -> bool:
    """Turn the last reply's markup into tool calls if it can be read. True when nothing more is needed."""
    if not leaked_tool_markup(replies[-1]):
        return True
    read = tool_calls_from_markup(replies[-1])
    if read is None:
        return False
    log.info("Read raw tool-call markup as %d tool call(s).", len(read.tool_calls))
    replies[-1] = read
    return True


def _total_usage(replies: list) -> dict | None:
    usage = None
    for r in replies:
        if r.usage_metadata:
            usage = add_usage(usage, r.usage_metadata) if usage else r.usage_metadata
    return usage


def _settle(replies: list):
    """The last reply if it is sound, else the plain malformed note; tokens of every attempt count."""
    last = replies[-1]
    usage = _total_usage(replies)
    if leaked_tool_markup(last):
        log.warning("The model returned raw tool-call markup %d times; giving up.", len(replies))
        return AIMessage(MALFORMED, usage_metadata=usage)
    return last if len(replies) == 1 else last.model_copy(update={"usage_metadata": usage})

_openrouter_cls: type | None = None


def _openrouter_class() -> type:
    """Build the OpenRouterChat class on first use, so langchain_openai stays optional."""
    global _openrouter_cls
    if _openrouter_cls is None:
        try:
            from langchain_openai import ChatOpenAI
        except ImportError:
            raise RuntimeError(PROVIDERS_HINT) from None

        class OpenRouterChat(ChatOpenAI):
            """ChatOpenAI pointed at OpenRouter; maps tool_choice none to the OpenAI form."""

            def bind_tools(self, tools, *, tool_choice=None, **kwargs):
                if tool_choice == {"type": "none"}:
                    tool_choice = "none"
                return super().bind_tools(tools, tool_choice=tool_choice, **kwargs)

            # Bound tools reach these as kwargs, so a retry sends the same tools and choice.
            async def ainvoke(self, input, config=None, **kwargs):
                replies = [await super().ainvoke(input, config, **kwargs)]
                while not _recover(replies) and len(replies) <= MARKUP_RETRIES:
                    log.info("Unreadable tool-call markup in the reply; asking again.")
                    replies.append(await super().ainvoke(input, config, **kwargs))
                return _settle(replies)

            def invoke(self, input, config=None, **kwargs):
                replies = [super().invoke(input, config, **kwargs)]
                while not _recover(replies) and len(replies) <= MARKUP_RETRIES:
                    log.info("Unreadable tool-call markup in the reply; asking again.")
                    replies.append(super().invoke(input, config, **kwargs))
                return _settle(replies)

        _openrouter_cls = OpenRouterChat
    return _openrouter_cls


def check_provider_available(entry) -> None:
    """Raise RuntimeError at startup when the entry's provider package is missing."""
    if entry.provider == "openrouter":
        _openrouter_class()


def make_model(entry, settings) -> BaseChatModel:
    """Build the chat model for a menu entry. Keys are read from the environment here."""
    if entry.provider == "anthropic":
        return ChatAnthropic(
            model=entry.model, max_tokens=MAX_TOKENS, api_key=os.environ.get("ANTHROPIC_API_KEY")
        )
    if entry.provider == "openrouter":
        cls = _openrouter_class()
        provider = {"data_collection": "deny", "require_parameters": True}
        if settings.openrouter_zdr:
            provider["zdr"] = True
        headers = {}
        if settings.openrouter_site_url:
            headers["HTTP-Referer"] = settings.openrouter_site_url
        if settings.openrouter_app_title:
            headers["X-Title"] = settings.openrouter_app_title
        body: dict = {"provider": provider}
        effort = getattr(entry, "reasoning_effort", None)
        if effort:
            body["reasoning"] = {"effort": effort}
        return cls(
            model=entry.model,
            base_url=OPENROUTER_URL,
            api_key=os.environ.get("OPENROUTER_API_KEY"),
            max_tokens=MAX_TOKENS,  # sent as max_completion_tokens, OpenRouter's current field
            stream_usage=True,  # with a custom base_url it is off, and streamed runs report 0 tokens
            extra_body=body,
            default_headers=headers or None,
        )
    raise ValueError(f"Unknown provider '{entry.provider}'")


def declined_or(msg: AIMessage) -> AIMessage:
    """Replace a refused reply (Anthropic or OpenAI format) with the plain declined copy."""
    meta = msg.response_metadata or {}
    if meta.get("stop_reason") == "refusal" or meta.get("finish_reason") == "content_filter":
        return AIMessage(DECLINED, usage_metadata=msg.usage_metadata)
    return msg
