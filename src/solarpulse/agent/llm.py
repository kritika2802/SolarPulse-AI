"""LLM abstraction for the agent loop.

The loop speaks the Anthropic Messages format (role + content blocks) internally. Adapters:

* :class:`AnthropicLLM` — real model via the official ``anthropic`` SDK (optional extra).
* :class:`PlannedLLM`   — deterministic planner used for the no-credentials demo and tests.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

DEFAULT_MODEL = "claude-sonnet-5-5"
_TOOL_OUTPUT = re.compile(
    r'<tool_output tool="(?P<tool>[^"]+)" call="(?P<call>\d+)"[^>]*>\n'
    r"(?P<body>.*?)\n</tool_output>",
    re.S,
)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMTurn:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str
    raw_content: list[dict[str, Any]]


class LLM(Protocol):
    @property
    def name(self) -> str: ...

    def complete(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMTurn: ...


class LLMConfigurationError(RuntimeError):
    """The optional LLM integration is not installed or not configured."""


class AnthropicLLM:
    """Claude via the official SDK. The API key is read by the SDK from ANTHROPIC_API_KEY."""

    def __init__(self, model: str | None = None, max_tokens: int = 4096) -> None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise LLMConfigurationError(
                "ANTHROPIC_API_KEY is not set. Export it in your shell (never commit it), or run "
                "the deterministic demo: solarpulse agent demo"
            )
        try:
            import anthropic
        except ImportError as exc:
            raise LLMConfigurationError(
                "The 'anthropic' package is not installed: uv sync --extra agent"
            ) from exc
        self._client = anthropic.Anthropic()
        self.model = model or os.environ.get("SOLARPULSE_AGENT_MODEL", DEFAULT_MODEL)
        self.max_tokens = max_tokens

    @property
    def name(self) -> str:
        return f"anthropic:{self.model}"

    def complete(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMTurn:
        response = self._client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            tools=tools,  # type: ignore[arg-type]
            messages=messages,  # type: ignore[arg-type]
        )
        return turn_from_anthropic(response)


def turn_from_anthropic(response: Any) -> LLMTurn:
    """Convert an SDK ``Message`` into an :class:`LLMTurn` (kept separate for testing)."""
    raw = [b.model_dump(mode="json", exclude_none=True) for b in response.content]
    texts = [b["text"] for b in raw if b.get("type") == "text"]
    calls = [
        ToolCall(id=b["id"], name=b["name"], arguments=dict(b.get("input") or {}))
        for b in raw
        if b.get("type") == "tool_use"
    ]
    return LLMTurn("\n".join(texts), calls, str(response.stop_reason), raw)


def tool_results_from_messages(messages: Sequence[dict[str, Any]]) -> dict[int, tuple[str, Any]]:
    """Parse ``call index -> (tool name, parsed JSON)`` from tool_result blocks sent so far."""
    out: dict[int, tuple[str, Any]] = {}
    for m in messages:
        if m["role"] != "user" or not isinstance(m["content"], list):
            continue
        for block in m["content"]:
            if block.get("type") != "tool_result":
                continue
            for match in _TOOL_OUTPUT.finditer(str(block.get("content", ""))):
                try:
                    body: Any = json.loads(match["body"])
                except json.JSONDecodeError:
                    body = match["body"]
                out[int(match["call"])] = (match["tool"], body)
    return out


Step = tuple[str, dict[str, Any] | Callable[[dict[int, tuple[str, Any]]], dict[str, Any] | None]]


@dataclass
class PlannedLLM:
    """Deterministic stand-in for an LLM: executes a fixed tool plan, then writes a templated
    answer from the tool results. It does no language understanding — it exists so the full
    MCP loop can be demonstrated and tested without credentials."""

    plan: list[Step]
    summarize: Callable[[dict[int, tuple[str, Any]]], str]
    label: str = "planned"
    _issued: int = field(default=0, init=False)

    @property
    def name(self) -> str:
        return f"deterministic:{self.label}"

    def complete(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> LLMTurn:
        results = tool_results_from_messages(messages)
        while self._issued < len(self.plan):
            tool, spec = self.plan[self._issued]
            self._issued += 1
            args = spec(results) if callable(spec) else spec
            if args is None:  # step not applicable given earlier results
                continue
            call = ToolCall(id=f"plan_{self._issued}", name=tool, arguments=args)
            block = {"type": "tool_use", "id": call.id, "name": tool, "input": args}
            return LLMTurn("", [call], "tool_use", [block])
        text = self.summarize(results)
        return LLMTurn(text, [], "end_turn", [{"type": "text", "text": text}])
