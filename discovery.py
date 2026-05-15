"""
Phase 1 & 2: Endpoint scanning and format detection.
"""
from __future__ import annotations

import asyncio
import copy
import logging
from typing import Any

import httpx

from tests.base import RunContext, _build_headers, safe_get

logger = logging.getLogger(__name__)

PROBE_PATHS: list[tuple[str, str]] = [
    ("GET",  "/v1/models"),
    ("POST", "/v1/chat/completions"),
    ("POST", "/v1/responses"),
    ("POST", "/v1/completions"),
    ("POST", "/v1/embeddings"),
    ("POST", "/v1/audio/speech"),
    ("POST", "/v1/audio/transcriptions"),
    ("POST", "/v1/audio/translations"),
    ("POST", "/v1/images/generations"),
    ("POST", "/v1/moderations"),
    ("POST", "/v1/files"),
    ("POST", "/v1/batches"),
    ("POST", "/v1/fim/completions"),
    ("POST", "/beta/v1/completions"),
    ("POST", "/v1/messages"),
    ("POST", "/v1/messages/count_tokens"),
    ("POST", "/v1/messages/batches"),
    ("POST", "/v2/chat"),
    ("GET",  "/v1beta/models"),
]

# Minimal probe bodies for POST endpoints. "__model__" is replaced with the real model at runtime.
PROBE_BODIES: dict[str, dict] = {
    "/v1/chat/completions": {"model": "__model__", "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1},
    "/v1/responses": {"model": "__model__", "input": "ping", "max_output_tokens": 1},
    "/v1/completions": {"model": "__model__", "prompt": "ping", "max_tokens": 1},
    "/v1/embeddings": {"model": "__model__", "input": "ping"},
    "/v1/audio/speech": {"model": "__model__", "input": "ping", "voice": "alloy"},
    "/v1/audio/transcriptions": {},
    "/v1/audio/translations": {},
    "/v1/images/generations": {"model": "__model__", "prompt": "ping", "n": 1},
    "/v1/moderations": {"model": "__model__", "input": "ping"},
    "/v1/files": {},
    "/v1/batches": {"input_file_id": "x", "endpoint": "/v1/chat/completions", "completion_window": "24h"},
    "/v1/fim/completions": {"model": "__model__", "prompt": "ping"},
    "/beta/v1/completions": {"model": "__model__", "prompt": "ping"},
    "/v1/messages": {"model": "__model__", "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1},
    "/v1/messages/count_tokens": {"model": "__model__", "messages": [{"role": "user", "content": "ping"}]},
    "/v1/messages/batches": {"requests": []},
    "/v2/chat": {"model": "__model__", "message": "ping"},
}


def _resolve_body(path: str, model: str) -> dict:
    template = PROBE_BODIES.get(path, {})
    if not template:
        return {}
    body = copy.deepcopy(template)
    if "model" in body and body["model"] == "__model__":
        body["model"] = model
    return body


async def _probe_path(
    base_url: str,
    api_key: str,
    method: str,
    path: str,
    model: str,
    timeout: float = 15.0,
) -> tuple[str, int, str]:
    """Returns (path, status_code, body_snippet)."""
    url = base_url.rstrip("/") + path
    headers = _build_headers(api_key)

    # Try Gemini auth too for /v1beta paths
    if "/v1beta" in path or "/gemini" in base_url.lower():
        url_gemini = url + f"?key={api_key}"
    else:
        url_gemini = None

    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            if method == "GET":
                resp = await client.get(url, headers=headers, timeout=timeout)
                if resp.status_code == 401 and url_gemini:
                    resp = await client.get(url_gemini, timeout=timeout)
            else:
                body = _resolve_body(path, model)
                if body:
                    resp = await client.post(url, headers=headers, json=body, timeout=timeout)
                else:
                    resp = await client.post(url, headers=headers, timeout=timeout)
                if resp.status_code == 401 and url_gemini:
                    resp = await client.post(url_gemini, json=body or {}, timeout=timeout)
        text = resp.text[:300]
        if resp.headers.get("content-type", "").startswith("text/html"):
            return path, 0, text  # SPA fallback = endpoint not recognized
        return path, resp.status_code, text
    except Exception as exc:
        return path, 0, str(exc)[:200]


async def scan_endpoints(ctx: RunContext) -> None:
    """Run all probes concurrently and populate ctx.discovered_paths."""
    logger.info(f"Scanning {len(PROBE_PATHS)} endpoints on {ctx.base_url}...")

    # Also probe Gemini generateContent
    model_for_gemini = ctx.model
    gemini_generate_path = f"/v1beta/models/{model_for_gemini}:generateContent"
    gemini_stream_path = f"/v1beta/models/{model_for_gemini}:streamGenerateContent"

    tasks = []
    for method, path in PROBE_PATHS:
        tasks.append(_probe_path(ctx.base_url, ctx.api_key, method, path, ctx.model))
    tasks.append(_probe_path(ctx.base_url, ctx.api_key, "POST", gemini_generate_path, ctx.model))
    tasks.append(_probe_path(ctx.base_url, ctx.api_key, "POST", gemini_stream_path, ctx.model))

    results = await asyncio.gather(*tasks, return_exceptions=True)

    for r in results:
        if isinstance(r, Exception):
            continue
        path, status, snippet = r
        ctx.discovered_paths[path] = status
        logger.info(f"  {path:50s} → {status}")

    ctx.log_lines.append(f"[DISCOVERY] Scanned {len(ctx.discovered_paths)} paths")


def _detect_format_from_body(body: Any) -> str:
    """Detect API format from a response body."""
    if not isinstance(body, dict):
        return "unknown"
    # Claude
    if "content" in body and "stop_reason" in body:
        return "claude"
    # Gemini
    if "candidates" in body and "usageMetadata" in body:
        return "gemini"
    # OpenAI
    if "choices" in body:
        choices = body.get("choices", [])
        if choices and isinstance(choices[0], dict):
            if "message" in choices[0]:
                if "reasoning_content" in safe_get(choices, 0, "message", default={}):
                    return "openai+deepseek"
                return "openai"
            if "text" in choices[0]:
                return "openai-legacy"
    return "unknown"


async def detect_format(ctx: RunContext) -> str:
    """
    Send a minimal chat request and detect the API format.
    Updates ctx.detected_format.
    """
    from tests.base import post_json, http_ok

    status, body, _, _ = await post_json(
        ctx,
        "/v1/chat/completions",
        {"model": ctx.model, "messages": [{"role": "user", "content": "Reply: PONG"}], "max_tokens": 5},
        timeout=30.0,
    )
    if http_ok(status) and isinstance(body, dict):
        fmt = _detect_format_from_body(body)
    elif status == 401:
        # Retry with x-api-key
        status, body, _, _ = await post_json(
            ctx,
            "/v1/chat/completions",
            {"model": ctx.model, "messages": [{"role": "user", "content": "Reply: PONG"}], "max_tokens": 5},
            use_x_api_key=True,
            timeout=30.0,
        )
        fmt = _detect_format_from_body(body) if isinstance(body, dict) else "unknown"
    else:
        # Try Claude messages endpoint
        status, body, _, _ = await post_json(
            ctx,
            "/v1/messages",
            {"model": ctx.model, "messages": [{"role": "user", "content": "Reply: PONG"}], "max_tokens": 5},
            timeout=30.0,
        )
        if http_ok(status):
            fmt = "claude"
        else:
            fmt = "unknown"

    ctx.detected_format = fmt
    logger.info(f"Detected format: {fmt}")
    ctx.log_lines.append(f"[DETECT] Format: {fmt}")
    return fmt
