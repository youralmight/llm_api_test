"""
Markdown report generation.
"""
from __future__ import annotations

import datetime
from collections import defaultdict
from pathlib import Path

from tests.base import RunContext, TestResult, Status

REPORTS_DIR = Path(__file__).parent / "reports"


def _counts(results: list[TestResult]) -> dict:
    c = defaultdict(int)
    for r in results:
        if r.status == Status.INFO:
            continue
        c["total"] += 1
        if r.status == Status.PASS:
            c["pass"] += 1
        elif r.status == Status.FAIL:
            c["fail"] += 1
        elif r.status == Status.PARTIAL:
            c["partial"] += 1
        elif r.status == Status.SKIP:
            c["skip"] += 1
        elif r.status == Status.RATE_LIMITED:
            c["rate_limited"] += 1
    return dict(c)


def _suite_counts(results: list[TestResult], suite_prefix: str) -> tuple[int, int]:
    """Returns (passed, total) for results matching suite_prefix."""
    suite_results = [r for r in results if r.suite.startswith(suite_prefix)
                     and r.status != Status.INFO]
    passed = sum(1 for r in suite_results if r.status == Status.PASS)
    return passed, len(suite_results)


def _compatibility_emoji(passed: int, total: int) -> str:
    if total == 0:
        return "⏭️ Skip"
    ratio = passed / total
    if ratio >= 0.9:
        return "✅ Full"
    if ratio >= 0.5:
        return "⚠️ Partial"
    return "❌ None"


def _get_info(results: list[TestResult], name_fragment: str) -> str:
    for r in results:
        if name_fragment.lower() in r.name.lower():
            return r.notes
    return "—"


def generate_report(ctx: RunContext) -> str:
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c = _counts(ctx.results)

    lines = [
        "# LLM API Test Report",
        "",
        f"**Endpoint**: {ctx.base_url}",
        f"**Model**: {ctx.model}",
        f"**Time**: {ts}",
        f"**Total Tests**: {c.get('total', 0)} | "
        f"**Passed**: {c.get('pass', 0)} | "
        f"**Failed**: {c.get('fail', 0)} | "
        f"**Partial**: {c.get('partial', 0)} | "
        f"**Skipped**: {c.get('skip', 0)} | "
        f"**Rate Limited**: {c.get('rate_limited', 0)}",
        "",
        "---",
        "",
        "## API Compatibility Summary",
        "",
        "| API Format | Compatibility | Score |",
        "|------------|---------------|-------|",
    ]

    suites = [
        ("OpenAI /v1/chat/completions", "A /v1/chat/completions"),
        ("OpenAI /v1/responses", "B /v1/responses"),
        ("Claude /v1/messages", "C /v1/messages"),
        ("Gemini generateContent", "D Gemini"),
        ("Other Endpoints", "E Other"),
    ]
    for label, prefix in suites:
        passed, total = _suite_counts(ctx.results, prefix)
        emoji = _compatibility_emoji(passed, total)
        lines.append(f"| {label} | {emoji} | {passed}/{total} |")

    lines += [
        "",
        "---",
        "",
        "## Model Transparency",
        "",
        "| Check | Result |",
        "|-------|--------|",
        f"| Requested model | `{ctx.model}` |",
        f"| Detected format | `{ctx.detected_format}` |",
    ]

    # Model transparency from proxy fingerprint
    transparency_note = _get_info(ctx.results, "Model name transparency")
    what_are_you = _get_info(ctx.results, "What are you")
    lines += [
        f"| Model transparency | {transparency_note} |",
        f"| \"What are you?\" | {what_are_you[:200] if what_are_you else '—'} |",
        "",
        "---",
        "",
    ]

    # Discovered endpoints
    if ctx.discovered_paths:
        lines += [
            "## Endpoint Discovery",
            "",
            "| Path | HTTP Status |",
            "|------|------------|",
        ]
        for path, status in sorted(ctx.discovered_paths.items()):
            ok = "✅" if 200 <= status < 300 else ("❌" if status >= 400 else "⚠️" if status == 0 else "🔄")
            lines.append(f"| `{path}` | {ok} {status} |")
        lines += ["", "---", ""]

    # Results by suite
    suites_present = sorted(set(r.suite for r in ctx.results))
    for suite in suites_present:
        suite_results = [r for r in ctx.results if r.suite == suite]
        lines += [
            f"## {suite}",
            "",
            "| # | Test | Status | Notes |",
            "|---|------|--------|-------|",
        ]
        for i, r in enumerate(suite_results, 1):
            notes = r.notes.replace("|", "\\|").replace("\n", " ")[:200]
            timing = f" ({r.elapsed_ms:.0f}ms)" if r.elapsed_ms > 0 else ""
            lines.append(f"| {i} | {r.name} | {r.status.value} | {notes}{timing} |")
        lines += ["", "---", ""]

    # Detailed failures
    failures = [r for r in ctx.results if r.status in (Status.FAIL, Status.PARTIAL)]
    if failures:
        lines += [
            "## Detailed Failures",
            "",
        ]
        for r in failures:
            lines += [
                f"<details>",
                f"<summary>[{r.status.value}] {r.suite} — {r.name}</summary>",
                "",
                f"**Notes:** {r.notes}",
                "",
            ]
            if r.request_body:
                import json
                lines += [
                    "**Request:**",
                    "```json",
                    json.dumps(r.request_body, indent=2)[:500],
                    "```",
                    "",
                ]
            lines += ["</details>", ""]

    # Not implemented section
    lines += [
        "---",
        "",
        "## Not Implemented (Intentionally Excluded)",
        "",
        "| Feature | Reason |",
        "|---------|--------|",
        "| Claude computer use tool | Requires real display environment |",
        "| OpenAI Realtime API (WebSocket) | Different protocol, out of scope |",
        "| Chat completions audio output | Narrow model support |",
        "| Cohere /v2/chat | Not mainstream enough for this suite |",
        "| Gemini Live API (beyond connection probe) | WebSocket session complexity |",
        "",
    ]

    return "\n".join(lines)


def save_report(ctx: RunContext, report: str) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_name = ctx.name.replace(" ", "_").replace("/", "_")
    path = REPORTS_DIR / f"report_{safe_name}_{ts}.md"
    path.write_text(report, encoding="utf-8")
    return path
