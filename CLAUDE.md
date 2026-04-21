# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

LLM API Test Tool — a compatibility testing suite that probes any LLM API endpoint (OpenAI, Claude, Gemini, or proxy layers) and generates a markdown compatibility report. It tests 56+ features across multiple API formats.

## Tech Stack

- **Python 3.12+**
- **Package manager**: `uv` (see `pyproject.toml`, `uv.lock`)
- **HTTP client**: `httpx` (async)
- **WebSocket**: `websockets`
- **Config**: `pyyaml` for YAML provider configs

## Quick Start

```bash
# Single provider
uv run python main.py --base-url https://api.example.com --api-key sk-xxx --model gpt-4o

# Multiple providers from config
uv run python main.py --config providers.yaml

# Run specific test suites only
uv run python main.py --base-url https://... --api-key sk-xxx --suites openai_chat gemini

# Skip endpoint discovery phase
uv run python main.py --base-url https://... --api-key sk-xxx --skip-discovery

# Skip test asset downloads
uv run python main.py --base-url https://... --api-key sk-xxx --no-assets
```

Available suites: `openai_chat`, `openai_responses`, `openai_completions`, `claude_messages`, `gemini`, `endpoints`, `proxy`

## Architecture

### Entry Point: `main.py`
- CLI via `argparse`; supports `--config` YAML or inline `--base-url`/`--api-key`/`--model`
- Orchestrates a 5-phase pipeline: (1) endpoint discovery, (2) format detection, (3-4) test suites, (5) report generation
- Downloads test assets (`test.jpg`, `test.flac`, `test.pdf`) on first run

### Phase 1 — Discovery: `discovery.py`
- Probes ~20 API paths (GET/POST) to discover which endpoints exist
- Detects API format (openai, claude, gemini, openai+deepseek, unknown) from response body patterns

### Phase 2 — Format Detection: `discovery.py::detect_format()`
- Sends a minimal chat request and inspects the response structure

### Phase 3-4 — Test Suites: `tests/`
Each suite module exposes a `run_all(ctx)` async function. Suites:

| Module | Prefix | Coverage |
|--------|--------|----------|
| `openai_chat.py` | `A` | /v1/chat/completions — 56+ tests (core text, tool calling, structured output, vision, reasoning, caching, extensions, proxy fingerprinting) |
| `openai_responses.py` | `B` | /v1/responses API |
| `openai_completions.py` | `C` | /v1/completions (legacy) |
| `claude_messages.py` | `D` | /v1/messages (Claude format) |
| `gemini.py` | `E` | Gemini generateContent + Live API |
| `endpoints.py` | `F` | /v1/models, /v1/embeddings, /v1/images/generations, audio, files, batches, moderations |
| `proxy_fingerprint.py` | `G` | Proxy behavior detection (model routing, error compliance, header passthrough) |

### Test Infrastructure: `tests/base.py`
- `RunContext` — carries base_url, api_key, model, results list, discovered paths across phases
- `TestResult` — suite, name, status (PASS/FAIL/PARTIAL/SKIP/RATE_LIMITED/INFO), notes, timing
- HTTP helpers: `post_json`, `post_json_stream`, `get_json`, `post_multipart` with automatic 429 retry backoff (stepped delays: 1, 3, 10, 30, 60s)
- SSE parsing: `parse_sse_lines`, `assemble_sse_content`, `assemble_sse_tool_calls`

### Reporting: `reporter.py`
- Generates markdown report with compatibility summary table, endpoint discovery results, per-suite detail, and collapsible failure details
- Saves to `reports/report_{name}_{timestamp}.md`

### Config
- `providers.yaml` — multi-provider config (name, base_url, api_key, model). See `providers.yaml.example` for template.
- API keys read from config file or `OPENAI_API_KEY` env var

## Output Directories

- `logs/` — per-run log files
- `reports/` — generated markdown reports
- `assets/` — downloaded test assets (auto-populated)

## Key Patterns

- All test functions return `TestResult` objects; the runner handles aggregation
- Rate limiting is handled automatically with exponential backoff + cooldown logic
- Tests use semantic status: PASS, FAIL, PARTIAL, SKIP, RATE_LIMITED, INFO
- Adding a new test: create an async function in the appropriate suite module, add it to the `tests` list in `run_all()`, and ensure the suite prefix in `reporter.py` matches if needed
