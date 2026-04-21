"""
Test suite: /v1/completions (legacy text completions), Mistral FIM, DeepSeek FIM.
"""
from __future__ import annotations

from tests.base import (
    RunContext, TestResult, Status,
    post_json,
    safe_get, is_rate_limited, http_ok,
)

SUITE_LEGACY = "E15 /v1/completions (legacy)"
SUITE_FIM_MISTRAL = "A8.51 Mistral FIM"
SUITE_FIM_DEEPSEEK = "A8.52 DeepSeek FIM"


async def test_legacy_completions(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "prompt": "The cat sat on the ", "max_tokens": 5}
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/completions", body)
    if is_rate_limited(status):
        return TestResult(SUITE_LEGACY, "legacy completions", Status.RATE_LIMITED)
    if status == 404:
        return TestResult(SUITE_LEGACY, "legacy completions", Status.FAIL,
                          notes="HTTP 404 — endpoint not found", elapsed_ms=elapsed)
    if not http_ok(status):
        return TestResult(SUITE_LEGACY, "legacy completions", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = safe_get(body_resp, "choices", 0, "text") or ""
    if not text:
        return TestResult(SUITE_LEGACY, "legacy completions", Status.FAIL,
                          notes="choices[0].text empty", elapsed_ms=elapsed)
    return TestResult(SUITE_LEGACY, "legacy completions", Status.PASS,
                      notes=f"text='{text[:60]}'", elapsed_ms=elapsed)


async def test_mistral_fim(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "prompt": "def hello():", "suffix": "    return 'world'", "max_tokens": 20}
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/fim/completions", body)
    if is_rate_limited(status):
        return TestResult(SUITE_FIM_MISTRAL, "Mistral FIM", Status.RATE_LIMITED)
    if status == 404:
        return TestResult(SUITE_FIM_MISTRAL, "Mistral FIM", Status.FAIL,
                          notes="HTTP 404 — endpoint not found", elapsed_ms=elapsed)
    if not http_ok(status):
        return TestResult(SUITE_FIM_MISTRAL, "Mistral FIM", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = safe_get(body_resp, "choices", 0, "text") or ""
    return TestResult(SUITE_FIM_MISTRAL, "Mistral FIM", Status.PASS,
                      notes=f"text='{text[:60]}'", elapsed_ms=elapsed)


async def test_deepseek_fim(ctx: RunContext) -> TestResult:
    body = {"model": ctx.model, "prompt": "def hello():", "suffix": "    return 'world'", "max_tokens": 20}
    status, body_resp, elapsed, _ = await post_json(ctx, "/beta/v1/completions", body)
    if is_rate_limited(status):
        return TestResult(SUITE_FIM_DEEPSEEK, "DeepSeek FIM", Status.RATE_LIMITED)
    if status == 404:
        return TestResult(SUITE_FIM_DEEPSEEK, "DeepSeek FIM", Status.FAIL,
                          notes="HTTP 404 — endpoint not found", elapsed_ms=elapsed)
    if not http_ok(status):
        return TestResult(SUITE_FIM_DEEPSEEK, "DeepSeek FIM", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = safe_get(body_resp, "choices", 0, "text") or ""
    return TestResult(SUITE_FIM_DEEPSEEK, "DeepSeek FIM", Status.PASS,
                      notes=f"text='{text[:60]}'", elapsed_ms=elapsed)


async def run_all(ctx: RunContext, test_filter: list[str] | None = None) -> None:
    for test_fn in [test_legacy_completions, test_mistral_fim, test_deepseek_fim]:
        if test_filter and not any(kw in test_fn.__name__.lower() for kw in test_filter):
            continue
        try:
            result = await test_fn(ctx)
        except Exception as exc:
            result = TestResult(test_fn.__name__, test_fn.__name__, Status.FAIL, notes=f"Exception: {type(exc).__name__}: {exc!r}")
        ctx.add(result)
