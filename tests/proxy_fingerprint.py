"""
Proxy behavior fingerprinting — checks duplicated / extended by openai_chat.py A9 section,
but also includes a WebSocket connection probe for Gemini Live.
"""
from __future__ import annotations

from tests.base import (
    RunContext, TestResult, Status,
    post_json, http_ok,
    safe_get,
)

SUITE = "Proxy Fingerprint"


async def test_websocket_gemini_live(ctx: RunContext) -> TestResult:
    """Probe Gemini Live BidiGenerateContent WebSocket endpoint (connection probe only)."""
    import asyncio
    try:
        import websockets
    except ImportError:
        return TestResult(SUITE, "Gemini Live WS probe", Status.SKIP, notes="websockets not installed")

    model = ctx.model
    base = ctx.base_url.rstrip("/")
    # Convert http to ws scheme
    ws_base = base.replace("https://", "wss://").replace("http://", "ws://")
    ws_url = f"{ws_base}/v1beta/models/{model}:bidiGenerateContent?key={ctx.api_key}"

    try:
        async with websockets.connect(ws_url, open_timeout=10.0) as ws:
            await ws.close()
        return TestResult(SUITE, "Gemini Live WS probe", Status.PASS,
                          notes="WebSocket connection accepted and closed cleanly")
    except Exception as exc:
        err = str(exc)[:200]
        # Connection refused or 404 is FAIL, other errors also FAIL
        return TestResult(SUITE, "Gemini Live WS probe", Status.FAIL,
                          notes=f"WS error: {err}")


async def test_auth_bearer_vs_x_api_key(ctx: RunContext) -> TestResult:
    """Check if endpoint prefers Bearer or x-api-key."""
    body = {"model": ctx.model, "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 5}
    s1, b1, e1, _ = await post_json(ctx, "/v1/chat/completions", body, use_x_api_key=False)
    s2, b2, e2, _ = await post_json(ctx, "/v1/chat/completions", body, use_x_api_key=True)
    bearer_ok = http_ok(s1)
    xkey_ok = http_ok(s2)
    if bearer_ok and xkey_ok:
        notes = "Both Bearer and x-api-key accepted"
    elif bearer_ok:
        notes = "Only Bearer accepted"
    elif xkey_ok:
        notes = "Only x-api-key accepted"
    else:
        notes = f"Neither auth method works: Bearer={s1}, x-api-key={s2}"
    return TestResult(SUITE, "Auth Bearer vs x-api-key", Status.INFO, notes=notes)


async def run_all(ctx: RunContext, test_filter: list[str] | None = None) -> None:
    tests = [
        test_websocket_gemini_live,
        test_auth_bearer_vs_x_api_key,
    ]
    for test_fn in tests:
        if test_filter and not any(kw in test_fn.__name__.lower() for kw in test_filter):
            continue
        try:
            result = await test_fn(ctx)
        except Exception as exc:
            result = TestResult(SUITE, test_fn.__name__, Status.FAIL, notes=f"Exception: {type(exc).__name__}: {exc!r}")
        ctx.add(result)
