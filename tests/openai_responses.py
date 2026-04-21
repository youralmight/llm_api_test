"""
Test suite B: /v1/responses — 12 tests.
"""
from __future__ import annotations

from tests.base import (
    RunContext, TestResult, Status,
    post_json, post_json_stream,
    parse_sse_lines,
    safe_get, is_rate_limited, http_ok,
)

SUITE = "B /v1/responses"
PATH = "/v1/responses"


def _base_body(ctx: RunContext, **kwargs) -> dict:
    b = {"model": ctx.model, "input": "Reply with exactly: PONG", "max_output_tokens": 20}
    b.update(kwargs)
    return b


async def _resp(ctx: RunContext, body: dict, timeout: float = 30.0):
    return await post_json(ctx, PATH, body, timeout=timeout)


async def _resp_stream(ctx: RunContext, body: dict, timeout: float = 60.0):
    return await post_json_stream(ctx, PATH, body, timeout=timeout)


def _extract_text(body) -> str:
    if not isinstance(body, dict):
        return ""
    output = body.get("output", [])
    if isinstance(output, list):
        for item in output:
            if isinstance(item, dict):
                if item.get("type") == "message":
                    for c in item.get("content", []):
                        if isinstance(c, dict) and c.get("type") == "output_text":
                            return c.get("text", "")
    return ""


async def test_basic_response(ctx: RunContext) -> TestResult:
    status, body, elapsed, _ = await _resp(ctx, _base_body(ctx))
    if is_rate_limited(status):
        return TestResult(SUITE, "B1 Basic response", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "B1 Basic response", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = _extract_text(body)
    if "pong" not in text.lower():
        return TestResult(SUITE, "B1 Basic response", Status.FAIL,
                          notes=f"'pong' not found, got: {text[:100]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "B1 Basic response", Status.PASS, notes=f"text='{text[:50]}'", elapsed_ms=elapsed)


async def test_streaming(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, stream=True)
    status, lines, elapsed, ttfb = await _resp_stream(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "B2 Streaming", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    data_lines = [l for l in lines if l.startswith("data: ")]
    if not data_lines:
        return TestResult(SUITE, "B2 Streaming", Status.FAIL, notes="No SSE data lines", elapsed_ms=elapsed)
    return TestResult(SUITE, "B2 Streaming", Status.PASS,
                      notes=f"{len(data_lines)} data lines, TTFB={ttfb:.0f}ms", elapsed_ms=elapsed, ttfb_ms=ttfb)


async def test_builtin_web_search(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_output_tokens": 200,
            "tools": [{"type": "web_search_preview"}],
            "input": "What day is today?"}
    status, body_resp, elapsed, _ = await _resp(ctx, body, timeout=60.0)
    if not http_ok(status):
        return TestResult(SUITE, "B3 Built-in: web_search", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = _extract_text(body_resp)
    return TestResult(SUITE, "B3 Built-in: web_search", Status.PASS if text else Status.PARTIAL,
                      notes=f"text='{text[:80]}'", elapsed_ms=elapsed)


async def test_builtin_file_search(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_output_tokens": 20,
            "tools": [{"type": "file_search", "vector_store_ids": []}],
            "input": "Hello"}
    status, _, elapsed, _ = await _resp(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "B4 Built-in: file_search", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "B4 Built-in: file_search", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_builtin_code_interpreter(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_output_tokens": 200,
            "tools": [{"type": "code_interpreter", "container": {"type": "auto"}}],
            "input": "Calculate 17*23 using code"}
    status, body_resp, elapsed, _ = await _resp(ctx, body, timeout=120.0)
    if not http_ok(status):
        return TestResult(SUITE, "B5 Built-in: code_interpreter", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = _extract_text(body_resp)
    if "391" not in text:
        return TestResult(SUITE, "B5 Built-in: code_interpreter", Status.FAIL,
                          notes=f"391 not in response: {text[:100]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "B5 Built-in: code_interpreter", Status.PASS,
                      notes=f"text='{text[:80]}'", elapsed_ms=elapsed)


async def test_builtin_computer_use(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_output_tokens": 20,
            "tools": [{"type": "computer_use_preview"}],
            "input": "Hello"}
    status, _, elapsed, _ = await _resp(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "B6 Built-in: computer_use", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "B6 Built-in: computer_use", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_multi_tool(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "max_output_tokens": 200,
            "tools": [{"type": "web_search_preview"}, {"type": "code_interpreter", "container": {"type": "auto"}}],
            "input": "What is today's date?"}
    status, _, elapsed, _ = await _resp(ctx, body, timeout=120.0)
    ok = http_ok(status)
    return TestResult(SUITE, "B7 Multi-tool", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_store_true(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, store=True)
    status, body_resp, elapsed, _ = await _resp(ctx, body)
    if not http_ok(status):
        return TestResult(SUITE, "B8 store:true", Status.FAIL, notes=f"HTTP {status}", elapsed_ms=elapsed)
    has_id = bool(body_resp.get("id") if isinstance(body_resp, dict) else False)
    return TestResult(SUITE, "B8 store:true", Status.PASS if has_id else Status.FAIL,
                      notes=f"id present={has_id}", elapsed_ms=elapsed)


async def test_previous_response_id(ctx: RunContext) -> TestResult:
    s1, b1, e1, _ = await _resp(ctx, _base_body(ctx, store=True))
    if not http_ok(s1):
        return TestResult(SUITE, "B9 previous_response_id", Status.SKIP, notes="First request failed")
    resp_id = b1.get("id") if isinstance(b1, dict) else None
    if not resp_id:
        return TestResult(SUITE, "B9 previous_response_id", Status.SKIP, notes="No id from first response")
    body2 = {"model": ctx.model, "max_output_tokens": 50,
             "previous_response_id": resp_id,
             "input": "What did I say before?"}
    s2, b2, e2, _ = await _resp(ctx, body2)
    ok = http_ok(s2)
    return TestResult(SUITE, "B9 previous_response_id", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {s2}", elapsed_ms=e2)


async def test_background_true(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, background=True)
    status, _, elapsed, _ = await _resp(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "B10 background:true", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "B10 background:true", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_background_stream(ctx: RunContext) -> TestResult:
    body = _base_body(ctx, background=True, stream=True)
    status, lines, elapsed, _ = await _resp_stream(ctx, body)
    if status in (400, 422):
        return TestResult(SUITE, "B11 background+stream", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "B11 background+stream", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_vs_chat_completions(ctx: RunContext) -> TestResult:
    from tests.base import post_json as _post
    body_chat = {"model": ctx.model, "max_tokens": 20,
                 "messages": [{"role": "user", "content": "Reply: PONG"}]}
    body_resp = {"model": ctx.model, "max_output_tokens": 20, "input": "Reply: PONG"}
    s1, b1, _, _ = await _post(ctx, "/v1/chat/completions", body_chat)
    s2, b2, _, _ = await _post(ctx, PATH, body_resp)
    notes = f"chat={s1} responses={s2}"
    both_ok = http_ok(s1) and http_ok(s2)
    return TestResult(SUITE, "B12 vs chat/completions diff", Status.INFO if both_ok else Status.PARTIAL,
                      notes=notes)


async def run_all(ctx: RunContext, test_filter: list[str] | None = None) -> None:
    tests = [
        test_basic_response,
        test_streaming,
        test_builtin_web_search,
        test_builtin_file_search,
        test_builtin_code_interpreter,
        test_builtin_computer_use,
        test_multi_tool,
        test_store_true,
        test_previous_response_id,
        test_background_true,
        test_background_stream,
        test_vs_chat_completions,
    ]

    # Quick reachability check
    status, _, _, _ = await _resp(ctx, _base_body(ctx))
    if not (http_ok(status) or status == 400):
        ctx.skip_suite(SUITE, [t.__name__ for t in tests], f"Endpoint unreachable: HTTP {status}")
        return

    for test_fn in tests:
        if test_filter and not any(kw in test_fn.__name__.lower() for kw in test_filter):
            continue
        try:
            result = await test_fn(ctx)
        except Exception as exc:
            result = TestResult(SUITE, test_fn.__name__, Status.FAIL, notes=f"Exception: {type(exc).__name__}: {exc!r}")
        ctx.add(result)
