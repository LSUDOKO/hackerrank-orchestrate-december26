"""Claude client, retries and the token ledger behind usage_report.md.

Credentials come from the environment the way the Anthropic SDK resolves them
(ANTHROPIC_API_KEY, or a profile from `ant auth login`); nothing is read or stored
here. Every call goes through `call()`, which records its usage per model.

Server-side refusal fallback is on: if the main model declines a request, the API
re-runs it on a fallback model inside the same call, and the ledger records which
model was billed.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import anthropic
from anthropic.types.beta import BetaFallbackMessageIterationUsage, BetaMessage, BetaMessageIterationUsage, BetaUsage

TokenUsage = BetaUsage | BetaMessageIterationUsage | BetaFallbackMessageIterationUsage

MODEL = "claude-opus-5-5"
EFFORT = "high"
MAX_TOKENS = 32000
FALLBACK_BETA = "server-side-fallback-2026-07-01"
SDK_MAX_RETRIES = 6  # the SDK's own retries on 429/5xx, with its backoff
REQUEST_TIMEOUT_S = 900  # a long adaptive-thinking turn can take minutes
MAX_ATTEMPTS = 4  # our own attempts per turn (3 retries), on top of the SDK retries, for drops mid-stream
BACKOFF_S = 20  # seconds, multiplied by the attempt number

# USD per million tokens: input, output, cache write (5 min), cache read.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 6.25, 0.50),
    "claude-opus-4-8": (5.00, 25.00, 6.25, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
}


@dataclass
class ModelUsage:
    calls: int = 0
    input: int = 0
    output: int = 0
    cache_write: int = 0
    cache_read: int = 0

    def cost(self, model: str) -> float:
        """List-price cost; a model missing from PRICES raises, so the report never shows a guessed price."""
        p_in, p_out, p_w, p_r = PRICES[model]
        return (self.input * p_in + self.output * p_out + self.cache_write * p_w + self.cache_read * p_r) / 1e6


@dataclass
class Ledger:
    by_model: dict[str, ModelUsage] = field(default_factory=dict)
    refusals: int = 0
    fallbacks: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, model: str, usage: TokenUsage, count_call: bool = True) -> None:
        with self.lock:
            u = self.by_model.setdefault(model, ModelUsage())
            u.calls += int(count_call)
            u.input += usage.input_tokens or 0
            u.output += usage.output_tokens or 0
            u.cache_write += getattr(usage, "cache_creation_input_tokens", 0) or 0
            u.cache_read += getattr(usage, "cache_read_input_tokens", 0) or 0

    def record(self, response: BetaMessage) -> None:
        usage = response.usage
        iterations = [it for it in (getattr(usage, "iterations", None) or []) if it.type in ("message", "fallback_message")]
        if iterations:
            for i, it in enumerate(iterations):
                self.add(it.model or MODEL, it, count_call=(i == 0))
                if it.type == "fallback_message":
                    with self.lock:
                        self.fallbacks += 1
        else:
            self.add(response.model or MODEL, usage)
        if response.stop_reason == "refusal":
            with self.lock:
                self.refusals += 1

    def as_dict(self) -> dict:
        return {m: vars(u) | {"cost_usd": round(u.cost(m), 4)} for m, u in self.by_model.items()} | {
            "_refusals": self.refusals, "_fallbacks": self.fallbacks}


LEDGER = Ledger()
_CLIENT: anthropic.Anthropic | None = None


def client() -> anthropic.Anthropic:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = anthropic.Anthropic(max_retries=SDK_MAX_RETRIES, timeout=REQUEST_TIMEOUT_S)
    return _CLIENT


def call(system: list[dict], messages: list[dict], tools: list[dict], effort: str = EFFORT) -> BetaMessage:
    """One streamed model turn with refusal fallback; returns the final message."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with client().beta.messages.stream(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=messages,
                tools=tools,
                tool_choice={"type": "auto"},
                thinking={"type": "adaptive"},
                output_config={"effort": effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                response = stream.get_final_message()
            LEDGER.record(response)
            return response
        except (anthropic.APIConnectionError, anthropic.InternalServerError, anthropic.RateLimitError):
            if attempt == MAX_ATTEMPTS:
                raise
            time.sleep(BACKOFF_S * attempt)
    raise AssertionError("the loop returns or raises")
