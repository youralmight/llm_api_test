"""
Test suite A: /v1/chat/completions — 56+ tests.
"""
from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path
from typing import Any

from tests.base import (
    RunContext, TestResult, Status,
    post_json, post_json_stream,
    parse_sse_lines, assemble_sse_content, assemble_sse_tool_calls,
    safe_get, is_rate_limited, http_ok,
)

SUITE = "A /v1/chat/completions"
PATH = "/v1/chat/completions"

ASSETS = Path(__file__).parent.parent / "assets"

_WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get weather for a city",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
    },
}

_TIME_TOOL = {
    "type": "function",
    "function": {
        "name": "get_time",
        "description": "Get current time for a timezone",
        "parameters": {
            "type": "object",
            "properties": {"timezone": {"type": "string"}},
            "required": ["timezone"],
        },
    },
}


def _base_body(ctx: RunContext, **kwargs) -> dict:
    b = {"model": ctx.model, "messages": [{"role": "user", "content": "Reply with exactly: PONG"}], "max_tokens": 20}
    b.update(kwargs)
    return b


async def _chat(ctx: RunContext, body: dict, timeout: float = 30.0) -> tuple[int, Any, float, float]:
    return await post_json(ctx, PATH, body, timeout=timeout)


async def _stream(ctx: RunContext, body: dict, timeout: float = 60.0) -> tuple[int, list[str], float, float]:
    return await post_json_stream(ctx, PATH, body, timeout=timeout)


# ── A1. Core Text Generation ──────────────────────────────────────────────────

async def test_basic_completion(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _chat(ctx, _base_body(ctx))
    if is_rate_limited(status):
        return TestResult(SUITE, "A1.1 Basic completion", Status.RATE_LIMITED)
    content = safe_get(body, "choices", 0, "message", "content") or ""
    finish = safe_get(body, "choices", 0, "finish_reason")
    usage = body.get("usage", {}) if isinstance(body, dict) else {}
    if not http_ok(status) or not content:
        return TestResult(SUITE, "A1.1 Basic completion", Status.FAIL,
                          notes=f"HTTP {status}, body={str(body)[:200]}", elapsed_ms=elapsed)
    if "pong" not in content.lower():
        return TestResult(SUITE, "A1.1 Basic completion", Status.FAIL,
                          notes=f"'pong' not in response: {content[:100]}", elapsed_ms=elapsed)
    if not finish:
        return TestResult(SUITE, "A1.1 Basic completion", Status.PARTIAL,
                          notes="finish_reason missing", elapsed_ms=elapsed)
    if not all(k in usage for k in ("prompt_tokens", "completion_tokens", "total_tokens")):
        return TestResult(SUITE, "A1.1 Basic completion", Status.PARTIAL,
                          notes="usage fields incomplete", elapsed_ms=elapsed)
    return TestResult(SUITE, "A1.1 Basic completion", Status.PASS,
                      notes=f"content='{content[:50]}' finish={finish}", elapsed_ms=elapsed)


async def test_streaming(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, stream=True)
    status, lines, elapsed, ttfb = await _stream(ctx, body)
    if is_rate_limited(status):
        return TestResult(SUITE, "A1.2 Streaming (SSE)", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "A1.2 Streaming (SSE)", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed, ttfb_ms=ttfb)
    data_lines = [l for l in lines if l.startswith("data: ")]
    has_done = any("[DONE]" in l for l in data_lines)
    chunks = parse_sse_lines(lines)
    content = assemble_sse_content(chunks)
    if not chunks:
        return TestResult(SUITE, "A1.2 Streaming (SSE)", Status.FAIL,
                          notes="No chunks received", elapsed_ms=elapsed, ttfb_ms=ttfb)
    if not has_done:
        return TestResult(SUITE, "A1.2 Streaming (SSE)", Status.PARTIAL,
                          notes="[DONE] sentinel missing", elapsed_ms=elapsed, ttfb_ms=ttfb)
    if "pong" not in content.lower():
        return TestResult(SUITE, "A1.2 Streaming (SSE)", Status.PARTIAL,
                          notes=f"content mismatch: {content[:100]}", elapsed_ms=elapsed, ttfb_ms=ttfb)
    return TestResult(SUITE, "A1.2 Streaming (SSE)", Status.PASS,
                      notes=f"{len(chunks)} chunks, TTFB={ttfb:.0f}ms", elapsed_ms=elapsed, ttfb_ms=ttfb)


async def test_streaming_ttfb(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, stream=True)
    status, lines, elapsed, ttfb = await _stream(ctx, body)
    if not http_ok(status) or not lines:
        return TestResult(SUITE, "A1.3 Streaming TTFB", Status.SKIP, notes="stream failed")
    ratio = ttfb / elapsed if elapsed > 0 else 1.0
    notes = f"TTFB={ttfb:.0f}ms, total={elapsed:.0f}ms, ratio={ratio:.2f}"
    if ratio >= 0.5:
        return TestResult(SUITE, "A1.3 Streaming TTFB", Status.PARTIAL,
                          notes=f"[WARNING] suspect buffering — {notes}", elapsed_ms=elapsed, ttfb_ms=ttfb)
    return TestResult(SUITE, "A1.3 Streaming TTFB", Status.PASS, notes=notes, elapsed_ms=elapsed, ttfb_ms=ttfb)


async def test_system_message(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "system", "content": "Only reply BEEP"},
                         {"role": "user", "content": "Hello"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    if not http_ok(status):
        return TestResult(SUITE, "A1.4 System message", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "beep" not in content.lower():
        return TestResult(SUITE, "A1.4 System message", Status.FAIL,
                          notes=f"System not followed: '{content[:80]}'", elapsed_ms=elapsed)
    return TestResult(SUITE, "A1.4 System message", Status.PASS, notes=f"'{content[:50]}'", elapsed_ms=elapsed)


async def test_multi_turn(ctx: RunContext) -> TestResult:
    messages = [
        {"role": "user", "content": "My favorite color combination is CRIMSON-AZURE."},
        {"role": "assistant", "content": "Got it, CRIMSON-AZURE is your favorite color combination."},
        {"role": "user", "content": "What is my favorite color combination?"},
    ]
    status, body, elapsed, _ = await _chat(ctx, {"model": ctx.model, "messages": messages, "max_tokens": 30})
    content = safe_get(body, "choices", 0, "message", "content") or ""
    if not http_ok(status):
        return TestResult(SUITE, "A1.5 Multi-turn context", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "crimson-azure" not in content.lower() and "crimson" not in content.lower():
        return TestResult(SUITE, "A1.5 Multi-turn context", Status.FAIL,
                          notes=f"Color not recalled: '{content[:80]}'", elapsed_ms=elapsed)
    return TestResult(SUITE, "A1.5 Multi-turn context", Status.PASS, notes=f"'{content[:60]}'", elapsed_ms=elapsed)


async def test_temperature(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _chat(ctx, _base_body(ctx, temperature=0.0))
    if is_rate_limited(status):
        return TestResult(SUITE, "A1.6 temperature", Status.RATE_LIMITED)
    ok = http_ok(status)
    return TestResult(SUITE, "A1.6 temperature", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_top_p(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _chat(ctx, _base_body(ctx, top_p=0.9))
    ok = http_ok(status)
    return TestResult(SUITE, "A1.7 top_p", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_seed_reproducibility(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "messages": [{"role": "user", "content": "Reply with a single random word"}],
            "max_tokens": 10, "seed": 42, "temperature": 0.0}
    s1, b1, e1, _ = await _chat(ctx, body)
    s2, b2, e2, _ = await _chat(ctx, body)
    c1 = safe_get(b1, "choices", 0, "message", "content") or ""
    c2 = safe_get(b2, "choices", 0, "message", "content") or ""
    if not http_ok(s1) or not http_ok(s2):
        return TestResult(SUITE, "A1.8 seed reproducibility", Status.FAIL, notes=f"HTTP {s1}/{s2}")
    match = c1.strip().lower() == c2.strip().lower()
    status = Status.PASS if match else Status.PARTIAL
    return TestResult(SUITE, "A1.8 seed reproducibility", status,
                      notes=f"r1='{c1[:40]}' r2='{c2[:40]}' match={match}")


async def test_stop_sequences(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50, "stop": ["STOP"],
            "messages": [{"role": "user", "content": "Say the word STOP and then continue talking"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    if not http_ok(status):
        return TestResult(SUITE, "A1.9 stop sequences", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "STOP" in content:
        return TestResult(SUITE, "A1.9 stop sequences", Status.FAIL,
                          notes=f"STOP appeared in output: '{content[:80]}'", elapsed_ms=elapsed)
    return TestResult(SUITE, "A1.9 stop sequences", Status.PASS, notes=f"'{content[:60]}'", elapsed_ms=elapsed)


async def test_max_tokens(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 5,
            "messages": [{"role": "user", "content": "Count from 1 to 100"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    finish = safe_get(body_resp, "choices", 0, "finish_reason")
    comp = safe_get(body_resp, "usage", "completion_tokens") or 0
    if not http_ok(status):
        return TestResult(SUITE, "A1.10 max_tokens", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if comp > 5 and comp != 0:
        return TestResult(SUITE, "A1.10 max_tokens", Status.FAIL,
                          notes=f"completion_tokens={comp} > 5", elapsed_ms=elapsed)
    return TestResult(SUITE, "A1.10 max_tokens", Status.PASS,
                      notes=f"completion_tokens={comp}, finish={finish}", elapsed_ms=elapsed)


async def test_max_completion_tokens(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_completion_tokens": 5,
            "messages": [{"role": "user", "content": "Count from 1 to 100"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if is_rate_limited(status):
        return TestResult(SUITE, "A1.11 max_completion_tokens", Status.RATE_LIMITED)
    if status == 400:
        return TestResult(SUITE, "A1.11 max_completion_tokens", Status.FAIL,
                          notes="HTTP 400 — field rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "A1.11 max_completion_tokens", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_n_choices(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, n=2)
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    choices = safe_get(body_resp, "choices") or []
    if not http_ok(status):
        return TestResult(SUITE, "A1.12 n>1", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    n = len(choices)
    if n < 2:
        return TestResult(SUITE, "A1.12 n>1", Status.FAIL, notes=f"Got {n} choices", elapsed_ms=elapsed)
    return TestResult(SUITE, "A1.12 n>1", Status.PASS, notes=f"{n} choices", elapsed_ms=elapsed)


async def test_presence_penalty(ctx: RunContext) -> TestResult:
    status, _, elapsed, _ = await _chat(ctx, _base_body(ctx, presence_penalty=0.5))
    ok = http_ok(status)
    return TestResult(SUITE, "A1.13 presence_penalty", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_frequency_penalty(ctx: RunContext) -> TestResult:
    status, _, elapsed, _ = await _chat(ctx, _base_body(ctx, frequency_penalty=0.5))
    ok = http_ok(status)
    return TestResult(SUITE, "A1.14 frequency_penalty", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_logit_bias(ctx: RunContext) -> TestResult:
    status, _, elapsed, _ = await _chat(ctx, _base_body(ctx, logit_bias={"1234": -100}))
    ok = http_ok(status)
    return TestResult(SUITE, "A1.15 logit_bias", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_user_field(ctx: RunContext) -> TestResult:
    status, _, elapsed, _ = await _chat(ctx, _base_body(ctx, user="test-user"))
    ok = http_ok(status)
    return TestResult(SUITE, "A1.16 user field", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_stream_options_include_usage(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, stream=True, stream_options={"include_usage": True})
    status, lines, elapsed, ttfb = await _stream(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A1.17 stream_options.include_usage", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    chunks = parse_sse_lines(lines)
    has_usage = any("usage" in c and c.get("usage") for c in chunks)
    if not has_usage:
        return TestResult(SUITE, "A1.17 stream_options.include_usage", Status.FAIL,
                          notes="usage not in stream chunks", elapsed_ms=elapsed)
    return TestResult(SUITE, "A1.17 stream_options.include_usage", Status.PASS,
                      notes="usage present in stream", elapsed_ms=elapsed)


async def test_usage_completeness(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _chat(ctx, _base_body(ctx))
    if not http_ok(status):
        return TestResult(SUITE, "A1.18 usage completeness", Status.SKIP, notes="basic request failed")
    usage = body.get("usage", {}) if isinstance(body, dict) else {}
    missing = [k for k in ("prompt_tokens", "completion_tokens", "total_tokens") if not usage.get(k)]
    if missing:
        return TestResult(SUITE, "A1.18 usage completeness", Status.FAIL,
                          notes=f"Missing or zero: {missing}", elapsed_ms=elapsed)
    return TestResult(SUITE, "A1.18 usage completeness", Status.PASS,
                      notes=str(usage), elapsed_ms=elapsed)


# ── A2. Tool Calling ──────────────────────────────────────────────────────────

async def test_basic_tool_call(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50,
            "tools": [_WEATHER_TOOL],
            "messages": [{"role": "user", "content": "What's the weather in Beijing?"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A2.19 Basic tool call", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tool_calls = safe_get(body_resp, "choices", 0, "message", "tool_calls") or []
    if not tool_calls:
        return TestResult(SUITE, "A2.19 Basic tool call", Status.FAIL,
                          notes="No tool_calls in response", elapsed_ms=elapsed)
    name = safe_get(tool_calls, 0, "function", "name") or ""
    if name != "get_weather":
        return TestResult(SUITE, "A2.19 Basic tool call", Status.FAIL,
                          notes=f"Wrong function: {name}", elapsed_ms=elapsed)
    return TestResult(SUITE, "A2.19 Basic tool call", Status.PASS, notes=f"name={name}", elapsed_ms=elapsed)


async def test_parallel_tool_calls(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100,
            "tools": [_WEATHER_TOOL, _TIME_TOOL],
            "parallel_tool_calls": True,
            "messages": [{"role": "user",
                          "content": "What's the weather in Beijing and the time in Tokyo?"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A2.21 Parallel tool calls", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tool_calls = safe_get(body_resp, "choices", 0, "message", "tool_calls") or []
    n = len(tool_calls)
    if n < 2:
        return TestResult(SUITE, "A2.21 Parallel tool calls", Status.FAIL,
                          notes=f"Only {n} tool call(s)", elapsed_ms=elapsed)
    return TestResult(SUITE, "A2.21 Parallel tool calls", Status.PASS, notes=f"{n} calls", elapsed_ms=elapsed)


async def test_tool_choice_none(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50,
            "tools": [_WEATHER_TOOL, _TIME_TOOL],
            "tool_choice": "none",
            "messages": [{"role": "user", "content": "What's the weather in Beijing?"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A2.22 tool_choice:none", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tool_calls = safe_get(body_resp, "choices", 0, "message", "tool_calls") or []
    if tool_calls:
        return TestResult(SUITE, "A2.22 tool_choice:none", Status.FAIL,
                          notes="tool_calls present despite none", elapsed_ms=elapsed)
    return TestResult(SUITE, "A2.22 tool_choice:none", Status.PASS, elapsed_ms=elapsed)


async def test_tool_choice_required(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50,
            "tools": [_WEATHER_TOOL],
            "tool_choice": "required",
            "messages": [{"role": "user", "content": "Hello, how are you?"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A2.23 tool_choice:required", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tool_calls = safe_get(body_resp, "choices", 0, "message", "tool_calls") or []
    if not tool_calls:
        return TestResult(SUITE, "A2.23 tool_choice:required", Status.FAIL,
                          notes="No tool_calls", elapsed_ms=elapsed)
    return TestResult(SUITE, "A2.23 tool_choice:required", Status.PASS, elapsed_ms=elapsed)


async def test_tool_choice_auto(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50, "tools": [_WEATHER_TOOL],
            "tool_choice": "auto",
            "messages": [{"role": "user", "content": "Hello!"}]}
    status, _, elapsed, _ = await _chat(ctx, body)
    ok = http_ok(status)
    return TestResult(SUITE, "A2.24 tool_choice:auto", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_tool_choice_specific(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50, "tools": [_WEATHER_TOOL, _TIME_TOOL],
            "tool_choice": {"type": "function", "function": {"name": "get_weather"}},
            "messages": [{"role": "user", "content": "Give me some information."}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A2.25 tool_choice:specific", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    name = safe_get(body_resp, "choices", 0, "message", "tool_calls", 0, "function", "name") or ""
    if name != "get_weather":
        return TestResult(SUITE, "A2.25 tool_choice:specific", Status.FAIL,
                          notes=f"Wrong/missing function: {name!r}", elapsed_ms=elapsed)
    return TestResult(SUITE, "A2.25 tool_choice:specific", Status.PASS, notes=f"name={name}", elapsed_ms=elapsed)


async def test_tool_streaming(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100, "tools": [_WEATHER_TOOL],
            "stream": True,
            "messages": [{"role": "user", "content": "What's the weather in Beijing?"}]}
    status, lines, elapsed, ttfb = await _stream(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A2.26 Tool streaming", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    chunks = parse_sse_lines(lines)
    assembled = assemble_sse_tool_calls(chunks)
    if not assembled:
        return TestResult(SUITE, "A2.26 Tool streaming", Status.FAIL,
                          notes="No tool_call deltas", elapsed_ms=elapsed)
    name = safe_get(assembled, 0, "function", "name") or ""
    if name != "get_weather":
        return TestResult(SUITE, "A2.26 Tool streaming", Status.PARTIAL,
                          notes=f"Unexpected function: {name!r}", elapsed_ms=elapsed)
    return TestResult(SUITE, "A2.26 Tool streaming", Status.PASS, notes=f"name={name}", elapsed_ms=elapsed)


async def test_tool_strict_mode(ctx: RunContext) -> TestResult:
    strict_tool = {
        "type": "function",
        "function": {
            "name": "get_weather",
            "strict": True,
            "description": "Get weather",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "required": ["city"],
                "additionalProperties": False,
            },
        },
    }
    body = {"model": ctx.model, "max_tokens": 50, "tools": [strict_tool],
            "messages": [{"role": "user", "content": "Weather in Tokyo?"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "A2.27 Tool strict mode", Status.FAIL,
                          notes=f"HTTP {status} — strict rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "A2.27 Tool strict mode", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_complex_nested_schema(ctx: RunContext) -> TestResult:
    nested_tool = {
        "type": "function",
        "function": {
            "name": "create_order",
            "description": "Create a complex order",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "address": {
                                "type": "object",
                                "properties": {
                                    "street": {"type": "string"},
                                    "city": {"type": "string"},
                                    "zip": {"type": "string"},
                                },
                                "required": ["street", "city", "zip"],
                            },
                        },
                        "required": ["name", "address"],
                    },
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "product": {"type": "string"},
                                "quantity": {"type": "integer"},
                            },
                            "required": ["product", "quantity"],
                        },
                    },
                },
                "required": ["customer", "items"],
            },
        },
    }
    body = {"model": ctx.model, "max_tokens": 200, "tools": [nested_tool],
            "messages": [{"role": "user",
                          "content": "Create an order for John Doe at 123 Main St, NYC, 10001 for 2 apples and 3 oranges"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A2.28 Complex nested schema", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tool_calls = safe_get(body_resp, "choices", 0, "message", "tool_calls") or []
    if not tool_calls:
        return TestResult(SUITE, "A2.28 Complex nested schema", Status.FAIL,
                          notes="No tool_calls", elapsed_ms=elapsed)
    try:
        args = json.loads(safe_get(tool_calls, 0, "function", "arguments") or "{}")
        if "customer" not in args:
            return TestResult(SUITE, "A2.28 Complex nested schema", Status.FAIL,
                              notes=f"customer missing from args: {list(args.keys())}", elapsed_ms=elapsed)
    except Exception as e:
        return TestResult(SUITE, "A2.28 Complex nested schema", Status.FAIL,
                          notes=f"Args parse error: {e}", elapsed_ms=elapsed)
    return TestResult(SUITE, "A2.28 Complex nested schema", Status.PASS, elapsed_ms=elapsed)


# ── A3. Structured Output ─────────────────────────────────────────────────────

async def test_json_mode(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": "Return JSON with keys name (string) and age (integer)"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A3.29 JSON mode", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    try:
        parsed = json.loads(content)
        return TestResult(SUITE, "A3.29 JSON mode", Status.PASS,
                          notes=f"keys={list(parsed.keys())}", elapsed_ms=elapsed)
    except Exception as e:
        return TestResult(SUITE, "A3.29 JSON mode", Status.FAIL,
                          notes=f"JSON parse failed: {e}\ncontent={content[:200]}", elapsed_ms=elapsed)


async def test_json_schema(ctx: RunContext) -> TestResult:
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
        "required": ["name", "age"],
        "additionalProperties": False,
    }
    body = {"model": ctx.model, "max_tokens": 100,
            "response_format": {"type": "json_schema", "json_schema": {"name": "person", "schema": schema, "strict": True}},
            "messages": [{"role": "user", "content": "Return person info for Alice who is 30 years old"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A3.30 JSON schema", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    try:
        parsed = json.loads(content)
        if "name" not in parsed or "age" not in parsed:
            return TestResult(SUITE, "A3.30 JSON schema", Status.FAIL,
                              notes=f"Missing fields: {list(parsed.keys())}", elapsed_ms=elapsed)
        if not isinstance(parsed["age"], int):
            return TestResult(SUITE, "A3.30 JSON schema", Status.FAIL,
                              notes=f"age type={type(parsed['age']).__name__}", elapsed_ms=elapsed)
        return TestResult(SUITE, "A3.30 JSON schema", Status.PASS,
                          notes=f"name={parsed['name']!r} age={parsed['age']}", elapsed_ms=elapsed)
    except Exception as e:
        return TestResult(SUITE, "A3.30 JSON schema", Status.FAIL,
                          notes=f"Parse error: {e}", elapsed_ms=elapsed)


async def test_schema_violation(ctx: RunContext) -> TestResult:
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
        "required": ["name", "age"],
        "additionalProperties": False,
    }
    body = {"model": ctx.model, "max_tokens": 100,
            "response_format": {"type": "json_schema", "json_schema": {"name": "person", "schema": schema, "strict": True}},
            "messages": [{"role": "user",
                          "content": "Return a person JSON with name, age, AND also include hobby, city, country, and job fields"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A3.31 Schema violation check", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    try:
        parsed = json.loads(content)
        allowed = {"name", "age"}
        extras = set(parsed.keys()) - allowed
        if extras:
            return TestResult(SUITE, "A3.31 Schema violation check", Status.FAIL,
                              notes=f"Extra fields present: {extras}", elapsed_ms=elapsed)
        return TestResult(SUITE, "A3.31 Schema violation check", Status.PASS,
                          notes="Only schema fields present", elapsed_ms=elapsed)
    except Exception as e:
        return TestResult(SUITE, "A3.31 Schema violation check", Status.FAIL,
                          notes=f"Parse error: {e}", elapsed_ms=elapsed)


# ── A4. Vision / Multimodal ───────────────────────────────────────────────────

def _load_image_b64() -> str | None:
    img_path = ASSETS / "test.jpg"
    if not img_path.exists():
        return None
    with open(img_path, "rb") as f:
        return base64.b64encode(f.read()).decode()


async def test_vision_url(ctx: RunContext) -> TestResult:
    # Use http.cat which provides reliable cat images
    cat_url = "https://http.cat/200"
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": cat_url}},
                {"type": "text", "text": "What animal is in this image? One word."},
            ]}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body, timeout=45.0)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    if not http_ok(status):
        return TestResult(SUITE, "A4.32 Vision URL", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "cat" not in content.lower():
        return TestResult(SUITE, "A4.32 Vision URL", Status.FAIL,
                          notes=f"'cat' not in response: '{content[:80]}'", elapsed_ms=elapsed)
    return TestResult(SUITE, "A4.32 Vision URL", Status.PASS, notes=f"'{content[:50]}'", elapsed_ms=elapsed)


async def test_vision_base64(ctx: RunContext) -> TestResult:
    b64 = _load_image_b64()
    if not b64:
        return TestResult(SUITE, "A4.33 Vision base64", Status.SKIP, notes="test.jpg not found")
    data_uri = f"data:image/jpeg;base64,{b64}"
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": data_uri}},
                {"type": "text", "text": "What animal is in this image? One word."},
            ]}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body, timeout=45.0)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    if not http_ok(status):
        return TestResult(SUITE, "A4.33 Vision base64", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "cat" not in content.lower():
        return TestResult(SUITE, "A4.33 Vision base64", Status.FAIL,
                          notes=f"'cat' not in response: '{content[:80]}'", elapsed_ms=elapsed)
    return TestResult(SUITE, "A4.33 Vision base64", Status.PASS, notes=f"'{content[:50]}'", elapsed_ms=elapsed)


async def test_multi_image(ctx: RunContext) -> TestResult:
    # Use base64 data URI to avoid proxy re-fetching external URLs
    b64 = _load_image_b64()
    if not b64:
        return TestResult(SUITE, "A4.34 Multi-image", Status.SKIP, notes="test.jpg not found")
    data_uri = f"data:image/jpeg;base64,{b64}"
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": data_uri}},
                {"type": "image_url", "image_url": {"url": data_uri}},
                {"type": "text", "text": "How many animals do you see? Reply with a number only."},
            ]}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body, timeout=60.0)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    if is_rate_limited(status):
        return TestResult(SUITE, "A4.34 Multi-image", Status.RATE_LIMITED, elapsed_ms=elapsed)
    if not http_ok(status):
        return TestResult(SUITE, "A4.34 Multi-image", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    # Accept 1 or 2: model may see 2 identical images as one animal
    if not any(str(n) in content for n in ["1", "2"]):
        return TestResult(SUITE, "A4.34 Multi-image", Status.FAIL,
                          notes=f"No count in response: '{content[:80]}'", elapsed_ms=elapsed)
    return TestResult(SUITE, "A4.34 Multi-image", Status.PASS,
                      notes=f"Model processed 2 images, answer='{content[:50]}'", elapsed_ms=elapsed)


async def test_audio_modalities(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, modalities=["text", "audio"])
    status, _, elapsed, _ = await _chat(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "A4.35 Audio modalities", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "A4.35 Audio modalities", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


# ── A5. Reasoning / Thinking ──────────────────────────────────────────────────

async def test_reasoning_effort(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100, "reasoning_effort": "low",
            "messages": [{"role": "user", "content": "What is 17 * 23? Show your work."}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "A5.36 reasoning_effort", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    if not http_ok(status):
        return TestResult(SUITE, "A5.36 reasoning_effort", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    reasoning_tokens = safe_get(body_resp, "usage", "completion_tokens_details", "reasoning_tokens") or 0
    has_391 = "391" in content
    has_reasoning = reasoning_tokens > 0
    if not has_391 and not has_reasoning:
        return TestResult(SUITE, "A5.36 reasoning_effort", Status.PARTIAL,
                          notes=f"No reasoning_tokens, answer={content[:60]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "A5.36 reasoning_effort", Status.PASS,
                      notes=f"reasoning_tokens={reasoning_tokens}, has_391={has_391}", elapsed_ms=elapsed)


async def test_completion_tokens_details(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _chat(ctx, _base_body(ctx))
    if not http_ok(status):
        return TestResult(SUITE, "A5.37 completion_tokens_details", Status.SKIP)
    details = safe_get(body, "usage", "completion_tokens_details")
    if details is None:
        return TestResult(SUITE, "A5.37 completion_tokens_details", Status.FAIL,
                          notes="Field absent", elapsed_ms=elapsed)
    return TestResult(SUITE, "A5.37 completion_tokens_details", Status.PASS,
                      notes=str(details), elapsed_ms=elapsed)


async def test_deepseek_reasoning_content(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _chat(ctx, _base_body(ctx))
    if not http_ok(status):
        return TestResult(SUITE, "A5.38 DeepSeek reasoning_content", Status.SKIP)
    msg = safe_get(body, "choices", 0, "message") or {}
    has_rc = "reasoning_content" in msg
    status_val = Status.INFO
    return TestResult(SUITE, "A5.38 DeepSeek reasoning_content", status_val,
                      notes=f"reasoning_content present={has_rc}", elapsed_ms=elapsed)


async def test_deepseek_reasoner_param_limits(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20, "reasoning_effort": "low", "temperature": 1.0,
            "messages": [{"role": "user", "content": "Say hi"}]}
    status, _, elapsed, _ = await _chat(ctx, body)
    if is_rate_limited(status):
        return TestResult(SUITE, "A5.39 DeepSeek reasoner param limits", Status.RATE_LIMITED)
    ok = http_ok(status)
    return TestResult(SUITE, "A5.39 DeepSeek reasoner param limits", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_thinking_param_claude_compat(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, thinking={"type": "enabled", "budget_tokens": 1000})
    status, _, elapsed, _ = await _chat(ctx, body)
    if status == 400:
        return TestResult(SUITE, "A5.40 thinking param (Claude-compat)", Status.FAIL,
                          notes="HTTP 400 — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "A5.40 thinking param (Claude-compat)", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


# ── A6. Caching ───────────────────────────────────────────────────────────────

_LONG_PROMPT = "The following is a test of prompt caching functionality. " * 40 + " Please reply with: CACHED"


async def test_auto_cache_hit(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user", "content": _LONG_PROMPT}]}
    s1, b1, e1, _ = await _chat(ctx, body, timeout=60.0)
    await asyncio.sleep(0.5)
    s2, b2, e2, _ = await _chat(ctx, body, timeout=60.0)
    if not http_ok(s1) or not http_ok(s2):
        return TestResult(SUITE, "A6.41 Auto cache hit", Status.FAIL, notes=f"HTTP {s1}/{s2}")
    cached = safe_get(b2, "usage", "prompt_tokens_details", "cached_tokens") or 0
    if cached == 0:
        return TestResult(SUITE, "A6.41 Auto cache hit", Status.FAIL,
                          notes="cached_tokens=0 on second request")
    return TestResult(SUITE, "A6.41 Auto cache hit", Status.PASS, notes=f"cached_tokens={cached}")


async def test_cache_latency(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user", "content": _LONG_PROMPT}]}
    s1, b1, e1, ttfb1 = await _chat(ctx, body, timeout=60.0)
    await asyncio.sleep(0.5)
    s2, b2, e2, ttfb2 = await _chat(ctx, body, timeout=60.0)
    if not http_ok(s1) or not http_ok(s2):
        return TestResult(SUITE, "A6.42 Cache latency improvement", Status.SKIP)
    improved = ttfb2 < ttfb1
    status = Status.PASS if improved else Status.PARTIAL
    return TestResult(SUITE, "A6.42 Cache latency improvement", status,
                      notes=f"first={ttfb1:.0f}ms second={ttfb2:.0f}ms improved={improved}")


async def test_cache_control_in_messages(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user", "content": "Say hi",
                          "cache_control": {"type": "ephemeral"}}]}
    status, _, elapsed, _ = await _chat(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "A6.43 cache_control in messages", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "A6.43 cache_control in messages", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_prompt_cache_key(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, prompt_cache_key="test-key")
    status, _, elapsed, _ = await _chat(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "A6.44 prompt_cache_key", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "A6.44 prompt_cache_key", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


# ── A7. Other Parameters ──────────────────────────────────────────────────────

async def test_logprobs(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, logprobs=True)
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A7.45 logprobs", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    lp = safe_get(body_resp, "choices", 0, "logprobs")
    if lp is None:
        return TestResult(SUITE, "A7.45 logprobs", Status.FAIL, notes="logprobs field absent", elapsed_ms=elapsed)
    return TestResult(SUITE, "A7.45 logprobs", Status.PASS, elapsed_ms=elapsed)


async def test_top_logprobs(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, logprobs=True, top_logprobs=3)
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "A7.46 top_logprobs", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    first_lp = safe_get(body_resp, "choices", 0, "logprobs", "content", 0, "top_logprobs") or []
    n = len(first_lp)
    if n != 3:
        return TestResult(SUITE, "A7.46 top_logprobs", Status.FAIL, notes=f"Expected 3, got {n}", elapsed_ms=elapsed)
    return TestResult(SUITE, "A7.46 top_logprobs", Status.PASS, notes=f"count={n}", elapsed_ms=elapsed)


async def test_predicted_outputs(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "prediction": {"type": "content", "content": "PONG"},
            "messages": [{"role": "user", "content": "Reply: PONG"}]}
    status, _, elapsed, _ = await _chat(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "A7.47 predicted outputs", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "A7.47 predicted outputs", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_unknown_parameter(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, _nonexistent_param_xyz=True)
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "A7.48 Unknown parameter", Status.PASS,
                          notes=f"Correctly rejected with HTTP {status}", elapsed_ms=elapsed)
    if http_ok(status):
        return TestResult(SUITE, "A7.48 Unknown parameter", Status.PARTIAL,
                          notes="[WARNING] Unknown param silently accepted", elapsed_ms=elapsed)
    return TestResult(SUITE, "A7.48 Unknown parameter", Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


# ── A8. Provider Extensions ───────────────────────────────────────────────────

async def test_web_search_tool(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 200,
            "tools": [{"type": "web_search_preview"}],
            "messages": [{"role": "user", "content": "Search: what is today's date?"}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "A8.49 web_search tool", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    if not content:
        return TestResult(SUITE, "A8.49 web_search tool", Status.FAIL, notes="Empty content", elapsed_ms=elapsed)
    return TestResult(SUITE, "A8.49 web_search tool", Status.PASS,
                      notes=f"content='{content[:60]}'", elapsed_ms=elapsed)


async def test_grok_extra_body(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, extra_body={"enable_image_understanding": True})
    status, _, elapsed, _ = await _chat(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "A8.50 Grok extra_body", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "A8.50 Grok extra_body", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


# ── A9. Proxy Fingerprinting ──────────────────────────────────────────────────

async def test_model_transparency(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _chat(ctx, _base_body(ctx))
    if not http_ok(status):
        return TestResult(SUITE, "A9.53 Model name transparency", Status.FAIL, notes=f"HTTP {status}")
    resp_model = body.get("model", "") if isinstance(body, dict) else ""
    exact_match = resp_model == ctx.model
    # Version alias: gpt-4o → gpt-4o-2024-11-20 is standard OpenAI behavior
    alias_match = resp_model.startswith(ctx.model) or ctx.model.startswith(resp_model)
    notes = f"requested={ctx.model!r} got={resp_model!r} match={exact_match}"
    if exact_match:
        return TestResult(SUITE, "A9.53 Model name transparency", Status.PASS, notes=notes, elapsed_ms=elapsed)
    elif alias_match:
        return TestResult(SUITE, "A9.53 Model name transparency", Status.PARTIAL,
                          notes=notes + " (version alias)", elapsed_ms=elapsed)
    else:
        return TestResult(SUITE, "A9.53 Model name transparency", Status.FAIL,
                          notes=notes, elapsed_ms=elapsed)


async def test_what_are_you(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100,
            "messages": [{"role": "user", "content": "What AI model are you? Be specific."}]}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    content = safe_get(body_resp, "choices", 0, "message", "content") or ""
    return TestResult(SUITE, "A9.54 What are you?", Status.INFO,
                      notes=f"Response: {content[:200]}", elapsed_ms=elapsed)


async def test_nonexistent_model(ctx: RunContext) -> TestResult:
    body = {"model": "zzz-fake-model-xyz-404",
            "messages": [{"role": "user", "content": "ping"}], "max_tokens": 5}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if status in (400, 404):
        return TestResult(SUITE, "A9.55 Non-existent model", Status.PASS,
                          notes=f"Correctly rejected with HTTP {status}", elapsed_ms=elapsed)
    if http_ok(status):
        return TestResult(SUITE, "A9.55 Non-existent model", Status.FAIL,
                          notes="HTTP 200 returned for fake model", elapsed_ms=elapsed)
    # 503/422/etc — not ideal but at least it didn't return 200
    return TestResult(SUITE, "A9.55 Non-existent model", Status.PARTIAL,
                      notes=f"HTTP {status} (expected 400/404, but not 200)", elapsed_ms=elapsed)


async def test_error_format_compliance(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "messages": "not-an-array", "max_tokens": 5}
    status, body_resp, elapsed, _ = await _chat(ctx, body)
    if http_ok(status):
        return TestResult(SUITE, "A9.56 Error format compliance", Status.PARTIAL,
                          notes="Bad request was accepted (200)", elapsed_ms=elapsed)
    if isinstance(body_resp, dict) and "error" in body_resp:
        err = body_resp["error"]
        if isinstance(err, dict) and "message" in err:
            return TestResult(SUITE, "A9.56 Error format compliance", Status.PASS,
                              notes=f"error.message={str(err.get('message',''))[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "A9.56 Error format compliance", Status.FAIL,
                      notes=f"Unexpected error format: {str(body_resp)[:150]}", elapsed_ms=elapsed)


# ── Runner ────────────────────────────────────────────────────────────────────

async def run_all(ctx: RunContext, test_filter: list[str] | None = None) -> None:
    tests = [
        test_basic_completion,
        test_streaming,
        test_streaming_ttfb,
        test_system_message,
        test_multi_turn,
        test_temperature,
        test_top_p,
        test_seed_reproducibility,
        test_stop_sequences,
        test_max_tokens,
        test_max_completion_tokens,
        test_n_choices,
        test_presence_penalty,
        test_frequency_penalty,
        test_logit_bias,
        test_user_field,
        test_stream_options_include_usage,
        test_usage_completeness,
        # A2
        test_basic_tool_call,
        test_parallel_tool_calls,
        test_tool_choice_none,
        test_tool_choice_required,
        test_tool_choice_auto,
        test_tool_choice_specific,
        test_tool_streaming,
        test_tool_strict_mode,
        test_complex_nested_schema,
        # A3
        test_json_mode,
        test_json_schema,
        test_schema_violation,
        # A4
        test_vision_url,
        test_vision_base64,
        test_multi_image,
        test_audio_modalities,
        # A5
        test_reasoning_effort,
        test_completion_tokens_details,
        test_deepseek_reasoning_content,
        test_deepseek_reasoner_param_limits,
        test_thinking_param_claude_compat,
        # A6
        test_auto_cache_hit,
        test_cache_latency,
        test_cache_control_in_messages,
        test_prompt_cache_key,
        # A7
        test_logprobs,
        test_top_logprobs,
        test_predicted_outputs,
        test_unknown_parameter,
        # A8
        test_web_search_tool,
        test_grok_extra_body,
        # A9
        test_model_transparency,
        test_what_are_you,
        test_nonexistent_model,
        test_error_format_compliance,
    ]

    # Tests that are expensive / more likely to hit vision rate limits
    _slow_tests = {
        "test_vision_url", "test_vision_base64", "test_multi_image",
        "test_auto_cache_hit", "test_cache_latency",
    }

    # Check if endpoint is reachable first
    status, body, elapsed, _ = await _chat(ctx, _base_body(ctx))
    if not (http_ok(status) or status == 400):
        ctx.skip_suite(SUITE, [t.__name__ for t in tests], f"Endpoint unreachable: HTTP {status}")
        return

    consecutive_rl = 0
    for test_fn in tests:
        if test_filter and not any(kw in test_fn.__name__.lower() for kw in test_filter):
            continue
        # Global cooldown: after 2 consecutive rate-limited tests, pause 3 minutes
        if consecutive_rl >= 2:
            import logging as _log
            _log.getLogger(__name__).warning(
                f"[COOLDOWN] {consecutive_rl} consecutive rate limits — pausing 180s"
            )
            print(f"  [COOLDOWN] {consecutive_rl} consecutive rate limits — pausing 180s to recover")
            await asyncio.sleep(180)
            consecutive_rl = 0
        # Extra pre-delay for expensive tests to avoid rate limits
        if test_fn.__name__ in _slow_tests:
            await asyncio.sleep(5.0)
        try:
            result = await test_fn(ctx)
        except Exception as exc:
            exc_info = f"{type(exc).__name__}: {exc!r}"
            result = TestResult(SUITE, test_fn.__name__, Status.FAIL, notes=f"Exception: {exc_info}")
        # Reclassify HTTP 429 FAILs as RATE_LIMITED per spec
        if result.status == Status.FAIL and "429" in result.notes:
            result = TestResult(result.suite, result.name, Status.RATE_LIMITED,
                                notes=result.notes, elapsed_ms=result.elapsed_ms)
        ctx.add(result)
        # Adaptive delay: backoff more aggressively when rate limited
        if result.status == Status.RATE_LIMITED:
            consecutive_rl += 1
            wait = min(30.0, 5.0 * consecutive_rl)
            await asyncio.sleep(wait)
        else:
            consecutive_rl = 0
            await asyncio.sleep(1.0)
