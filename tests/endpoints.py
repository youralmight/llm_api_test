"""
Test suite E: Other standalone endpoints — embeddings, TTS, STT, images, moderations.
"""
from __future__ import annotations
import asyncio

from pathlib import Path

from tests.base import (
    RunContext, TestResult, Status,
    post_json, post_multipart, get_json,
    safe_get, is_rate_limited, http_ok,
)

SUITE = "E Other Endpoints"
ASSETS = Path(__file__).parent.parent / "assets"


# ── E1. Models ────────────────────────────────────────────────────────────────

async def test_list_models(ctx: RunContext) -> TestResult:
    status, body, elapsed = await get_json(ctx, "/v1/models")
    if is_rate_limited(status):
        return TestResult(SUITE, "E1 GET /v1/models", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "E1 GET /v1/models", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    data = body.get("data", []) if isinstance(body, dict) else body
    if not isinstance(data, list) or len(data) == 0:
        return TestResult(SUITE, "E1 GET /v1/models", Status.FAIL,
                          notes="Empty or missing data array", elapsed_ms=elapsed)
    # Check each has an id field
    has_ids = all(isinstance(m, dict) and "id" in m for m in data)
    if not has_ids:
        return TestResult(SUITE, "E1 GET /v1/models", Status.PARTIAL,
                          notes=f"Some models missing id field, count={len(data)}", elapsed_ms=elapsed)
    return TestResult(SUITE, "E1 GET /v1/models", Status.PASS,
                      notes=f"{len(data)} models", elapsed_ms=elapsed)


# ── E2-E4. Embeddings ─────────────────────────────────────────────────────────

_EMBED_MODEL = "text-embedding-3-small"


async def test_embeddings_basic(ctx: RunContext) -> TestResult:
    body = {"model": _EMBED_MODEL, "input": "Hello world"}
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/embeddings", body)
    if is_rate_limited(status):
        return TestResult(SUITE, "E2 Embeddings basic", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "E2 Embeddings basic", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    embedding = safe_get(body_resp, "data", 0, "embedding") or []
    if not embedding or not isinstance(embedding, list):
        return TestResult(SUITE, "E2 Embeddings basic", Status.FAIL,
                          notes="data[0].embedding is not a list", elapsed_ms=elapsed)
    if len(embedding) < 100:
        return TestResult(SUITE, "E2 Embeddings basic", Status.FAIL,
                          notes=f"Embedding length={len(embedding)} < 100", elapsed_ms=elapsed)
    if not isinstance(embedding[0], float):
        return TestResult(SUITE, "E2 Embeddings basic", Status.FAIL,
                          notes=f"Embedding element type={type(embedding[0]).__name__}", elapsed_ms=elapsed)
    return TestResult(SUITE, "E2 Embeddings basic", Status.PASS,
                      notes=f"dim={len(embedding)}", elapsed_ms=elapsed)


async def test_embeddings_dimensions(ctx: RunContext) -> TestResult:
    body = {"model": _EMBED_MODEL, "input": "Hello world", "dimensions": 256}
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/embeddings", body)
    if not http_ok(status):
        return TestResult(SUITE, "E3 Embeddings dimensions", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    embedding = safe_get(body_resp, "data", 0, "embedding") or []
    if len(embedding) != 256:
        return TestResult(SUITE, "E3 Embeddings dimensions", Status.FAIL,
                          notes=f"Expected dim=256, got {len(embedding)}", elapsed_ms=elapsed)
    return TestResult(SUITE, "E3 Embeddings dimensions", Status.PASS,
                      notes=f"dim={len(embedding)}", elapsed_ms=elapsed)


async def test_embeddings_batch(ctx: RunContext) -> TestResult:
    body = {"model": _EMBED_MODEL, "input": ["Hello", "World"]}
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/embeddings", body)
    if not http_ok(status):
        return TestResult(SUITE, "E4 Embeddings batch", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    data = body_resp.get("data", []) if isinstance(body_resp, dict) else []
    if len(data) != 2:
        return TestResult(SUITE, "E4 Embeddings batch", Status.FAIL,
                          notes=f"Expected 2 embeddings, got {len(data)}", elapsed_ms=elapsed)
    return TestResult(SUITE, "E4 Embeddings batch", Status.PASS,
                      notes=f"count={len(data)}", elapsed_ms=elapsed)


# ── E5-E9. TTS ────────────────────────────────────────────────────────────────

async def _tts(ctx: RunContext, body: dict, timeout: float = 60.0):
    import httpx
    from tests.base import _build_headers
    url = ctx.base_url.rstrip("/") + "/v1/audio/speech"
    headers = _build_headers(ctx.api_key)
    import time
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            resp = await client.post(url, headers=headers, json=body, timeout=timeout)
        elapsed = (time.monotonic() - t0) * 1000
        return resp.status_code, resp.content, resp.headers.get("content-type", ""), elapsed
    except Exception as exc:
        return 0, b"", "", (time.monotonic() - t0) * 1000


async def test_tts_basic(ctx: RunContext) -> TestResult:
    status, content, ct, elapsed = await _tts(
        ctx, {"model": "tts-1", "input": "Hello test.", "voice": "alloy"}
    )
    if is_rate_limited(status):
        return TestResult(SUITE, "E5 TTS basic", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "E5 TTS basic", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    if not ct.startswith("audio/"):
        return TestResult(SUITE, "E5 TTS basic", Status.FAIL,
                          notes=f"Content-Type={ct!r}", elapsed_ms=elapsed)
    if len(content) < 1000:
        return TestResult(SUITE, "E5 TTS basic", Status.FAIL,
                          notes=f"Body too small: {len(content)} bytes", elapsed_ms=elapsed)
    return TestResult(SUITE, "E5 TTS basic", Status.PASS,
                      notes=f"Content-Type={ct}, {len(content)} bytes", elapsed_ms=elapsed)


async def test_tts_voices(ctx: RunContext) -> TestResult:
    voices = ["alloy", "nova", "echo", "shimmer", "onyx", "fable"]
    results = {}
    for voice in voices:
        status, content, ct, elapsed = await _tts(
            ctx, {"model": "tts-1", "input": "Hi.", "voice": voice}
        )
        results[voice] = (http_ok(status), len(content))
    failed = [v for v, (ok, _) in results.items() if not ok]
    if failed:
        return TestResult(SUITE, "E6 TTS voices", Status.FAIL,
                          notes=f"Failed voices: {failed}")
    return TestResult(SUITE, "E6 TTS voices", Status.PASS,
                      notes=f"All {len(voices)} voices OK")


async def test_tts_formats(ctx: RunContext) -> TestResult:
    formats = ["mp3", "wav", "opus", "flac", "pcm"]
    failed = []
    for fmt in formats:
        status, content, ct, elapsed = await _tts(
            ctx, {"model": "tts-1", "input": "Hi.", "voice": "alloy", "response_format": fmt}
        )
        if not http_ok(status) or len(content) < 100:
            failed.append(fmt)
    if failed:
        return TestResult(SUITE, "E7 TTS formats", Status.PARTIAL,
                          notes=f"Failed formats: {failed}")
    return TestResult(SUITE, "E7 TTS formats", Status.PASS,
                      notes=f"All {len(formats)} formats OK")


async def test_tts_speed(ctx: RunContext) -> TestResult:
    s1, c1, _, e1 = await _tts(
        ctx, {"model": "tts-1", "input": "Hello test.", "voice": "alloy", "speed": 0.5}
    )
    s2, c2, _, e2 = await _tts(
        ctx, {"model": "tts-1", "input": "Hello test.", "voice": "alloy", "speed": 2.0}
    )
    ok1 = http_ok(s1) and len(c1) > 1000
    ok2 = http_ok(s2) and len(c2) > 1000
    if not ok1 or not ok2:
        return TestResult(SUITE, "E8 TTS speed", Status.FAIL,
                          notes=f"speed=0.5: HTTP {s1}/{len(c1)}bytes, speed=2.0: HTTP {s2}/{len(c2)}bytes")
    return TestResult(SUITE, "E8 TTS speed", Status.PASS,
                      notes=f"0.5x: {len(c1)}b, 2.0x: {len(c2)}b")


async def test_tts_voice_instructions(ctx: RunContext) -> TestResult:
    status, _, _, elapsed = await _tts(
        ctx, {"model": "tts-1", "input": "Hello.", "voice": "alloy",
              "voice_instructions": "Speak slowly and clearly"}
    )
    if status in (400, 422):
        return TestResult(SUITE, "E9 TTS voice_instructions", Status.FAIL,
                          notes=f"HTTP {status} — rejected", elapsed_ms=elapsed)
    ok = http_ok(status)
    return TestResult(SUITE, "E9 TTS voice_instructions", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


# ── E10-E12. STT ──────────────────────────────────────────────────────────────

async def test_stt_basic(ctx: RunContext) -> TestResult:
    flac_path = ASSETS / "test.flac"
    if not flac_path.exists():
        return TestResult(SUITE, "E10 STT basic", Status.SKIP, notes="test.flac not found")
    status, body, elapsed = await post_multipart(
        ctx, "/v1/audio/transcriptions",
        files={"file": ("test.flac", flac_path.read_bytes(), "audio/flac")},
        data={"model": "whisper-1"},
    )
    if is_rate_limited(status):
        return TestResult(SUITE, "E10 STT basic", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "E10 STT basic", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = body.get("text", "") if isinstance(body, dict) else str(body)
    keywords = ["ask not", "country", "nation", "kennedy"]
    found = any(kw.lower() in text.lower() for kw in keywords)
    if not found:
        return TestResult(SUITE, "E10 STT basic", Status.FAIL,
                          notes=f"No keywords in transcription: {text[:200]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "E10 STT basic", Status.PASS,
                      notes=f"'{text[:100]}'", elapsed_ms=elapsed)


async def test_stt_language(ctx: RunContext) -> TestResult:
    flac_path = ASSETS / "test.flac"
    if not flac_path.exists():
        return TestResult(SUITE, "E11 STT language param", Status.SKIP, notes="test.flac not found")
    status, body, elapsed = await post_multipart(
        ctx, "/v1/audio/transcriptions",
        files={"file": ("test.flac", flac_path.read_bytes(), "audio/flac")},
        data={"model": "whisper-1", "language": "en"},
    )
    ok = http_ok(status)
    return TestResult(SUITE, "E11 STT language param", Status.PASS if ok else Status.FAIL,
                      notes=f"HTTP {status}", elapsed_ms=elapsed)


async def test_stt_srt_format(ctx: RunContext) -> TestResult:
    flac_path = ASSETS / "test.flac"
    if not flac_path.exists():
        return TestResult(SUITE, "E12 STT SRT format", Status.SKIP, notes="test.flac not found")
    status, body, elapsed = await post_multipart(
        ctx, "/v1/audio/transcriptions",
        files={"file": ("test.flac", flac_path.read_bytes(), "audio/flac")},
        data={"model": "whisper-1", "response_format": "srt"},
    )
    if not http_ok(status):
        return TestResult(SUITE, "E12 STT SRT format", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    text = body if isinstance(body, str) else str(body)
    if "-->" not in text:
        return TestResult(SUITE, "E12 STT SRT format", Status.FAIL,
                          notes=f"Not valid SRT (no -->): {text[:100]}", elapsed_ms=elapsed)
    return TestResult(SUITE, "E12 STT SRT format", Status.PASS,
                      notes=f"SRT format detected, {len(text)} chars", elapsed_ms=elapsed)


# ── E13. Images ───────────────────────────────────────────────────────────────

async def test_image_generation(ctx: RunContext) -> TestResult:
    body = {"prompt": "A red circle on white background", "n": 1, "model": "dall-e-3",
            "size": "1024x1024"}
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/images/generations", body, timeout=120.0)
    if is_rate_limited(status):
        return TestResult(SUITE, "E13 Image generation", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "E13 Image generation", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    data = body_resp.get("data", []) if isinstance(body_resp, dict) else []
    if not data:
        return TestResult(SUITE, "E13 Image generation", Status.FAIL,
                          notes="No data in response", elapsed_ms=elapsed)
    item = data[0] if isinstance(data, list) else {}
    has_url = bool(item.get("url"))
    has_b64 = bool(item.get("b64_json"))
    if not has_url and not has_b64:
        return TestResult(SUITE, "E13 Image generation", Status.FAIL,
                          notes="Neither url nor b64_json in response", elapsed_ms=elapsed)
    return TestResult(SUITE, "E13 Image generation", Status.PASS,
                      notes=f"has_url={has_url} has_b64={has_b64}", elapsed_ms=elapsed)


# ── E14. Moderations ─────────────────────────────────────────────────────────

async def test_moderations(ctx: RunContext) -> TestResult:
    body = {"input": "I love puppies", "model": "omni-moderation-latest"}
    status, body_resp, elapsed, _ = await post_json(ctx, "/v1/moderations", body)
    if is_rate_limited(status):
        return TestResult(SUITE, "E14 Moderations", Status.RATE_LIMITED)
    if not http_ok(status):
        return TestResult(SUITE, "E14 Moderations", Status.FAIL,
                          notes=f"HTTP {status}", elapsed_ms=elapsed)
    results = body_resp.get("results", []) if isinstance(body_resp, dict) else []
    if not results:
        return TestResult(SUITE, "E14 Moderations", Status.FAIL,
                          notes="No results in response", elapsed_ms=elapsed)
    r = results[0]
    if "flagged" not in r or not isinstance(r["flagged"], bool):
        return TestResult(SUITE, "E14 Moderations", Status.FAIL,
                          notes=f"flagged field wrong: {r.get('flagged')}", elapsed_ms=elapsed)
    if "categories" not in r:
        return TestResult(SUITE, "E14 Moderations", Status.FAIL,
                          notes="categories field absent", elapsed_ms=elapsed)
    return TestResult(SUITE, "E14 Moderations", Status.PASS,
                      notes=f"flagged={r['flagged']}", elapsed_ms=elapsed)


# ── Runner ────────────────────────────────────────────────────────────────────

async def run_all(ctx: RunContext, test_filter: list[str] | None = None) -> None:
    tests = [
        test_list_models,
        test_embeddings_basic,
        test_embeddings_dimensions,
        test_embeddings_batch,
        test_tts_basic,
        test_tts_voices,
        test_tts_formats,
        test_tts_speed,
        test_tts_voice_instructions,
        test_stt_basic,
        test_stt_language,
        test_stt_srt_format,
        test_image_generation,
        test_moderations,
    ]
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
