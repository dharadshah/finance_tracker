"""
One interface over the LLM providers (Anthropic Claude, Groq), chosen with
LLM_PROVIDER in .env. Used by the advisor chats and the rebalancing agent.

    client = get_llm_client()
    reply = client.complete(system="...", messages=[{"role": "user", "content": "..."}])

complete_with_tools() also lets the model call advisor tools (read-only lookups
in the local database) before it answers. Anthropic runs the tool loop; Groq
answers from the prompt alone for now. server_tools are run by the provider
itself (Anthropic's web search): the client only sends their spec, reports the
searches as progress and keeps the result links.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from finance_tracker.config import settings
from finance_tracker.constants.advisor_tools import MAX_TOOL_ROUNDS
from finance_tracker.constants.stock_rebalance import WEB_SEARCH_TOOL_NAME
from finance_tracker.constants.agent_events import AgentEventType
from finance_tracker.services.advisor_tools.base import ToolRegistry
from finance_tracker.services.agent_events import AgentEvent, EventSink, emit
from finance_tracker.services.cancellation import CancelToken, OperationCancelled
from finance_tracker.constants.llm import (
    ANTHROPIC_AUTO_CACHE,
    ANTHROPIC_MAX_TOKENS,
    ANTHROPIC_SERVER_TOOL_USE,
    ANTHROPIC_STOP_MAX_TOKENS,
    ANTHROPIC_STOP_PAUSE_TURN,
    ANTHROPIC_STOP_TOOL_USE,
    ANTHROPIC_WEB_SEARCH_RESULT,
    MAX_SOURCES_KEPT,
    USAGE_FIELDS,
    WEB_SEARCH_REQUESTS,
    GROQ_FINISH_LENGTH,
    GROQ_REASONING_EFFORT,
    LLM_TIMEOUT_SECONDS,
    LLMMessages,
    LLMProvider,
)

logger = logging.getLogger(__name__)


class LLMConfigError(Exception):
    """Provider, key or package is not set up. The user can fix it."""


class LLMCallError(Exception):
    """The provider call failed or returned nothing."""


class LLMCancelled(OperationCancelled):
    """Stopped by the user; the provider connection was closed."""


@dataclass
class LLMReply:
    text:       str
    model:      str
    tools_used: list[str] = field(default_factory=list)
    truncated:  bool = False     # the answer stopped at the token limit
    web_searches: list[str] = field(default_factory=list)    # queries the provider searched
    sources:    list[dict] = field(default_factory=list)     # {url, title, page_age} of the results
    usage:      dict = field(default_factory=dict)           # tokens over all rounds (see USAGE_FIELDS)


def add_usage(total: dict, final) -> None:
    """Add one response's token counts (and web searches) to a running total."""
    usage = getattr(final, "usage", None)
    if usage is None:
        return
    for name in USAGE_FIELDS:
        value = getattr(usage, name, None)
        if isinstance(value, int):
            total[name] = total.get(name, 0) + value
    searches = getattr(getattr(usage, "server_tool_use", None), WEB_SEARCH_REQUESTS, None)
    if isinstance(searches, int):
        total[WEB_SEARCH_REQUESTS] = total.get(WEB_SEARCH_REQUESTS, 0) + searches
    total["requests"] = total.get("requests", 0) + 1


class LLMClient(ABC):
    provider: str = ""
    supports_tools: bool = False     # True when complete_with_tools really runs tools

    @abstractmethod
    def complete(self, system: str, messages: list[dict], max_tokens: int,
                 temperature: float | None = None, cancel: CancelToken | None = None) -> LLMReply:
        """messages: [{"role": "user" | "assistant", "content": str}], starting with a user turn.
        The answer is streamed; if `cancel` is set the stream is closed and LLMCancelled raised,
        so the provider stops generating."""

    def complete_with_tools(self, system: str, messages: list[dict], tools: ToolRegistry,
                            max_tokens: int, temperature: float | None = None,
                            cancel: CancelToken | None = None,
                            max_rounds: int = MAX_TOOL_ROUNDS,
                            on_event: EventSink | None = None,
                            thinking: dict | None = None,
                            server_tools: list[dict] | None = None) -> LLMReply:
        """Like complete(), but the model may call `tools` first, for up to max_rounds
        round trips. on_event receives progress (thinking, text, tool calls); thinking is
        the provider's thinking setting; server_tools are tools the provider runs itself
        (web search). Providers without tool support answer from the prompt alone."""
        return self.complete(system, messages, max_tokens, temperature, cancel)


class AnthropicLLMClient(LLMClient):
    provider = LLMProvider.ANTHROPIC
    supports_tools = True
    WEB_SEARCH = WEB_SEARCH_TOOL_NAME

    def __init__(self, api_key: str, model: str):
        try:
            import anthropic
        except ImportError as exc:
            raise LLMConfigError(LLMMessages.NOT_INSTALLED.format(package="anthropic")) from exc
        self._client = anthropic.Anthropic(api_key=api_key, timeout=LLM_TIMEOUT_SECONDS)
        self.model = model

    def complete(self, system: str, messages: list[dict], max_tokens: int,
                 temperature: float | None = None, cancel: CancelToken | None = None) -> LLMReply:
        # temperature is not sent: Claude models with adaptive thinking manage it themselves
        text, model, final = self._stream(system, messages, max_tokens, cancel)
        reply = self._reply(text, model)
        reply.truncated = self._truncated(final)
        add_usage(reply.usage, final)
        logger.info("Anthropic usage: %s", reply.usage)
        return reply

    def complete_with_tools(self, system: str, messages: list[dict], tools: ToolRegistry,
                            max_tokens: int, temperature: float | None = None,
                            cancel: CancelToken | None = None,
                            max_rounds: int = MAX_TOOL_ROUNDS,
                            on_event: EventSink | None = None,
                            thinking: dict | None = None,
                            server_tools: list[dict] | None = None) -> LLMReply:
        if not tools and not server_tools:
            return self.complete(system, messages, max_tokens, temperature, cancel)
        conversation = list(messages)
        used: list[str] = []
        searches: list[str] = []
        sources: dict[str, dict] = {}
        usage: dict = {}
        text, model = "", self.model
        for round_no in range(max_rounds + 1):
            extra: dict = {"tools": tools.specs() + list(server_tools or [])}
            if thinking:
                extra["thinking"] = thinking
            if round_no == max_rounds:
                extra["tool_choice"] = {"type": "none"}     # out of rounds: answer with what it has
            emit(on_event, AgentEvent(AgentEventType.ROUND, round=round_no + 1))
            text, model, final = self._stream(system, conversation, max_tokens, cancel,
                                              on_event=on_event, **extra)
            self._collect_searches(final, searches, sources)
            add_usage(usage, final)
            stop = getattr(final, "stop_reason", None) if final is not None else None
            if stop == ANTHROPIC_STOP_PAUSE_TURN:
                # a long web search paused the turn: send it back unchanged so the model continues
                conversation += [{"role": "assistant", "content": final.content}]
                continue
            if stop != ANTHROPIC_STOP_TOOL_USE:
                break
            results = []
            for block in final.content:
                if getattr(block, "type", "") != "tool_use":
                    continue
                if cancel is not None and cancel.cancelled:
                    raise LLMCancelled(cancel.request_id)
                emit(on_event, AgentEvent(AgentEventType.TOOL_STARTED, tool=block.name,
                                          input=block.input if isinstance(block.input, dict) else None))
                result = tools.execute(block.name, block.input)
                used.append(block.name)
                emit(on_event, AgentEvent(AgentEventType.TOOL_DONE, tool=block.name, ok=not result.is_error,
                                          summary=result.summary or (result.content[:300] if result.is_error else None)))
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": result.content, "is_error": result.is_error})
            # the assistant turn goes back unchanged (thinking blocks included), then the results
            conversation += [{"role": "assistant", "content": final.content},
                             {"role": "user", "content": results}]
        reply = self._reply(text, model)
        reply.tools_used = used
        reply.truncated = self._truncated(final)
        reply.web_searches = searches
        reply.sources = list(sources.values())[:MAX_SOURCES_KEPT]
        reply.usage = usage
        logger.info("Anthropic usage over %s request(s): %s", usage.get("requests", 0), usage)
        return reply

    @staticmethod
    def _collect_searches(final, searches: list[str], sources: dict[str, dict]) -> None:
        """Queries and result links of the provider's web searches in one response."""
        for block in getattr(final, "content", None) or []:
            kind = getattr(block, "type", "")
            if kind == ANTHROPIC_SERVER_TOOL_USE:
                query = (getattr(block, "input", None) or {}).get("query") if isinstance(
                    getattr(block, "input", None), dict) else None
                if query:
                    searches.append(query)
            elif kind == ANTHROPIC_WEB_SEARCH_RESULT:
                results = getattr(block, "content", None)
                for r in results if isinstance(results, list) else []:
                    url = getattr(r, "url", None)
                    if url and url not in sources:
                        sources[url] = {"url": url, "title": getattr(r, "title", None),
                                        "page_age": getattr(r, "page_age", None)}

    @staticmethod
    def _search_event(block) -> AgentEvent | None:
        """Progress event for a finished web search block (shown like a tool call)."""
        kind = getattr(block, "type", "")
        if kind == ANTHROPIC_SERVER_TOOL_USE:
            data = getattr(block, "input", None)
            return AgentEvent(AgentEventType.TOOL_STARTED, tool=getattr(block, "name", None),
                              input=data if isinstance(data, dict) else None)
        if kind == ANTHROPIC_WEB_SEARCH_RESULT:
            results = getattr(block, "content", None)
            if isinstance(results, list):
                return AgentEvent(AgentEventType.TOOL_DONE, tool=AnthropicLLMClient.WEB_SEARCH, ok=True,
                                  summary=f"{len(results)} results")
            code = getattr(results, "error_code", None) or "error"
            return AgentEvent(AgentEventType.TOOL_DONE, tool=AnthropicLLMClient.WEB_SEARCH, ok=False,
                              summary=str(code))
        return None

    @staticmethod
    def _truncated(final) -> bool:
        return getattr(final, "stop_reason", None) == ANTHROPIC_STOP_MAX_TOKENS

    def _stream(self, system: str, messages: list[dict], max_tokens: int,
                cancel: CancelToken | None, on_event: EventSink | None = None,
                **extra) -> tuple[str, str, object | None]:
        """One streamed request. Returns (text, model, final message or None)."""
        parts: list[str] = []
        model = self.model
        final = None
        try:
            with self._client.messages.stream(
                model=self.model,
                system=system,
                messages=messages,
                max_tokens=max(max_tokens, ANTHROPIC_MAX_TOKENS),
                extra_body=ANTHROPIC_AUTO_CACHE,
                **extra,
            ) as stream:
                for event in stream:
                    if cancel is not None and cancel.cancelled:
                        raise LLMCancelled(cancel.request_id)   # leaving the block closes the connection
                    if getattr(event, "type", "") == "content_block_delta" and \
                            getattr(event.delta, "type", "") == "text_delta":
                        parts.append(event.delta.text)
                        emit(on_event, AgentEvent(AgentEventType.TEXT, text=event.delta.text))
                    elif getattr(event, "type", "") == "content_block_delta" and \
                            getattr(event.delta, "type", "") == "thinking_delta":
                        emit(on_event, AgentEvent(AgentEventType.THINKING, text=event.delta.thinking))
                    elif getattr(event, "type", "") == "message_start":
                        model = getattr(event.message, "model", model)
                    elif getattr(event, "type", "") == "content_block_stop":
                        search = self._search_event(getattr(event, "content_block", None))
                        if search is not None:
                            emit(on_event, search)
                if hasattr(stream, "get_final_message"):
                    final = stream.get_final_message()
        except LLMCancelled:
            raise
        except Exception as exc:
            raise LLMCallError(LLMMessages.CALL_FAILED.format(provider="Anthropic", error=exc)) from exc
        return "".join(parts).strip(), model, final

    @staticmethod
    def _reply(text: str, model: str) -> LLMReply:
        if not text:
            raise LLMCallError(LLMMessages.EMPTY_REPLY.format(provider="Anthropic"))
        return LLMReply(text=text, model=model)


class GroqLLMClient(LLMClient):
    provider = LLMProvider.GROQ

    def __init__(self, api_key: str, model: str):
        try:
            from groq import Groq
        except ImportError as exc:
            raise LLMConfigError(LLMMessages.NOT_INSTALLED.format(package="groq")) from exc
        self._client = Groq(api_key=api_key, timeout=LLM_TIMEOUT_SECONDS)
        self.model = model

    def complete(self, system: str, messages: list[dict], max_tokens: int,
                 temperature: float | None = None, cancel: CancelToken | None = None) -> LLMReply:
        kwargs = {"temperature": temperature} if temperature is not None else {}
        parts: list[str] = []
        stream = None
        truncated = False
        try:
            stream = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": system}, *messages],
                max_completion_tokens=max_tokens,
                reasoning_effort=GROQ_REASONING_EFFORT,
                stream=True,
                **kwargs,
            )
            for chunk in stream:
                if cancel is not None and cancel.cancelled:
                    raise LLMCancelled(cancel.request_id)
                if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                    parts.append(chunk.choices[0].delta.content)
                if chunk.choices and getattr(chunk.choices[0], "finish_reason", None) == GROQ_FINISH_LENGTH:
                    truncated = True
        except LLMCancelled:
            raise
        except Exception as exc:
            raise LLMCallError(LLMMessages.CALL_FAILED.format(provider="Groq", error=exc)) from exc
        finally:
            if stream is not None and hasattr(stream, "close"):
                stream.close()
        text = "".join(parts).strip()
        if not text:
            raise LLMCallError(LLMMessages.EMPTY_REPLY.format(provider="Groq"))
        return LLMReply(text=text, model=self.model, truncated=truncated)


def get_llm_client(provider: str | None = None) -> LLMClient:
    """Client for the configured provider. Raises LLMConfigError if it is not set up."""
    provider = (provider or settings.llm_provider or "").strip().lower()
    if provider == LLMProvider.ANTHROPIC:
        if not settings.anthropic_api_key:
            raise LLMConfigError(LLMMessages.NO_API_KEY.format(key="ANTHROPIC_API_KEY", provider=provider))
        return AnthropicLLMClient(settings.anthropic_api_key, settings.anthropic_model)
    if provider == LLMProvider.GROQ:
        if not settings.groq_api_key:
            raise LLMConfigError(LLMMessages.NO_API_KEY.format(key="GROQ_API_KEY", provider=provider))
        return GroqLLMClient(settings.groq_api_key, settings.groq_model)
    raise LLMConfigError(LLMMessages.UNKNOWN_PROVIDER.format(options=", ".join(LLMProvider.ALL), value=provider))
