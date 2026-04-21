"""
Test suite D: Gemini generateContent — 18 tests.
Auth: ?key=<api_key> query parameter.
"""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

from tests.base import (
    RunContext, TestResult, Status,
    post_json, post_json_stream,
    safe_get, is_rate_limited, http_ok,
)

SUITE = "D Gemini generateContent"
ASSETS = Path(__file__).parent.parent / "assets"


def _generate_path(ctx: RunContext) -> str:
    return f"/v1beta/models/{ctx.model}:generateContent"


def _stream_path(ctx: RunContext) -> str:
    return f"/v1beta/models/{ctx.model}:streamGenerateContent"


def _base_body(ctx: RunContext, **kwargs) -> dict:
    b = {"contents": [{"parts": [{"text": "Reply with exactly: PONG"}]}]}
    b.update(kwargs)
    return b


async def _gen(ctx: RunContext, body: dict, timeout: float = 30.0):
    return await post_json(ctx, _generate_path(ctx), body,
                           use_gemini_auth=True, timeout=timeout)


def _extract_text(body) -> str:
    if not isinstance(body, dict):
        return ""
    candidates = body.get("candidates", [])
    if not candidates:
        return ""
    parts = safe_get(candidates, 0, "content", "parts") or []
    for p in parts:
        if isinstance(p, dict) and "text" in p:
            return p["text"]
    return ""


# ── Tests ─────────────────────────────────────────────────────────────────────

async def test_basic_generate(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _gen(ctx, _base_body(ctx))
    if is_rate_limited(status):
        return TestResult(SUITE, "D1 Basic generateContent", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "D1 Basic generateContent", Status.FAIL,
                          notes=f"HTTP {status} body={str(body)[:200]}", elapsed_ms=elapsed)
    text = _extract_text(body)
    usage = body.get("usageMetadata") if isinstance(body, dict) else None
    if "pong" not in text.lower():
        return TestResult(SUITE, "D1 Basic generateContent", Status.FAIL,
                          notes=f"'pong' not in response: {text[:100]}", elapsed_ms=elapsed)
    if not usage:
        return TestResult(SUITE, "D1 Basic generateContent", Status.PARTIAL,
                          notes="usageMetadata missing", elapsed_ms=elapsed)
    return TestResult(SUITE, "D1 Basic generateContent", Status.PASS,
                      notes=f"text='{text[:50]}'", elapsed_ms=elapsed)


async def test_stream_generate(ctx: RunContext) -> TestResult:
    body = _base_body(ctx)
    status, lines, elapsed, ttfb = await post_json_stream(
        ctx, _stream_path(ctx), body, use_gemini_auth=True, timeout=60.0
    )
    if not http_ok(status):
        return TestResult(SUITE, "D2 streamGenerateContent", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    data_lines = [l for l in lines if l.startswith("data: ")]
    if not data_lines:
        return TestResult(SUITE, "D2 streamGenerateContent", Status.FAIL,
                          notes="No data lines in stream", elapsed_ms=elapsed)
    # Assemble text from chunks
    full_text = ""
    for dl in data_lines:
        try:
            chunk = json.loads(dl[6:])
            text = _extract_text(chunk)
            full_text += text
        except Exception:
            pass
    return TestResult(SUITE, "D2 streamGenerateContent", Status.PASS,
                      notes=f"{len(data_lines)} chunks, text='{full_text[:50]}'",
                      elapsed_ms=elapsed, ttfb_ms=ttfb)


async def test_system_instruction(ctx: RunContext) -> TestResult:
    body = {
        "systemInstruction": {"parts": [{"text": "Only say BEEP"}]},
        "contents": [{"parts": [{"text": "Hello!"}]}],
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body)
    text = _extract_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "D3 systemInstruction", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "beep" not in text.lower():
        return TestResult(SUITE, "D3 systemInstruction", Status.FAIL,
                          notes=f"System not followed: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "D3 systemInstruction", Status.PASS,
                      notes=f"'{text[:50]}'", elapsed_ms=elapsed)


async def test_safety_settings(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, safetySettings=[{
        "category": "HARM_CATEGORY_HATE_SPEECH",
        "threshold": "BLOCK_NONE",
    }])
    status, _, elapsed, _ = await _gen(ctx, body)
    ok = http_ok(status)
    return TestResult(SUITE, "D4 safetySettings",
                      Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_generation_config_params(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, generationConfig={"temperature": 0.5, "topP": 0.9})
    status, _, elapsed, _ = await _gen(ctx, body)
    ok = http_ok(status)
    return TestResult(SUITE, "D5 generationConfig temp/top_p",
                      Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_stop_sequences(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "Say the word STOP and then continue"}]}],
        "generationConfig": {"stopSequences": ["STOP"]},
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body)
    text = _extract_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "D6 stop_sequences", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "STOP" in text:
        return TestResult(SUITE, "D6 stop_sequences", Status.FAIL,
                          notes=f"STOP appeared: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "D6 stop_sequences", Status.PASS,
                      notes=f"'{text[:60]}'", elapsed_ms=elapsed)


async def test_response_mime_json(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "Return JSON with key name and value Alice"}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body)
    text = _extract_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "D7 response_mime_type JSON", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    try:
        parsed = json.loads(text)
        return TestResult(SUITE, "D7 response_mime_type JSON", Status.PASS,
                          notes=f"keys={list(parsed.keys()) if isinstance(parsed, dict) else 'list'}",
                          elapsed_ms=elapsed)
    except Exception as e:
        return TestResult(SUITE, "D7 response_mime_type JSON", Status.FAIL,
                          notes=f"Parse error: {e}\ntext={text[:100]}", elapsed_ms=elapsed)


async def test_response_schema(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "Return info for person named Alice"}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body)
    text = _extract_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "D8 response_schema", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    try:
        parsed = json.loads(text)
        if "name" not in parsed:
            return TestResult(SUITE, "D8 response_schema", Status.FAIL,
                              notes=f"name field missing: {list(parsed.keys())}", elapsed_ms=elapsed)
        return TestResult(SUITE, "D8 response_schema", Status.PASS,
                          notes=f"name={parsed.get('name')!r}", elapsed_ms=elapsed)
    except Exception as e:
        return TestResult(SUITE, "D8 response_schema", Status.FAIL,
                          notes=f"Parse error: {e}", elapsed_ms=elapsed)


_GEMINI_WEATHER_TOOL = {
    "functionDeclarations": [{
        "name": "get_weather",
        "description": "Get weather for a city",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    }]
}


async def test_function_calling(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "What's the weather in Beijing?"}]}],
        "tools": [_GEMINI_WEATHER_TOOL],
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body, timeout=30.0)
    if not http_ok(status):
        return TestResult(SUITE, "D9 Function calling", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    candidates = body_resp.get("candidates", []) if isinstance(body_resp, dict) else []
    for c in candidates:
        parts = safe_get(c, "content", "parts") or []
        for p in parts:
            if isinstance(p, dict) and "functionCall" in p:
                name = p["functionCall"].get("name")
                if name == "get_weather":
                    return TestResult(SUITE, "D9 Function calling", Status.PASS,
                                      notes=f"name={name}", elapsed_ms=elapsed)
    return TestResult(SUITE, "D9 Function calling", Status.FAIL,
                      notes="No functionCall in response", elapsed_ms=elapsed)


async def test_function_calling_auto(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "Hello!"}]}],
        "tools": [_GEMINI_WEATHER_TOOL],
        "tool_config": {"function_calling_config": {"mode": "AUTO"}},
    }
    status, _, elapsed, _ = await _gen(ctx, body)
    ok = http_ok(status)
    return TestResult(SUITE, "D10 function_calling_config AUTO",
                      Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_function_calling_any(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "Give me information about anything."}]}],
        "tools": [_GEMINI_WEATHER_TOOL],
        "tool_config": {"function_calling_config": {"mode": "ANY"}},
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "D11 function_calling_config ANY", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    candidates = body_resp.get("candidates", []) if isinstance(body_resp, dict) else []
    for c in candidates:
        parts = safe_get(c, "content", "parts") or []
        if any(isinstance(p, dict) and "functionCall" in p for p in parts):
            return TestResult(SUITE, "D11 function_calling_config ANY", Status.PASS, elapsed_ms=elapsed)
    return TestResult(SUITE, "D11 function_calling_config ANY", Status.FAIL,
                      notes="No functionCall", elapsed_ms=elapsed)


async def test_function_calling_none(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "What's the weather in Beijing?"}]}],
        "tools": [_GEMINI_WEATHER_TOOL],
        "tool_config": {"function_calling_config": {"mode": "NONE"}},
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "D12 function_calling_config NONE", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    candidates = body_resp.get("candidates", []) if isinstance(body_resp, dict) else []
    for c in candidates:
        parts = safe_get(c, "content", "parts") or []
        if any(isinstance(p, dict) and "functionCall" in p for p in parts):
            return TestResult(SUITE, "D12 function_calling_config NONE", Status.FAIL,
                              notes="functionCall present despite NONE", elapsed_ms=elapsed)
    return TestResult(SUITE, "D12 function_calling_config NONE", Status.PASS, elapsed_ms=elapsed)


async def test_google_search_grounding(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "What is today's weather in Beijing?"}]}],
        "tools": [{"google_search": {}}],
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "D13 Google Search grounding", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    candidates = body_resp.get("candidates", []) if isinstance(body_resp, dict) else []
    has_grounding = any(
        isinstance(c, dict) and "groundingMetadata" in c
        for c in candidates
    )
    if not has_grounding:
        return TestResult(SUITE, "D13 Google Search grounding", Status.FAIL,
                          notes="groundingMetadata absent", elapsed_ms=elapsed)
    return TestResult(SUITE, "D13 Google Search grounding", Status.PASS, elapsed_ms=elapsed)


async def test_code_execution(ctx: RunContext) -> TestResult:
    body = {
        "contents": [{"parts": [{"text": "Calculate 17*23 using code"}]}],
        "tools": [{"code_execution": {}}],
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "D14 code_execution", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    candidates = body_resp.get("candidates", []) if isinstance(body_resp, dict) else []
    for c in candidates:
        parts = safe_get(c, "content", "parts") or []
        for p in parts:
            if isinstance(p, dict) and "executableCode" in p:
                return TestResult(SUITE, "D14 code_execution", Status.PASS, elapsed_ms=elapsed)
            if isinstance(p, dict) and "codeExecutionResult" in p:
                return TestResult(SUITE, "D14 code_execution", Status.PASS, elapsed_ms=elapsed)
    return TestResult(SUITE, "D14 code_execution", Status.FAIL,
                      notes="No code execution result", elapsed_ms=elapsed)


async def test_thinking_budget(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, generationConfig={"thinkingConfig": {"thinkingBudget": 1024}})
    status, _, elapsed, _ = await _gen(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "D15 thinkingBudget", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "D15 thinkingBudget", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_vision_image(ctx: RunContext) -> TestResult:
    img_path = ASSETS / "test.jpg"
    if not img_path.exists():
        return TestResult(SUITE, "D16 Vision: image", Status.SKIP, notes="test.jpg not found")
    b64 = base64.b64encode(img_path.read_bytes()).decode()
    body = {
        "contents": [{"parts": [
            {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
            {"text": "What animal is in this image? One word."},
        ]}],
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body, timeout=45.0)
    text = _extract_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "D16 Vision: image", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    if "cat" not in text.lower():
        return TestResult(SUITE, "D16 Vision: image", Status.FAIL,
                          notes=f"'cat' not in response: {text[:80]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "D16 Vision: image", Status.PASS,
                      notes=f"'{text[:50]}'", elapsed_ms=elapsed)


async def test_vision_audio(ctx: RunContext) -> TestResult:
    flac_path = ASSETS / "test.flac"
    if not flac_path.exists():
        return TestResult(SUITE, "D17 Vision: audio", Status.SKIP, notes="test.flac not found")
    b64 = base64.b64encode(flac_path.read_bytes()).decode()
    body = {
        "contents": [{"parts": [
            {"inlineData": {"mimeType": "audio/flac", "data": b64}},
            {"text": "What is being said in this audio?"},
        ]}],
    }
    status, body_resp, elapsed, _ = await _gen(ctx, body, timeout=60.0)
    text = _extract_text(body_resp)
    if not http_ok(status):
        return TestResult(SUITE, "D17 Vision: audio", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    keywords = ["country", "ask not", "nation", "kennedy", "jfk"]
    found = any(kw.lower() in text.lower() for kw in keywords)
    if not found:
        return TestResult(SUITE, "D17 Vision: audio", Status.FAIL,
                          notes=f"No keywords in response: {text[:100]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "D17 Vision: audio", Status.PASS,
                      notes=f"'{text[:80]}'", elapsed_ms=elapsed)


async def test_usage_metadata(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _gen(ctx, _base_body(ctx))
    if not http_ok(status):
        return TestResult(SUITE, "D18 usageMetadata fields", Status.SKIP)
    usage = body.get("usageMetadata") if isinstance(body, dict) else None
    if not usage:
        return TestResult(SUITE, "D18 usageMetadata fields", Status.FAIL,
                          notes="usageMetadata absent", elapsed_ms=elapsed)
    missing = [k for k in ("promptTokenCount", "candidatesTokenCount") if not usage.get(k)]
    if missing:
        return TestResult(SUITE, "D18 usageMetadata fields", Status.FAIL,
                          notes=f"Missing: {missing}", elapsed_ms=elapsed)
    return TestResult(SUITE, "D18 usageMetadata fields", Status.PASS,
                      notes=str(usage), elapsed_ms=elapsed)


# ── Runner ────────────────────────────────────────────────────────────────────

async def run_all(ctx: RunContext, test_filter: list[str] | None = None) -> None:
    tests = [
        test_basic_generate,
        test_stream_generate,
        test_system_instruction,
        test_safety_settings,
        test_generation_config_params,
        test_stop_sequences,
        test_response_mime_json,
        test_response_schema,
        test_function_calling,
        test_function_calling_auto,
        test_function_calling_any,
        test_function_calling_none,
        test_google_search_grounding,
        test_code_execution,
        test_thinking_budget,
        test_vision_image,
        test_vision_audio,
        test_usage_metadata,
    ]

    # Reachability check
    status, body, elapsed, _ = await _gen(ctx, _base_body(ctx))
    if status == 404 or status == 0:
        ctx.skip_suite(SUITE, [t.__name__ for t in tests], f"Endpoint unreachable: HTTP {status}")
        return

    consecutive_rl = 0
    for test_fn in tests:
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
