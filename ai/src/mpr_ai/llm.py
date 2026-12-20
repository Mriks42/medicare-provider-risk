"""The LLM behind "Ask the data" and the briefs: Claude through the anthropic SDK.

Every call asks for JSON that matches a schema (structured outputs), so nothing downstream
parses free text. Each call returns its token counts, cost and latency; the worker writes them
to app.llm_calls and adds them to the job. Tests use FakeLLM, which replays scripted answers.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

# US dollars per million tokens: (input, output). Cache writes cost 1.25x input, reads 0.1x.
# From Anthropic's model table as of 2026-12-19. Haiku 5.5 charges more for prompts above 100K
# tokens; these prompts stay under 10K.
PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
    "claude-opus-5-5": (Decimal("4.00"), Decimal("20.00")),
}
MILLION = Decimal(1_000_000)


class LLMError(RuntimeError):
    """The model answered but the answer can't be used (refusal, cut off, invalid JSON)."""

    def __init__(self, message: str, call: LLMCall | None = None) -> None:
        super().__init__(message)
        self.call = call


@dataclass
class LLMCall:
    purpose: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    latency_ms: int = 0
    stop_reason: str | None = None

    @property
    def cost_usd(self) -> Decimal:
        price_in, price_out = PRICES.get(self.model, PRICES["claude-haiku-5-5"])
        cost = (
            Decimal(self.input_tokens) * price_in
            + Decimal(self.cache_write_tokens) * price_in * Decimal("1.25")
            + Decimal(self.cache_read_tokens) * price_in * Decimal("0.1")
            + Decimal(self.output_tokens) * price_out
        ) / MILLION
        return cost.quantize(Decimal("0.000001"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "purpose": self.purpose,
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "latency_ms": self.latency_ms,
            "stop_reason": self.stop_reason,
            "cost_usd": float(self.cost_usd),
        }


@dataclass
class LLMResult:
    data: dict[str, Any]
    call: LLMCall


class LLM(Protocol):
    model: str

    def complete_json(
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int = 4000,
        effort: str | None = None,
    ) -> LLMResult: ...


class AnthropicLLM:
    """Claude via the official SDK. The SDK retries 429/5xx itself (max_retries)."""

    def __init__(
        self, api_key: str, model: str = "claude-haiku-5-5", *, effort: str = "medium"
    ) -> None:
        import anthropic

        self.model = model
        self.effort = effort
        self.client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=120.0)

    def complete_json(
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int = 4000,
        effort: str | None = None,
    ) -> LLMResult:
        started = time.perf_counter()
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            # The system prompt is the stable part (rules, schema): cache it across calls.
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
            "output_config": {
                "effort": effort or self.effort,
                "format": {"type": "json_schema", "schema": schema},
            },
        }
        response = self.client.messages.create(**params)
        usage = response.usage
        call = LLMCall(
            purpose=purpose,
            model=self.model,
            input_tokens=int(usage.input_tokens or 0),
            output_tokens=int(usage.output_tokens or 0),
            cache_read_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
            cache_write_tokens=int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
            latency_ms=int((time.perf_counter() - started) * 1000),
            stop_reason=response.stop_reason,
        )
        if response.stop_reason == "refusal":
            raise LLMError("the model declined to answer", call)
        if response.stop_reason == "max_tokens":
            raise LLMError("the answer was cut off (max_tokens)", call)
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError(f"the answer was not valid JSON: {e}", call) from e
        if not isinstance(data, dict):
            raise LLMError("the answer was not a JSON object", call)
        return LLMResult(data, call)


Script = Callable[[str, str, str], dict[str, Any]]


@dataclass
class FakeLLM:
    """Test double: `script(purpose, system, user)` returns the JSON answer. Records every call."""

    script: Script
    model: str = "fake-llm"
    calls: list[dict[str, Any]] = field(default_factory=list)

    def complete_json(
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int = 4000,
        effort: str | None = None,
    ) -> LLMResult:
        self.calls.append({"purpose": purpose, "system": system, "user": user})
        data = self.script(purpose, system, user)
        tokens_in = (len(system) + len(user)) // 4
        tokens_out = len(json.dumps(data)) // 4
        return LLMResult(data, LLMCall(purpose, self.model, tokens_in, tokens_out, latency_ms=1))


def build_llm(api_key: str, model: str, effort: str = "medium") -> LLM | None:
    """The configured LLM, or None when no key is set (AI features stay hidden)."""
    if not api_key.strip():
        return None
    return AnthropicLLM(api_key, model, effort=effort)
