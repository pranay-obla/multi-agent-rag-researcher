"""Stream one identical prompt to each candidate model; report TTFT, total time, usage fields.

Stdlib only so it shows exactly what goes over the wire. Keys come from the environment.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

PROMPT = (
    "Classify this user question into exactly one of: research, data, summary. "
    "Then give a one-sentence reason.\n"
    "Question: How many papers in the corpus were published in 2024 about tool use?\n"
    "Answer as: <label> - <reason>"
)


def sse_lines(resp):
    for raw in resp:
        line = raw.decode().strip()
        if line.startswith("data: "):
            yield line[6:]


def probe_openai(model):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if os.environ.get("OPENAI_EFFORT"):
        body["reasoning_effort"] = os.environ["OPENAI_EFFORT"]
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}", "Content-Type": "application/json"},
    )
    return run(req, model, parse_openai)


def parse_openai(payload, state):
    if payload == "[DONE]":
        return
    chunk = json.loads(payload)
    for choice in chunk.get("choices", []):
        piece = choice.get("delta", {}).get("content")
        if piece:
            state["text"] += piece
            state.setdefault("ttft", time.perf_counter())
    if chunk.get("usage"):
        state["usage"] = chunk["usage"]


def probe_gemini(model):
    body = {"contents": [{"role": "user", "parts": [{"text": PROMPT}]}]}
    if os.environ.get("GEMINI_THINKING"):
        body["generationConfig"] = {"thinkingConfig": {"thinkingLevel": os.environ["GEMINI_THINKING"]}}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse",
        data=json.dumps(body).encode(),
        headers={"x-goog-api-key": os.environ["GOOGLE_API_KEY"], "Content-Type": "application/json"},
    )
    return run(req, model, parse_gemini)


def parse_gemini(payload, state):
    chunk = json.loads(payload)
    for cand in chunk.get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            if part.get("text") and not part.get("thought"):
                state["text"] += part["text"]
                state.setdefault("ttft", time.perf_counter())
    if chunk.get("usageMetadata"):
        state["usage"] = chunk["usageMetadata"]


def probe_anthropic(model):
    body = {
        "model": model,
        "max_tokens": 1024,
        "messages": [{"role": "user", "content": PROMPT}],
        "stream": True,
    }
    if os.environ.get("ANTHROPIC_EFFORT"):
        body["output_config"] = {"effort": os.environ["ANTHROPIC_EFFORT"]}
    if os.environ.get("ANTHROPIC_THINKING"):
        body["thinking"] = {"type": os.environ["ANTHROPIC_THINKING"]}
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode(),
        headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    return run(req, model, parse_anthropic)


def parse_anthropic(payload, state):
    event = json.loads(payload)
    usage = state.setdefault("usage", {"thinking_blocks": 0})
    if event["type"] == "message_start":
        usage.update(event["message"]["usage"])
    elif event["type"] == "content_block_start" and event["content_block"]["type"] == "thinking":
        usage["thinking_blocks"] += 1
    elif event["type"] == "content_block_delta" and event["delta"]["type"] == "text_delta":
        state["text"] += event["delta"]["text"]
        state.setdefault("ttft", time.perf_counter())
    elif event["type"] == "message_delta":
        usage.update(event["usage"])


def run(req, model, parse):
    state = {"text": ""}
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=float(os.environ.get('TIMEOUT', '90'))) as resp:
            for payload in sse_lines(resp):
                parse(payload, state)
    except urllib.error.HTTPError as e:
        return {"model": model, "error": f"HTTP {e.code}: {json.loads(e.read()).get('error', {}).get('message', '')[:120]}"}
    except (TimeoutError, urllib.error.URLError) as e:
        return {"model": model, "error": f"{type(e).__name__} after {time.perf_counter() - start:.0f}s"}
    end = time.perf_counter()
    return {
        "model": model,
        "ttft_s": round(state.get("ttft", end) - start, 2),
        "total_s": round(end - start, 2),
        "answer": state["text"].strip().replace("\n", " ")[:160],
        "usage": state.get("usage"),
    }


if __name__ == "__main__":
    provider, models = sys.argv[1], sys.argv[2:]
    probe = {"openai": probe_openai, "gemini": probe_gemini, "anthropic": probe_anthropic}[provider]
    repeats = int(os.environ.get("REPEATS", "1"))
    for m in models:
        for _ in range(repeats):
            r = probe(m)
            if "error" in r:
                print(f"{m:24} ERROR {r['error']}")
            elif repeats == 1:
                print(json.dumps(r, indent=1))
            else:
                u = r["usage"] or {}
                out = u.get("completion_tokens", u.get("candidatesTokenCount", u.get("output_tokens")))
                # Anthropic folds thinking into output_tokens, so report how many thinking blocks streamed instead.
                think = (u.get("completion_tokens_details") or {}).get(
                    "reasoning_tokens", u.get("thoughtsTokenCount", u.get("thinking_blocks", 0)))
                print(f"{m:24} ttft {r['ttft_s']:6.2f}s total {r['total_s']:6.2f}s out {out} think {think} | {r['answer'][:60]}")
