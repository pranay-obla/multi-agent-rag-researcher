"""The two LLM providers. Model IDs and prices verified 2026-10-19 (notes/step2_api_checks.md)."""

import functools
import os

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

PROVIDERS = ("openai", "anthropic")
CALL_TIMEOUT_S = 45
PRICE_PER_M = {"openai": (0.10, 0.50), "anthropic": (0.10, 0.50)}  # USD per 1M input/output tokens (Haiku: prompts ≤ 100K)


def model_id(provider: str) -> str:
    if provider == "openai":
        return os.environ.get("OPENAI_MODEL", "gpt-6-luna")
    return os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")


def other(provider: str) -> str:
    return "anthropic" if provider == "openai" else "openai"


@functools.cache
def chat_model(provider: str, fast: bool = False) -> BaseChatModel:
    """fast=True is the latency setting used for supervisor planning (no/low reasoning effort)."""
    if provider == "openai":
        extra = {"reasoning_effort": "none"} if fast else {}
        return ChatOpenAI(model=model_id("openai"), stream_usage=True, timeout=CALL_TIMEOUT_S, max_retries=1, **extra)
    extra = {"output_config": {"effort": "low"}} if fast else {}
    # No temperature/top_p/top_k: Haiku 5.5 rejects non-default sampling parameters.
    return ChatAnthropic(model=model_id("anthropic"), max_tokens=1024 if fast else 4096,
                         default_request_timeout=CALL_TIMEOUT_S, max_retries=1, **extra)


def text_of(message) -> str:
    """Visible text of a model message. With Haiku's adaptive thinking, content is a list mixing plain
    strings, thinking blocks and text blocks; keep only the text."""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    return "".join(b if isinstance(b, str) else b.get("text", "") for b in content
                   if isinstance(b, str) or b.get("type") == "text")


def cost_usd(provider: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICE_PER_M[provider]
    return (input_tokens * price_in + output_tokens * price_out) / 1e6
