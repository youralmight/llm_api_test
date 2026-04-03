"""
LLM API Test Tool — CLI entry point.

Usage:
  uv run python main.py --base-url https://... --api-key sk-xxx --model gpt-4o
  uv run python main.py --config providers.yaml
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import logging
import os
import sys
from pathlib import Path

import httpx
import yaml
from dotenv import load_dotenv

from discovery import scan_endpoints, detect_format
from reporter import generate_report, save_report
from tests.base import RunContext, Status
from tests import (
    openai_chat,
    openai_responses,
    openai_completions,
    claude_messages,
    gemini,
    endpoints,
    proxy_fingerprint,
)

LOGS_DIR = Path(__file__).parent / "logs"
ASSETS_DIR = Path(__file__).parent / "assets"

load_dotenv()


# ── Asset download ────────────────────────────────────────────────────────────

ASSETS = {
    "test.jpg": "https://http.cat/200",
    "test.flac": "https://github.com/openai/whisper/raw/main/tests/jfk.flac",
    "test.pdf": "https://pdfobject.com/pdf/sample.pdf",
}


async def ensure_assets() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(follow_redirects=True, timeout=60.0) as client:
        for filename, url in ASSETS.items():
            dest = ASSETS_DIR / filename
            if dest.exists():
                continue
            print(f"  Downloading {filename}...")
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    dest.write_bytes(resp.content)
                    print(f"  ✓ {filename} ({len(resp.content):,} bytes)")
                else:
                    print(f"  ✗ {filename}: HTTP {resp.status_code}")
            except Exception as exc:
                print(f"  ✗ {filename}: {exc}")


# ── Logging setup ─────────────────────────────────────────────────────────────

def setup_logging(name: str) -> logging.Logger:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_name = name.replace(" ", "_").replace("/", "_")
    log_file = LOGS_DIR / f"run_{safe_name}_{ts}.log"

    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)

    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(fh)

    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(ch)

    return logger


# ── Runner ────────────────────────────────────────────────────────────────────

async def run_provider(
    name: str,
    base_url: str,
    api_key: str,
    model: str,
    suites: list[str] | None = None,
    skip_discovery: bool = False,
) -> RunContext:
    ctx = RunContext(
        base_url=base_url,
        api_key=api_key,
        model=model,
        name=name,
    )

    log = logging.getLogger(__name__)
    print(f"\n{'='*60}")
    print(f"  Provider : {name}")
    print(f"  Base URL : {base_url}")
    print(f"  Model    : {model}")
    print(f"{'='*60}")

    # Phase 1: Scan endpoints
    if not skip_discovery:
        print("\n[Phase 1] Scanning endpoints...")
        await scan_endpoints(ctx)

    # Phase 2: Detect format
    print("\n[Phase 2] Detecting API format...")
    await detect_format(ctx)
    print(f"  Detected format: {ctx.detected_format}")

    all_suites = {
        "openai_chat": openai_chat.run_all,
        "openai_responses": openai_responses.run_all,
        "openai_completions": openai_completions.run_all,
        "claude_messages": claude_messages.run_all,
        "gemini": gemini.run_all,
        "endpoints": endpoints.run_all,
        "proxy": proxy_fingerprint.run_all,
    }

    run_suites = suites if suites else list(all_suites.keys())

    # Phase 3-4: Run test suites
    print("\n[Phase 3-4] Running test suites...")
    for suite_name in run_suites:
        if suite_name not in all_suites:
            print(f"  Unknown suite: {suite_name}")
            continue
        print(f"\n  >> Suite: {suite_name}")
        try:
            await all_suites[suite_name](ctx)
        except Exception as exc:
            log.error(f"Suite {suite_name} failed: {exc}", exc_info=True)
            print(f"  ERROR in suite {suite_name}: {exc}")

    # Summary
    print("\n[Summary]")
    total = sum(1 for r in ctx.results if r.status != Status.INFO)
    passed = sum(1 for r in ctx.results if r.status == Status.PASS)
    failed = sum(1 for r in ctx.results if r.status == Status.FAIL)
    partial = sum(1 for r in ctx.results if r.status == Status.PARTIAL)
    skipped = sum(1 for r in ctx.results if r.status == Status.SKIP)
    rate_lim = sum(1 for r in ctx.results if r.status == Status.RATE_LIMITED)
    print(f"  Total:        {total}")
    print(f"  ✅ Passed:    {passed}")
    print(f"  ❌ Failed:    {failed}")
    print(f"  ⚠️ Partial:   {partial}")
    print(f"  ⏭️ Skipped:   {skipped}")
    print(f"  🚫 Rate Lim: {rate_lim}")

    return ctx


# ── CLI ───────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="LLM API Test Tool — probe any LLM endpoint and generate a compatibility report"
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--config", metavar="FILE",
                      help="YAML config file with multiple providers")

    p.add_argument("--base-url", metavar="URL",
                   help="API base URL (e.g. https://api.openai.com)")
    p.add_argument("--api-key", metavar="KEY",
                   help="API key (or set OPENAI_API_KEY env var)")
    p.add_argument("--model", metavar="MODEL", default="gpt-4o",
                   help="Model name (default: gpt-4o)")
    p.add_argument("--name", metavar="NAME", default="",
                   help="Friendly name for this provider run")

    p.add_argument("--suites", metavar="SUITE", nargs="+",
                   choices=["openai_chat", "openai_responses", "openai_completions",
                            "claude_messages", "gemini", "endpoints", "proxy"],
                   help="Run only specific test suites")
    p.add_argument("--skip-discovery", action="store_true",
                   help="Skip endpoint discovery phase")
    p.add_argument("--no-assets", action="store_true",
                   help="Skip asset download")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="Verbose output")

    return p


async def main_async(args: argparse.Namespace) -> int:
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Download assets
    if not args.no_assets:
        print("\n[Assets] Checking test assets...")
        await ensure_assets()

    providers = []

    if args.config:
        config_path = Path(args.config)
        if not config_path.exists():
            print(f"Error: config file not found: {args.config}")
            return 1
        with open(config_path) as f:
            config = yaml.safe_load(f)
        for p in config.get("providers", []):
            providers.append({
                "name": p.get("name", p.get("base_url", "unknown")),
                "base_url": p["base_url"],
                "api_key": p.get("api_key") or os.getenv("OPENAI_API_KEY", ""),
                "model": p.get("model", "gpt-4o"),
            })
    else:
        if not args.base_url:
            print("Error: --base-url is required (or use --config)")
            return 1
        api_key = args.api_key or os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            print("Error: --api-key is required (or set OPENAI_API_KEY env var)")
            return 1
        providers.append({
            "name": args.name or args.base_url,
            "base_url": args.base_url,
            "api_key": api_key,
            "model": args.model,
        })

    for p in providers:
        name = p["name"]
        setup_logging(name)

        ctx = await run_provider(
            name=name,
            base_url=p["base_url"],
            api_key=p["api_key"],
            model=p["model"],
            suites=getattr(args, "suites", None),
            skip_discovery=getattr(args, "skip_discovery", False),
        )

        # Phase 5: Generate report
        print("\n[Phase 5] Generating report...")
        report = generate_report(ctx)
        report_path = save_report(ctx, report)
        print(f"  Report saved: {report_path}")

        # Also print to stdout if single provider
        if len(providers) == 1:
            print("\n" + "="*60)
            print(report)

    return 0


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    sys.exit(asyncio.run(main_async(args)))


if __name__ == "__main__":
    main()
