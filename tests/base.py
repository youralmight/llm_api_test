"""
Base classes, HTTP utilities, retry logic, and dependency pruning.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator

import httpx

logger = logging.getLogger(__name__)

RETRY_DELAYS = [1, 3, 10, 30, 60]


class Status(str, Enum):
    PASS = "✅ PASS"
    FAIL = "❌ FAIL"
    PARTIAL = "⚠️ PARTIAL"
    SKIP = "⏭️ SKIP"
    RATE_LIMITED = "🚫 RATE_LIMITED"
    INFO = "ℹ️ INFO"


@dataclass
class TestResult:
    suite: str
    name: str
    status: Status
    notes: str = ""
    request_body: dict | None = None
    response_body: Any = None
    elapsed_ms: float = 0.0
    ttfb_ms: float = 0.0

    def __str__(self) -> str:
        return f"[{self.status.value}] {self.suite} / {self.name} — {self.notes}"


@dataclass
class RunContext:
    base_url: str
    api_key: str
    model: str
    name: str = "run"
    results: list[TestResult] = field(default_factory=list)
    log_lines: list[str] = field(default_factory=list)
    discovered_paths: dict[str, int] = field(default_factory=dict)
    detected_format: str = "unknown"

    def add(self, result: TestResult) -> None:
        self.results.append(result)
        logger.info(str(result))
        self.log_lines.append(str(result))

    def skip_suite(self, suite: str, names: list[str], reason: str) -> None:
        for n in names:
            self.add(TestResult(suite=suite, name=n, status=Status.SKIP, notes=reason))


def _build_headers(api_key: str, use_x_api_key: bool = False, extra: dict | None = None) -> dict:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if use_x_api_key:
        headers["x-api-key"] = api_key
    else:
        headers["Authorization"] = f"Bearer {api_key}"
    if extra:
        headers.update(extra)
    return headers


async def _post_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict,
    body: dict,
    stream: bool = False,
    timeout: float = 60.0,
) -> tuple[httpx.Response, float, float]:
    """Returns (response, elapsed_ms, ttfb_ms). Handles 429 with stepped backoff."""
    for attempt, delay in enumerate([0] + RETRY_DELAYS):
        if delay:
            logger.warning(f"Rate limited, retrying in {delay}s (attempt {attempt})")
            await asyncio.sleep(delay)
        t0 = time.monotonic()
        ttfb = 0.0
        try:
            if stream:
                async with client.stream(
                    "POST", url, headers=headers, json=body, timeout=timeout
                ) as resp:
                    ttfb = (time.monotonic() - t0) * 1000
                    content = await resp.aread()
                elapsed = (time.monotonic() - t0) * 1000
                # Reconstruct a full response-like object with content already loaded
                resp = httpx.Response(
                    status_code=resp.status_code,
                    headers=resp.headers,
                    content=content,
                    request=resp.request,
                )
            else:
                resp = await client.post(
                    url, headers=headers, json=body, timeout=timeout
                )
                ttfb = (time.monotonic() - t0) * 1000
                elapsed = ttfb
            if resp.status_code == 429:
                if attempt >= len(RETRY_DELAYS):
                    return resp, elapsed, ttfb
                continue
            return resp, elapsed, ttfb
        except Exception as exc:
            elapsed = (time.monotonic() - t0) * 1000
            exc_name = type(exc).__name__
            exc_msg = str(exc) or repr(exc)
            logger.error(f"Request error [{exc_name}]: {exc_msg}")
            raise
    return resp, elapsed, ttfb  # type: ignore[return-value]


async def post_json(
    ctx: RunContext,
    path: str,
    body: dict,
    *,
    use_x_api_key: bool = False,
    extra_headers: dict | None = None,
    timeout: float = 60.0,
    use_gemini_auth: bool = False,
) -> tuple[int, Any, float, float]:
    """
    POST JSON to path. Returns (status_code, parsed_body_or_text, elapsed_ms, ttfb_ms).
    On 429 after all retries → status 429 returned.
    """
    url = ctx.base_url.rstrip("/") + path
    if use_gemini_auth:
        url += f"?key={ctx.api_key}"
        headers = {"Content-Type": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
    else:
        headers = _build_headers(ctx.api_key, use_x_api_key, extra_headers)

    async with httpx.AsyncClient(follow_redirects=True) as client:
        resp, elapsed, ttfb = await _post_with_retry(
            client, url, headers=headers, body=body, timeout=timeout
        )

    ctx.log_lines.append(f"POST {path} → {resp.status_code} ({elapsed:.0f}ms)")
    try:
        parsed = resp.json()
    except Exception:
        parsed = resp.text
    return resp.status_code, parsed, elapsed, ttfb


async def post_json_stream(
    ctx: RunContext,
    path: str,
    body: dict,
    *,
    use_x_api_key: bool = False,
    extra_headers: dict | None = None,
    timeout: float = 120.0,
    use_gemini_auth: bool = False,
) -> tuple[int, list[str], float, float]:
    """
    POST with streaming. Returns (status_code, raw_lines, elapsed_ms, ttfb_ms).
    """
    url = ctx.base_url.rstrip("/") + path
    if use_gemini_auth:
        url += f"?key={ctx.api_key}&alt=sse"
        headers = {"Content-Type": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
    else:
        headers = _build_headers(ctx.api_key, use_x_api_key, extra_headers)

    for attempt, delay in enumerate([0] + RETRY_DELAYS):
        if delay:
            logger.warning(f"Rate limited, retrying in {delay}s")
            await asyncio.sleep(delay)
        t0 = time.monotonic()
        ttfb = 0.0
        lines: list[str] = []
        try:
            async with httpx.AsyncClient(follow_redirects=True) as client:
                async with client.stream(
                    "POST", url, headers=headers, json=body, timeout=timeout
                ) as resp:
                    first = True
                    async for line in resp.aiter_lines():
                        if first:
                            ttfb = (time.monotonic() - t0) * 1000
                            first = False
                        lines.append(line)
            elapsed = (time.monotonic() - t0) * 1000
            status = resp.status_code
            if status == 429 and attempt < len(RETRY_DELAYS):
                continue
            ctx.log_lines.append(f"POST {path} (stream) → {status} ({elapsed:.0f}ms, {len(lines)} lines)")
            return status, lines, elapsed, ttfb
        except Exception as exc:
            elapsed = (time.monotonic() - t0) * 1000
            logger.error(f"Stream error: {exc}")
            raise
    return 429, [], 0.0, 0.0


async def get_json(
    ctx: RunContext,
    path: str,
    *,
    use_x_api_key: bool = False,
    extra_headers: dict | None = None,
    timeout: float = 30.0,
    use_gemini_auth: bool = False,
) -> tuple[int, Any, float]:
    url = ctx.base_url.rstrip("/") + path
    if use_gemini_auth:
        url += f"?key={ctx.api_key}"
        headers: dict[str, str] = {}
    else:
        headers = _build_headers(ctx.api_key, use_x_api_key, extra_headers)

    async with httpx.AsyncClient(follow_redirects=True) as client:
        t0 = time.monotonic()
        resp = await client.get(url, headers=headers, timeout=timeout)
        elapsed = (time.monotonic() - t0) * 1000

    ctx.log_lines.append(f"GET {path} → {resp.status_code} ({elapsed:.0f}ms)")
    try:
        parsed = resp.json()
    except Exception:
        parsed = resp.text
    return resp.status_code, parsed, elapsed


async def post_multipart(
    ctx: RunContext,
    path: str,
    files: dict,
    data: dict | None = None,
    *,
    use_x_api_key: bool = False,
    timeout: float = 120.0,
) -> tuple[int, Any, float]:
    url = ctx.base_url.rstrip("/") + path
    headers = {}
    if use_x_api_key:
        headers["x-api-key"] = ctx.api_key
    else:
        headers["Authorization"] = f"Bearer {ctx.api_key}"

    async with httpx.AsyncClient(follow_redirects=True) as client:
        t0 = time.monotonic()
        resp = await client.post(
            url, headers=headers, files=files, data=data or {}, timeout=timeout
        )
        elapsed = (time.monotonic() - t0) * 1000

    ctx.log_lines.append(f"POST {path} (multipart) → {resp.status_code} ({elapsed:.0f}ms)")
    try:
        parsed = resp.json()
    except Exception:
        parsed = resp.text
    return resp.status_code, parsed, elapsed


def parse_sse_lines(lines: list[str]) -> list[dict]:
    """Parse SSE lines into list of parsed JSON data objects."""
    result = []
    for line in lines:
        if line.startswith("data: "):
            data = line[6:]
            if data == "[DONE]":
                continue
            try:
                result.append(json.loads(data))
            except Exception:
                pass
    return result


def assemble_sse_content(chunks: list[dict]) -> str:
    """Assemble content from OpenAI SSE stream chunks."""
    parts = []
    for chunk in chunks:
        try:
            delta = chunk["choices"][0]["delta"]
            if "content" in delta and delta["content"]:
                parts.append(delta["content"])
        except (KeyError, IndexError):
            pass
    return "".join(parts)


def assemble_sse_tool_calls(chunks: list[dict]) -> list[dict]:
    """Assemble tool_calls from OpenAI SSE stream chunks."""
    calls: dict[int, dict] = {}
    for chunk in chunks:
        try:
            deltas = chunk["choices"][0]["delta"].get("tool_calls", [])
            for d in deltas:
                idx = d.get("index", 0)
                if idx not in calls:
                    calls[idx] = {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
                if "id" in d:
                    calls[idx]["id"] = d["id"]
                if "function" in d:
                    fn = d["function"]
                    if "name" in fn:
                        calls[idx]["function"]["name"] += fn["name"]
                    if "arguments" in fn:
                        calls[idx]["function"]["arguments"] += fn["arguments"]
        except (KeyError, IndexError):
            pass
    return list(calls.values())


def safe_get(obj: Any, *keys: str | int, default: Any = None) -> Any:
    for k in keys:
        if obj is None:
            return default
        try:
            if isinstance(k, int):
                obj = obj[k]
            else:
                obj = obj[k]
        except (KeyError, IndexError, TypeError):
            return default
    return obj


def is_rate_limited(status: int) -> bool:
    return status == 429


def http_ok(status: int) -> bool:
    return 200 <= status < 300


def is_error(status: int) -> bool:
    return status >= 400
