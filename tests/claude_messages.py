"""
Test suite C: /v1/messages (Claude API) — 34 tests.
"""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

from tests.base import (
    RunContext, TestResult, Status,
    post_json, post_json_stream,
    safe_get, is_rate_limited, http_ok,
)

SUITE = "C /v1/messages"
PATH = "/v1/messages"

ASSETS = Path(__file__).parent.parent / "assets"

_WEATHER_TOOL = {
    "name": "get_weather",
    "description": "Get weather for a city",
    "input_schema": {
        "type": "object",
        "properties": {"city": {"type": "string"}},
        "required": ["city"],
    },
}

_TIME_TOOL = {
    "name": "get_time",
    "description": "Get current time for a timezone",
    "input_schema": {
        "type": "object",
        "properties": {"timezone": {"type": "string"}},
        "required": ["timezone"],
    },
}


def _base_body(ctx: RunContext, **kwargs) -> dict:
    b = {"model": ctx.model,
         "messages": [{"role": "user", "content": "Reply with exactly: PONG"}],
         "max_tokens": 20}
    b.update(kwargs)
    return b


async def _msg(ctx: RunContext, body: dict, timeout: float = 30.0, use_x: bool = False):
    return await post_json(ctx, PATH, body, use_x_api_key=use_x, timeout=timeout)


async def _stream(ctx: RunContext, body: dict, timeout: float = 60.0, use_x: bool = False):
    return await post_json_stream(ctx, PATH, body, use_x_api_key=use_x, timeout=timeout)


def _get_text(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    content = body.get("content", [])
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                return block.get("text", "")
    if isinstance(content, str):
        return content
    return ""


def _get_tool_use_block(body: Any) -> dict | None:
    if not isinstance(body, dict):
        return None
    for block in body.get("content", []):
        if isinstance(block, dict) and block.get("type") == "tool_use":
            return block
    return None


def _get_all_tool_use_blocks(body: Any) -> list[dict]:
    if not isinstance(body, dict):
        return []
    return [b for b in body.get("content", []) if isinstance(b, dict) and b.get("type") == "tool_use"]


# ── C1. Basic ─────────────────────────────────────────────────────────────────

async def test_basic_messages(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _msg(ctx, _base_body(ctx))
    if is_rate_limited(status):
        return TestResult(SUITE, "C1.1 Basic messages", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "C1.1 Basic messages", Status.FAIL,
                          notes=f"HTTP {status} body={str(body)[:200]}", elapsed_ms=elapsed)
    text = _get_text(body)
    stop = body.get("stop_reason") if isinstance(body, dict) else None
    usage = body.get("usage", {}) if isinstance(body, dict) else {}
    if "pong" not in text.lower():
        return TestResult(SUITE, "C1.1 Basic messages", Status.FAIL,
                          notes=f"'pong' not in response: {text[:100]}", elapsed_ms=elapsed)
    if not stop:
        return TestResult(SUITE, "C1.1 Basic messages", Status.PARTIAL,
                          notes="stop_reason missing", elapsed_ms=elapsed)
    if not usage.get("input_tokens") or not usage.get("output_tokens"):
        return TestResult(SUITE, "C1.1 Basic messages", Status.PARTIAL,
                          notes=f"usage incomplete: {usage}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C1.1 Basic messages", Status.PASS,
                      notes=f"text='{text[:50]}' stop={stop}", elapsed_ms=elapsed)


async def test_streaming(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, stream=True)
    status, lines, elapsed, ttfb = await _stream(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "C1.2 Streaming", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)

    event_types = set()
    for line in lines:
        if line.startswith("event: "):
            event_types.add(line[7:].strip())

    required = {"message_start", "content_block_start", "content_block_delta",
                "content_block_stop", "message_delta", "message_stop"}
    missing = required - event_types
    if missing:
        return TestResult(SUITE, "C1.2 Streaming", Status.PARTIAL,
                          notes=f"Missing event types: {missing}, got: {event_types}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C1.2 Streaming", Status.PASS,
                      notes=f"All 6 event types present, TTFB={ttfb:.0f}ms", elapsed_ms=elapsed, ttfb_ms=ttfb)


async def test_system_string(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, system="Only say BEEP")
    status, body_resp, elapsed, _ = await _msg(ctx, body)
    text = _get_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "C1.3 System (string)", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "beep" not in text.lower():
        return TestResult(SUITE, "C1.3 System (string)", Status.FAIL,
                          notes=f"System not followed: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C1.3 System (string)", Status.PASS, notes=f"'{text[:50]}'", elapsed_ms=elapsed)


async def test_system_array(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, system=[{"type": "text", "text": "Only say BEEP"}])
    status, body_resp, elapsed, _ = await _msg(ctx, body)
    text = _get_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "C1.4 System (array)", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "beep" not in text.lower():
        return TestResult(SUITE, "C1.4 System (array)", Status.FAIL,
                          notes=f"System not followed: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C1.4 System (array)", Status.PASS, notes=f"'{text[:50]}'", elapsed_ms=elapsed)


async def test_multi_turn(ctx: RunContext) -> TestResult:
    messages = [
        {"role": "user", "content": "My favorite color combination is CRIMSON-AZURE."},
        {"role": "assistant", "content": "Got it, CRIMSON-AZURE is your favorite color combination."},
        {"role": "user", "content": "What is my favorite color combination?"},
    ]
    status, body, elapsed, _ = await _msg(ctx, {"model": ctx.model, "messages": messages, "max_tokens": 30})
    text = _get_text(body)
    if not http_ok(status):
        return TestResult(SUITE, "C1.5 Multi-turn", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "crimson-azure" not in text.lower() and "crimson" not in text.lower():
        return TestResult(SUITE, "C1.5 Multi-turn", Status.FAIL,
                          notes=f"Color not recalled: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C1.5 Multi-turn", Status.PASS, notes=f"'{text[:60]}'", elapsed_ms=elapsed)


async def test_stop_sequences(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50, "stop_sequences": ["STOP"],
            "messages": [{"role": "user", "content": "Begin your reply with the word STOP immediately"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=45.0)
    if not http_ok(status):
        return TestResult(SUITE, "C1.6 Stop sequences", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = _get_text(body_resp)
    stop_reason = safe_get(body_resp, "stop_reason") or ""
    # stop_reason should be "stop_sequence" and STOP should not appear in output
    if "STOP" in text:
        return TestResult(SUITE, "C1.6 Stop sequences", Status.FAIL,
                          notes=f"STOP appeared: {text[:80]}", elapsed_ms=elapsed)
    if stop_reason == "stop_sequence":
        return TestResult(SUITE, "C1.6 Stop sequences", Status.PASS,
                          notes=f"stop_reason=stop_sequence text='{text[:40]}'", elapsed_ms=elapsed)
    return TestResult(SUITE, "C1.6 Stop sequences", Status.PASS,
                      notes=f"stop_reason={stop_reason!r} text='{text[:40]}'", elapsed_ms=elapsed)


async def test_max_tokens(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 5,
            "messages": [{"role": "user", "content": "Count from 1 to 100"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "C1.7 Max tokens", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    output_tokens = safe_get(body_resp, "usage", "output_tokens") or 0
    stop_reason = body_resp.get("stop_reason") if isinstance(body_resp, dict) else ""
    if output_tokens > 5 and output_tokens != 0:
        return TestResult(SUITE, "C1.7 Max tokens", Status.FAIL,
                          notes=f"output_tokens={output_tokens} > 5", elapsed_ms=elapsed)
    return TestResult(SUITE, "C1.7 Max tokens", Status.PASS,
                      notes=f"output_tokens={output_tokens} stop={stop_reason}", elapsed_ms=elapsed)


async def test_usage_fields(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _msg(ctx, _base_body(ctx))
    if not http_ok(status):
        return TestResult(SUITE, "C1.8 usage fields", Status.SKIP)
    usage = body.get("usage", {}) if isinstance(body, dict) else {}
    missing = [k for k in ("input_tokens", "output_tokens") if not usage.get(k)]
    if missing:
        return TestResult(SUITE, "C1.8 usage fields", Status.FAIL,
                          notes=f"Missing: {missing}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C1.8 usage fields", Status.PASS, notes=str(usage), elapsed_ms=elapsed)


# ── C2. Tool Use ──────────────────────────────────────────────────────────────

async def test_basic_tool_use(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100,
            "tools": [_WEATHER_TOOL],
            "messages": [{"role": "user", "content": "What's the weather in Beijing?"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "C2.9 Basic tool use", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tool_block = _get_tool_use_block(body_resp)
    if not tool_block:
        return TestResult(SUITE, "C2.9 Basic tool use", Status.FAIL,
                          notes="No tool_use block", elapsed_ms=elapsed)
    if tool_block.get("name") != "get_weather":
        return TestResult(SUITE, "C2.9 Basic tool use", Status.FAIL,
                          notes=f"Wrong tool: {tool_block.get('name')}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C2.9 Basic tool use", Status.PASS,
                      notes=f"name={tool_block.get('name')}", elapsed_ms=elapsed)


async def test_tool_choice_auto(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50, "tools": [_WEATHER_TOOL],
            "tool_choice": {"type": "auto"},
            "messages": [{"role": "user", "content": "Hello!"}]}
    status, _, elapsed, _ = await _msg(ctx, body)
    ok = http_ok(status)
    return TestResult(SUITE, "C2.10 tool_choice:auto", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_tool_choice_any(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100, "tools": [_WEATHER_TOOL],
            "tool_choice": {"type": "any"},
            "messages": [{"role": "user", "content": "Hello, how are you?"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "C2.11 tool_choice:any", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tool = _get_tool_use_block(body_resp)
    if not tool:
        return TestResult(SUITE, "C2.11 tool_choice:any", Status.FAIL, notes="No tool called", elapsed_ms=elapsed)
    return TestResult(SUITE, "C2.11 tool_choice:any", Status.PASS,
                      notes=f"tool={tool.get('name')}", elapsed_ms=elapsed)


async def test_tool_choice_specific(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100, "tools": [_WEATHER_TOOL, _TIME_TOOL],
            "tool_choice": {"type": "tool", "name": "get_weather"},
            "messages": [{"role": "user", "content": "Give me information"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "C2.12 tool_choice:specific", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tool = _get_tool_use_block(body_resp)
    name = tool.get("name") if tool else None
    if name != "get_weather":
        return TestResult(SUITE, "C2.12 tool_choice:specific", Status.FAIL,
                          notes=f"Wrong tool: {name!r}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C2.12 tool_choice:specific", Status.PASS,
                      notes=f"name={name}", elapsed_ms=elapsed)


async def test_parallel_tool_calls(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 200,
            "tools": [_WEATHER_TOOL, _TIME_TOOL],
            "messages": [{"role": "user",
                          "content": "What's the weather in Beijing and the current time in Tokyo?"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "C2.13 Parallel tool calls", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    tools = _get_all_tool_use_blocks(body_resp)
    n = len(tools)
    if n < 2:
        return TestResult(SUITE, "C2.13 Parallel tool calls", Status.FAIL,
                          notes=f"Only {n} tool call(s)", elapsed_ms=elapsed)
    return TestResult(SUITE, "C2.13 Parallel tool calls", Status.PASS, notes=f"{n} tools", elapsed_ms=elapsed)


async def test_tool_streaming(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 100, "tools": [_WEATHER_TOOL],
            "stream": True,
            "messages": [{"role": "user", "content": "What's the weather in Beijing?"}]}
    status, lines, elapsed, ttfb = await _stream(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "C2.14 Tool streaming", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    # Look for tool_use content in data lines
    tool_found = False
    for line in lines:
        if line.startswith("data: ") and "tool_use" in line:
            tool_found = True
            break
    if not tool_found:
        return TestResult(SUITE, "C2.14 Tool streaming", Status.PARTIAL,
                          notes="tool_use not found in stream", elapsed_ms=elapsed)
    return TestResult(SUITE, "C2.14 Tool streaming", Status.PASS, elapsed_ms=elapsed)


async def test_tool_strict_mode(ctx: RunContext) -> TestResult:
    strict_tool = {
        "name": "get_weather",
        "description": "Get weather",
        "input_schema": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
        "strict": True,
    }
    body = {"model": ctx.model, "max_tokens": 50, "tools": [strict_tool],
            "messages": [{"role": "user", "content": "Weather in Tokyo?"}]}
    status, _, elapsed, _ = await _msg(ctx, body)
    if status in (400, 422):
        # Claude doesn't have a "strict" tool field natively — rejection is expected
        return TestResult(SUITE, "C2.15 Tool strict mode", Status.PARTIAL,
                          notes=f"HTTP {status} — strict field not supported (expected)", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "C2.15 Tool strict mode", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


# ── C3. Cache Control ─────────────────────────────────────────────────────────

_LONG_SYSTEM = "You are a helpful assistant with extensive knowledge. " * 50


async def test_system_cache_write(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "system": [{"type": "text", "text": _LONG_SYSTEM,
                        "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": "Say hi"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "C3.16 System cache write", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    created = safe_get(body_resp, "usage", "cache_creation_input_tokens") or 0
    if created == 0:
        return TestResult(SUITE, "C3.16 System cache write", Status.FAIL,
                          notes="cache_creation_input_tokens=0", elapsed_ms=elapsed)
    return TestResult(SUITE, "C3.16 System cache write", Status.PASS,
                      notes=f"cache_creation_input_tokens={created}", elapsed_ms=elapsed)


async def test_cache_hit(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "system": [{"type": "text", "text": _LONG_SYSTEM,
                        "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": "Say hi"}]}
    await _msg(ctx, body, timeout=60.0)
    await asyncio.sleep(0.5)
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "C3.17 Cache hit", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    read = safe_get(body_resp, "usage", "cache_read_input_tokens") or 0
    if read == 0:
        return TestResult(SUITE, "C3.17 Cache hit", Status.FAIL,
                          notes="cache_read_input_tokens=0", elapsed_ms=elapsed)
    return TestResult(SUITE, "C3.17 Cache hit", Status.PASS,
                      notes=f"cache_read_input_tokens={read}", elapsed_ms=elapsed)


async def test_user_message_cache(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user",
                          "content": [{"type": "text", "text": "Say hi",
                                       "cache_control": {"type": "ephemeral"}}]}]}
    status, _, elapsed, _ = await _msg(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "C3.18 User message cache", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "C3.18 User message cache", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_tool_result_cache(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 50,
            "tools": [_WEATHER_TOOL],
            "messages": [
                {"role": "user", "content": "Weather in Beijing?"},
                {"role": "assistant", "content": [
                    {"type": "tool_use", "id": "tool_1", "name": "get_weather",
                     "input": {"city": "Beijing"}}
                ]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "tool_1",
                     "content": "Sunny, 25°C",
                     "cache_control": {"type": "ephemeral"}}
                ]},
            ]}
    status, _, elapsed, _ = await _msg(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "C3.19 Tool result cache", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "C3.19 Tool result cache", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_extended_ttl(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20,
            "system": [{"type": "text", "text": _LONG_SYSTEM,
                        "cache_control": {"type": "ephemeral", "ttl": "1h"}}],
            "messages": [{"role": "user", "content": "Say hi"}]}
    status, _, elapsed, _ = await _msg(ctx, body)
    if status == 400:
        return TestResult(SUITE, "C3.20 Extended TTL", Status.FAIL,
                          notes="HTTP 400 — ttl param rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "C3.20 Extended TTL", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_cache_in_streaming(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 20, "stream": True,
            "system": [{"type": "text", "text": _LONG_SYSTEM,
                        "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": "Say hi"}]}
    status, lines, elapsed, _ = await _stream(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "C3.21 Cache in streaming", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    cache_in_stream = any(
        "cache_creation_input_tokens" in l or "cache_read_input_tokens" in l
        for l in lines
    )
    if not cache_in_stream:
        return TestResult(SUITE, "C3.21 Cache in streaming", Status.FAIL,
                          notes="Cache fields not in stream", elapsed_ms=elapsed)
    return TestResult(SUITE, "C3.21 Cache in streaming", Status.PASS, elapsed_ms=elapsed)


# ── C4. Vision / Multimodal ───────────────────────────────────────────────────

def _load_image_b64() -> str | None:
    p = ASSETS / "test.jpg"
    if not p.exists():
        return None
    return base64.b64encode(p.read_bytes()).decode()


def _load_pdf_b64() -> str | None:
    p = ASSETS / "test.pdf"
    if not p.exists():
        return None
    return base64.b64encode(p.read_bytes()).decode()


async def test_vision_base64(ctx: RunContext) -> TestResult:
    b64 = _load_image_b64()
    if not b64:
        return TestResult(SUITE, "C4.22 Vision (base64)", Status.SKIP, notes="test.jpg not found")
    body = {"model": ctx.model, "max_tokens": 30,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                {"type": "text", "text": "What animal is in this image? One word."},
            ]}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=45.0)
    text = _get_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "C4.22 Vision (base64)", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "cat" not in text.lower():
        return TestResult(SUITE, "C4.22 Vision (base64)", Status.FAIL,
                          notes=f"'cat' not in response: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C4.22 Vision (base64)", Status.PASS, notes=f"'{text[:50]}'", elapsed_ms=elapsed)


async def test_vision_url(ctx: RunContext) -> TestResult:
    cat_url = "https://upload.wikimedia.org/wikipedia/commons/thumb/3/3a/Cat03.jpg/320px-Cat03.jpg"
    body = {"model": ctx.model, "max_tokens": 30,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "url", "url": cat_url}},
                {"type": "text", "text": "What animal is in this image? One word."},
            ]}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=45.0)
    text = _get_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "C4.23 Vision (URL)", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "cat" not in text.lower():
        return TestResult(SUITE, "C4.23 Vision (URL)", Status.FAIL,
                          notes=f"'cat' not in response: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C4.23 Vision (URL)", Status.PASS, notes=f"'{text[:50]}'", elapsed_ms=elapsed)


async def test_multi_image(ctx: RunContext) -> TestResult:
    b64 = _load_image_b64()
    if not b64:
        return TestResult(SUITE, "C4.24 Multi-image", Status.SKIP, notes="test.jpg not found")
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                {"type": "text", "text": "How many animals do you see? Reply with a number only."},
            ]}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=60.0)
    text = _get_text(body_resp)
    if is_rate_limited(status):
        return TestResult(SUITE, "C4.24 Multi-image", Status.RATE_LIMITED, elapsed_ms=elapsed)
    if not http_ok(status):
        return TestResult(SUITE, "C4.24 Multi-image", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if not any(str(n) in text for n in ["1", "2"]):
        return TestResult(SUITE, "C4.24 Multi-image", Status.FAIL,
                          notes=f"No count in response: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C4.24 Multi-image", Status.PASS,
                      notes=f"Model processed 2 images, answer='{text[:50]}'", elapsed_ms=elapsed)


async def test_pdf_document(ctx: RunContext) -> TestResult:
    b64 = _load_pdf_b64()
    if not b64:
        return TestResult(SUITE, "C4.25 PDF/Document block", Status.SKIP, notes="test.pdf not found")
    body = {"model": ctx.model, "max_tokens": 100,
            "messages": [{"role": "user", "content": [
                {"type": "document",
                 "source": {"type": "base64", "media_type": "application/pdf", "data": b64}},
                {"type": "text", "text": "What is the title or main topic of this document?"},
            ]}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=60.0)
    text = _get_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "C4.25 PDF/Document block", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    if not text.strip():
        return TestResult(SUITE, "C4.25 PDF/Document block", Status.FAIL,
                          notes="Empty response", elapsed_ms=elapsed)
    return TestResult(SUITE, "C4.25 PDF/Document block", Status.PASS,
                      notes=f"'{text[:100]}'", elapsed_ms=elapsed)


async def test_files_api_file_id(ctx: RunContext) -> TestResult:
    b64 = _load_image_b64()
    if not b64:
        return TestResult(SUITE, "C4.26 Files API (file_id)", Status.SKIP, notes="test.jpg not found")
    # Upload
    from tests.base import post_multipart
    import io
    img_bytes = base64.b64decode(b64)
    s_up, b_up, _ = await post_multipart(
        ctx, "/v1/files",
        files={"file": ("test.jpg", img_bytes, "image/jpeg")},
        data={"purpose": "vision"},
    )
    if not http_ok(s_up):
        return TestResult(SUITE, "C4.26 Files API (file_id)", Status.FAIL,
                          notes=f"Upload HTTP {s_up}", elapsed_ms=0)
    file_id = (b_up.get("id") if isinstance(b_up, dict) else None)
    if not file_id:
        return TestResult(SUITE, "C4.26 Files API (file_id)", Status.FAIL,
                          notes="No file_id returned")
    body = {"model": ctx.model, "max_tokens": 20,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "file", "file_id": file_id}},
                {"type": "text", "text": "What animal? One word."},
            ]}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=45.0)
    text = _get_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "C4.26 Files API (file_id)", Status.FAIL,
                          notes=f"Inference HTTP {status}", elapsed_ms=elapsed)
    if "cat" not in text.lower():
        return TestResult(SUITE, "C4.26 Files API (file_id)", Status.FAIL,
                          notes=f"'cat' not in response: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C4.26 Files API (file_id)", Status.PASS,
                      notes=f"'{text[:50]}'", elapsed_ms=elapsed)


# ── C5. Extended Thinking ─────────────────────────────────────────────────────

async def test_thinking_effort_low(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 1200,
            "thinking": {"type": "enabled", "budget_tokens": 1024},
            "messages": [{"role": "user", "content": "What is 17*23?"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "C5.27 thinking effort:low", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    content_blocks = body_resp.get("content", []) if isinstance(body_resp, dict) else []
    has_thinking = any(
        isinstance(b, dict) and b.get("type") == "thinking"
        for b in content_blocks
    )
    if not has_thinking:
        return TestResult(SUITE, "C5.27 thinking effort:low", Status.FAIL,
                          notes="No thinking block in response", elapsed_ms=elapsed)
    return TestResult(SUITE, "C5.27 thinking effort:low", Status.PASS, elapsed_ms=elapsed)


async def test_thinking_budget_tokens(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 1100,
            "thinking": {"type": "enabled", "budget_tokens": 1024},
            "messages": [{"role": "user", "content": "What is 17*23?"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "C5.28 budget_tokens (legacy)", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    content_blocks = body_resp.get("content", []) if isinstance(body_resp, dict) else []
    has_thinking = any(
        isinstance(b, dict) and b.get("type") == "thinking"
        for b in content_blocks
    )
    return TestResult(SUITE, "C5.28 budget_tokens (legacy)",
                      Status.PASS if has_thinking else Status.PARTIAL,
                      notes=f"thinking_block={has_thinking}", elapsed_ms=elapsed)


async def test_thinking_block_format(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 1200,
            "thinking": {"type": "enabled", "budget_tokens": 1024},
            "messages": [{"role": "user", "content": "What is 17*23?"}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "C5.29 Thinking block format", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    content_blocks = body_resp.get("content", []) if isinstance(body_resp, dict) else []
    for b in content_blocks:
        if isinstance(b, dict) and b.get("type") == "thinking":
            if "thinking" not in b:
                return TestResult(SUITE, "C5.29 Thinking block format", Status.FAIL,
                                  notes="thinking text field absent", elapsed_ms=elapsed)
            return TestResult(SUITE, "C5.29 Thinking block format", Status.PASS, elapsed_ms=elapsed)
    return TestResult(SUITE, "C5.29 Thinking block format", Status.FAIL,
                      notes="No thinking block", elapsed_ms=elapsed)


async def test_thinking_plus_tools(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_tokens": 1200,
            "thinking": {"type": "enabled", "budget_tokens": 1024},
            "tools": [_WEATHER_TOOL],
            "messages": [{"role": "user", "content": "Think carefully, then get the weather for Beijing."}]}
    status, body_resp, elapsed, _ = await _msg(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "C5.30 Thinking + tools", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    content_blocks = body_resp.get("content", []) if isinstance(body_resp, dict) else []
    has_thinking = any(isinstance(b, dict) and b.get("type") == "thinking" for b in content_blocks)
    has_tool = any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content_blocks)
    if has_thinking and has_tool:
        return TestResult(SUITE, "C5.30 Thinking + tools", Status.PASS, elapsed_ms=elapsed)
    if has_thinking or has_tool:
        return TestResult(SUITE, "C5.30 Thinking + tools", Status.PARTIAL,
                          notes=f"thinking={has_thinking} tool={has_tool}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C5.30 Thinking + tools", Status.FAIL,
                      notes="Neither thinking nor tool_use block", elapsed_ms=elapsed)


# ── C6. Advanced Endpoints ────────────────────────────────────────────────────

async def test_count_tokens(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model,
            "messages": [{"role": "user", "content": "Hello"}]}
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/messages/count_tokens", body)
    if status == 404:
        return TestResult(SUITE, "C6.31 count_tokens", Status.FAIL,
                          notes="HTTP 404 — endpoint not found", elapsed_ms=elapsed)
    if not http_ok(status):
        return TestResult(SUITE, "C6.31 count_tokens", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    n = body_resp.get("input_tokens") if isinstance(body_resp, dict) else None
    if not n or n == 0:
        return TestResult(SUITE, "C6.31 count_tokens", Status.FAIL,
                          notes=f"input_tokens={n}", elapsed_ms=elapsed)
    return TestResult(SUITE, "C6.31 count_tokens", Status.PASS,
                      notes=f"input_tokens={n}", elapsed_ms=elapsed)


async def test_batches_submit(ctx: RunContext) -> TestResult:
    body = {
        "requests": [
            {"custom_id": "req1", "params": {"model": ctx.model, "max_tokens": 5,
                                              "messages": [{"role": "user", "content": "Say hi"}]}},
            {"custom_id": "req2", "params": {"model": ctx.model, "max_tokens": 5,
                                              "messages": [{"role": "user", "content": "Say hello"}]}},
        ]
    }
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/messages/batches", body)
    if status == 404:
        return TestResult(SUITE, "C6.32 batches submit", Status.FAIL,
                          notes="HTTP 404", elapsed_ms=elapsed)
    if not http_ok(status):
        return TestResult(SUITE, "C6.32 batches submit", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    batch_id = body_resp.get("id") if isinstance(body_resp, dict) else None
    processing = body_resp.get("processing_status") if isinstance(body_resp, dict) else None
    if not batch_id:
        return TestResult(SUITE, "C6.32 batches submit", Status.FAIL,
                          notes="No batch id", elapsed_ms=elapsed)
    return TestResult(SUITE, "C6.32 batches submit", Status.PASS,
                      notes=f"id={batch_id} status={processing}", elapsed_ms=elapsed,
                      response_body={"batch_id": batch_id})


async def test_batches_poll(ctx: RunContext, batch_id: str | None = None) -> TestResult:
    if not batch_id:
        return TestResult(SUITE, "C6.33 batches poll", Status.SKIP,
                          notes="No batch_id from submit step")
    from tests.base import get_json
    deadline = 60
    for i in range(12):
        await asyncio.sleep(5)
        status, body, _ = await get_json(ctx, f"/v1/messages/batches/{batch_id}")
        if not http_ok(status):
            return TestResult(SUITE, "C6.33 batches poll", Status.FAIL,
                              notes=f"HTTP {status}")
        ps = body.get("processing_status") if isinstance(body, dict) else None
        if ps == "ended":
            return TestResult(SUITE, "C6.33 batches poll", Status.PASS,
                              notes=f"Completed in ~{(i+1)*5}s")
    return TestResult(SUITE, "C6.33 batches poll", Status.FAIL,
                      notes=f"Timeout after {deadline}s, last status={ps}")


async def test_files_crud(ctx: RunContext) -> TestResult:
    b64 = _load_image_b64()
    if not b64:
        return TestResult(SUITE, "C6.34 Files API (CRUD)", Status.SKIP, notes="test.jpg not found")
    from tests.base import post_multipart, get_json
    import httpx as _httpx

    img_bytes = base64.b64decode(b64)

    # Upload
    s1, b1, _ = await post_multipart(
        ctx, "/v1/files",
        files={"file": ("test.jpg", img_bytes, "image/jpeg")},
        data={"purpose": "assistants"},
    )
    if not http_ok(s1):
        return TestResult(SUITE, "C6.34 Files API (CRUD)", Status.FAIL,
                          notes=f"Upload failed: HTTP {s1}")
    file_id = b1.get("id") if isinstance(b1, dict) else None
    if not file_id:
        return TestResult(SUITE, "C6.34 Files API (CRUD)", Status.FAIL,
                          notes="No file_id from upload")

    # List
    s2, b2, _ = await get_json(ctx, "/v1/files")
    if not http_ok(s2):
        return TestResult(SUITE, "C6.34 Files API (CRUD)", Status.FAIL,
                          notes=f"List failed: HTTP {s2}")

    # Get by id
    s3, b3, _ = await get_json(ctx, f"/v1/files/{file_id}")
    if not http_ok(s3):
        return TestResult(SUITE, "C6.34 Files API (CRUD)", Status.FAIL,
                          notes=f"Get by id failed: HTTP {s3}")

    # Delete
    url = ctx.base_url.rstrip("/") + f"/v1/files/{file_id}"
    from tests.base import _build_headers as _bh
    headers = _bh(ctx.api_key)
    async with _httpx.AsyncClient() as client:
        resp = await client.delete(url, headers=headers, timeout=30.0)
    if not http_ok(resp.status_code):
        return TestResult(SUITE, "C6.34 Files API (CRUD)", Status.FAIL,
                          notes=f"Delete failed: HTTP {resp.status_code}")

    return TestResult(SUITE, "C6.34 Files API (CRUD)", Status.PASS,
                      notes=f"file_id={file_id} upload+list+get+delete OK")


# ── Runner ────────────────────────────────────────────────────────────────────

async def run_all(ctx: RunContext, test_filter: list[str] | None = None) -> None:
    tests_basic = [
        test_basic_messages,
        test_streaming,
        test_system_string,
        test_system_array,
        test_multi_turn,
        test_stop_sequences,
        test_max_tokens,
        test_usage_fields,
    ]
    tests_tools = [
        test_basic_tool_use,
        test_tool_choice_auto,
        test_tool_choice_any,
        test_tool_choice_specific,
        test_parallel_tool_calls,
        test_tool_streaming,
        test_tool_strict_mode,
    ]
    tests_cache = [
        test_system_cache_write,
        test_cache_hit,
        test_user_message_cache,
        test_tool_result_cache,
        test_extended_ttl,
        test_cache_in_streaming,
    ]
    tests_vision = [
        test_vision_base64,
        test_vision_url,
        test_multi_image,
        test_pdf_document,
        test_files_api_file_id,
    ]
    tests_thinking = [
        test_thinking_effort_low,
        test_thinking_budget_tokens,
        test_thinking_block_format,
        test_thinking_plus_tools,
    ]
    tests_advanced: list = [
        test_count_tokens,
        test_batches_submit,
        # test_batches_poll handled separately below
        test_files_crud,
    ]

    all_tests = tests_basic + tests_tools + tests_cache + tests_vision + tests_thinking + tests_advanced

    # Reachability check
    status, body, elapsed, _ = await _msg(ctx, _base_body(ctx))
    if status == 404 or status == 0:
        ctx.skip_suite(SUITE, [t.__name__ for t in all_tests], f"Endpoint unreachable: HTTP {status}")
        return
    # 503 with JSON body means proxy is up but may have routing errors; let individual tests run

    consecutive_rl = 0
    for test_fn in all_tests:
        if test_filter and not any(kw in test_fn.__name__.lower() for kw in test_filter):
            continue
        if consecutive_rl >= 2:
            print(f"  [COOLDOWN] {consecutive_rl} consecutive rate limits — pausing 180s")
            await asyncio.sleep(180)
            consecutive_rl = 0
        try:
            result = await test_fn(ctx)
        except Exception as exc:
            result = TestResult(SUITE, test_fn.__name__, Status.FAIL, notes=f"Exception: {type(exc).__name__}: {exc!r}")
        if result.status == Status.FAIL and "429" in result.notes:
            result = TestResult(result.suite, result.name, Status.RATE_LIMITED,
                                notes=result.notes, elapsed_ms=result.elapsed_ms)
        ctx.add(result)
        if result.status == Status.RATE_LIMITED:
            consecutive_rl += 1
            await asyncio.sleep(min(30.0, 5.0 * consecutive_rl))
        else:
            consecutive_rl = 0
            await asyncio.sleep(1.0)

    # Batches poll — needs batch_id from submit
    batch_id = None
    for r in ctx.results:
        if "batches submit" in r.name and r.status == Status.PASS and r.response_body:
            batch_id = r.response_body.get("batch_id")
            break
    try:
        result = await test_batches_poll(ctx, batch_id)
    except Exception as exc:
        result = TestResult(SUITE, "C6.33 batches poll", Status.FAIL, notes=f"Exception: {type(exc).__name__}: {exc!r}")
    ctx.add(result)
