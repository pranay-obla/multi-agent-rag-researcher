"""Rule-based LLM router with provider fallback.

Every model call names its kind (supervisor, data, research, summary, synthesis); the router picks a
provider from that, the prompt size and recent provider failures, records why, and retries the same
call on the other provider if the first one fails. Rules and their evidence: notes/step6_bakeoff.md.
"""

import time
from dataclasses import asdict, dataclass

import anthropic
import httpx
import openai
import tiktoken
from langchain.agents.middleware import AgentMiddleware

from src.agents import models
from src.agents.tracing import RunLog

LONG_CONTEXT_TOKENS = 8_000
UNHEALTHY_FOR_S = 60
PROVIDER_ERRORS = (openai.APIError, anthropic.APIError, httpx.HTTPError, TimeoutError)
_ENCODING = tiktoken.get_encoding("cl100k_base")
_unhealthy_until: dict[str, float] = {}


@dataclass(frozen=True)
class Route:
    provider: str
    fast: bool
    rule: str
    reason: str

    @property
    def model(self) -> str:
        return models.model_id(self.provider)


def rule_for(kind: str, prompt_tokens: int) -> Route:
    size = f"{prompt_tokens / 1000:.1f}K-token prompt"
    if kind == "supervisor":
        return Route("anthropic", True, "supervisor-latency",
                     "short planning call: both models routed 12/12, Haiku faster (0.57 s vs 0.83 s TTFT)")
    if kind == "data":
        return Route("anthropic", False, "data-latency",
                     "SQL writing: both 5/5 correct, Haiku faster (0.64 s vs 1.05 s TTFT)")
    if kind in ("research", "synthesis"):
        if prompt_tokens <= LONG_CONTEXT_TOKENS:
            return Route("anthropic", False, f"{kind}-detail",
                         f"{size} ≤ 8K: Haiku gave per-claim citations and more detail at equal grounding "
                         "(prompts over 8K and paper summaries go to gpt-6-luna)")
        return Route("openai", False, f"{kind}-long-context",
                     f"{size} > 8K: Haiku would count ~1.6x more tokens for the same text")
    if kind == "summary":
        return Route("openai", False, "summary-headings",
                     "paper summary: gpt-6-luna copied section headings exactly (26/26 vs 7/39); "
                     "Haiku would count ~1.5x more tokens")
    raise ValueError(f"unknown call kind {kind!r}")


def choose(kind: str, prompt_tokens: int) -> Route:
    route = rule_for(kind, prompt_tokens)
    if _unhealthy_until.get(route.provider, 0) > time.monotonic():
        return Route(models.other(route.provider), route.fast, "fallback-unhealthy",
                     f"{route.provider} failed in the last {UNHEALTHY_FOR_S} s (rule {route.rule} would pick it)")
    return route


def mark_failed(provider: str) -> None:
    _unhealthy_until[provider] = time.monotonic() + UNHEALTHY_FOR_S


def reset_health() -> None:
    _unhealthy_until.clear()


def count_tokens(messages, system: str = "") -> int:
    text = system + "".join(models.text_of(m) + str(getattr(m, "tool_calls", "") or "") for m in messages)
    return len(_ENCODING.encode(text, disallowed_special=()))


def _usage(result) -> dict:
    message = result.result[-1] if hasattr(result, "result") else result
    return getattr(message, "usage_metadata", None) or {}


async def call_with_fallback(kind: str, prompt_tokens: int, invoke, log: RunLog):
    """Run invoke(chat_model, route) on the chosen provider; on a provider error, once on the other one."""
    route = choose(kind, prompt_tokens)
    for attempt in (1, 2):
        log.emit({"type": "llm_route", "kind": kind, "attempt": attempt, "prompt_tokens": prompt_tokens,
                  "provider": route.provider, "model": route.model, "rule": route.rule, "reason": route.reason})
        start = time.perf_counter()
        record = {"node": log.node, "kind": kind, **asdict(route), "model": route.model,
                  "prompt_tokens_est": prompt_tokens, "fallback": attempt == 2}
        try:
            result = await invoke(models.chat_model(route.provider, route.fast), route)
        except PROVIDER_ERRORS as error:
            mark_failed(route.provider)
            record.update(ok=False, error=f"{type(error).__name__}: {str(error)[:200]}",
                          latency_s=round(time.perf_counter() - start, 2))
            log.llm_calls.append(record)
            log.emit({"type": "error", "where": "llm", "provider": route.provider, "message": record["error"]})
            if attempt == 2:
                raise
            route = Route(models.other(route.provider), route.fast, "fallback-error",
                          f"{route.provider} call failed ({type(error).__name__}); retrying on the other provider")
            continue
        usage = _usage(result)
        record.update(ok=True, latency_s=round(time.perf_counter() - start, 2),
                      input_tokens=usage.get("input_tokens", 0), output_tokens=usage.get("output_tokens", 0))
        record["cost_usd"] = models.cost_usd(route.provider, record["input_tokens"], record["output_tokens"])
        log.llm_calls.append(record)
        log.emit({"type": "llm_done", "provider": route.provider, "model": route.model,
                  "latency_s": record["latency_s"], "input_tokens": record["input_tokens"],
                  "output_tokens": record["output_tokens"], "cost_usd": record["cost_usd"]})
        return result


class RouterMiddleware(AgentMiddleware):
    """Routes every model call a worker agent makes. The agent's run context carries its name and RunLog."""

    async def awrap_model_call(self, request, handler):
        context = request.runtime.context
        system = models.text_of(request.system_message) if request.system_message else ""
        tokens = count_tokens(request.messages, system)
        return await call_with_fallback(
            context.agent, tokens, lambda model, route: handler(request.override(model=model)), context.log
        )
