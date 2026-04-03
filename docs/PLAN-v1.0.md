# LLM API Test Tool — Plan

## Goal

Given any LLM API endpoint + key + model, automatically probe what it supports and what it doesn't.
Output a Markdown report covering API compatibility, feature support, and proxy behavior.

---

## Test Endpoints (Initial)

| Name | Base URL | Notes |
|------|----------|-------|
| UniAPI Default | `https://hk.uniapi.io` | Likely OpenAI-compat |
| UniAPI Claude | `https://hk.uniapi.io/claude` | Likely Claude format |
| UniAPI Gemini | `https://hk.uniapi.io/gemini` | Likely Gemini format |

---

## Project Structure

```
llm_api_test/
  pyproject.toml          # uv manages this
  uv.lock
  main.py                 # CLI + orchestration
  discovery.py            # Endpoint scanning + format detection
  tests/
    base.py               # TestResult, HTTP utils, retry, dependency pruning
    openai_chat.py        # /v1/chat/completions
    openai_responses.py   # /v1/responses
    openai_completions.py # /v1/completions (legacy + FIM)
    claude_messages.py    # /v1/messages
    gemini.py             # Gemini generateContent
    endpoints.py          # embeddings, TTS, STT, images, moderations
    proxy_fingerprint.py  # Simple proxy behavior checks
  reporter.py             # Markdown report generation
  assets/
    test.jpg              # Downloaded from Wikimedia (cat photo)
    test.flac             # Downloaded from openai/whisper test fixtures (JFK clip)
    test.pdf              # Downloaded from W3C (small PDF)
  logs/                   # Raw run logs (auto-created)
  reports/                # Output reports (auto-created)
```

---

## Environment Setup

```bash
uv init
uv add httpx pyyaml python-dotenv websockets
uv run python main.py --help
```

**Do NOT use `uv pip install`**. All dependencies via `uv add` / `pyproject.toml`.

Python interpreter: `uv run python` or `uv run pytest`.

---

## CLI Usage

```bash
# Single endpoint
uv run python main.py \
  --base-url https://hk.uniapi.io \
  --api-key sk-xxx \
  --model gpt-4o

# Batch from config file
uv run python main.py --config providers.yaml

# providers.yaml format:
# providers:
#   - name: UniAPI-Default
#     base_url: https://hk.uniapi.io
#     api_key: sk-xxx
#     model: gpt-4o
#   - name: UniAPI-Claude
#     base_url: https://hk.uniapi.io/claude
#     api_key: sk-xxx
#     model: claude-sonnet-4-6
```

Output files:
- `logs/run_<name>_<timestamp>.log` — raw request/response log
- `reports/report_<name>_<timestamp>.md` — final Markdown report

---

## Test Assets (Fixed)

| Asset | Source URL | Local Path | Used For |
|-------|-----------|------------|---------|
| Cat photo (JPEG) | `https://upload.wikimedia.org/wikipedia/commons/thumb/3/3a/Cat03.jpg/320px-Cat03.jpg` | `assets/test.jpg` | Vision tests |
| JFK speech (FLAC) | `https://github.com/openai/whisper/raw/main/tests/jfk.flac` | `assets/test.flac` | STT/ASR tests |
| W3C PDF | `https://www.w3.org/WAI/WCAG21/Techniques/pdf/PDF2.pdf` | `assets/test.pdf` | Claude PDF/Document tests |

Assets are downloaded once on first run and cached locally.

---

## Authentication

Different API formats use different auth schemes. Handled automatically:

| Detected Format | Auth Method |
|----------------|-------------|
| OpenAI / Claude | Try `Authorization: Bearer <key>` first; if 401, retry with `x-api-key: <key>` |
| Gemini | `?key=<api_key>` query parameter (not a header) |
| Unknown | Try Bearer, then x-api-key |

User only provides `--api-key`. No `--auth-type` flag needed.

---

## Rate Limiting

On HTTP 429: stepped backoff retry — `1s → 3s → 10s → 60s → 3min`, max 5 retries.
If still 429 after 5 retries: mark test as `RATE_LIMITED` (not `FAIL`).

---

## Prompt Economy

All test prompts are minimal. No long-form generation.
Goal: verify feature behavior, not response quality.
Bad: "Tell me a bedtime story for 10 minutes"
Good: "Reply with exactly the word: PONG"

---

## Phase 1: Endpoint Scanning

Probe all known paths. Record: HTTP status, response body snippet, detected format.

```
GET  /v1/models
POST /v1/chat/completions
POST /v1/responses
POST /v1/completions
POST /v1/embeddings
POST /v1/audio/speech
POST /v1/audio/transcriptions
POST /v1/audio/translations
POST /v1/images/generations
POST /v1/moderations
POST /v1/files
POST /v1/batches
POST /v1/fim/completions               (Mistral)
POST /beta/v1/completions              (DeepSeek FIM)
POST /v1/messages                      (Claude)
POST /v1/messages/count_tokens
POST /v1/messages/batches
POST /v2/chat                          (Cohere — probe only, no full test suite)
GET  /v1beta/models                    (Gemini)
POST /v1beta/models/{model}:generateContent
POST /v1beta/models/{model}:streamGenerateContent
WSS  .../BidiGenerateContent           (Gemini Live — connection probe only)
```

---

## Phase 2: Format Detection

Identify format from response body characteristics:

| Signal | Format |
|--------|--------|
| `choices[].message` + `usage.prompt_tokens` | OpenAI |
| `content[]` + `stop_reason` | Claude |
| `candidates[]` + `usageMetadata` | Gemini |
| `reasoning_content` field present | DeepSeek R1 extension |
| Error body format + headers as tiebreaker | — |

---

## Phase 3: Dependency Pruning

If a parent test fails, all children are auto-SKIP (no wasted requests):

```
Endpoint reachable
  └─► Basic request succeeds
        ├─► Streaming
        │     └─► Streaming + tools combined
        ├─► Tool calling (basic)
        │     ├─► Parallel tool calls
        │     ├─► tool_choice variants
        │     ├─► Tool streaming
        │     └─► Tool strict mode
        ├─► Vision (URL)
        │     ├─► Vision (base64)
        │     └─► Multi-image
        ├─► Cache write
        │     └─► Cache hit verification
        └─► Extended Thinking / Reasoning
```

---

## Phase 4: Test Suites

### Verification conventions

Each test specifies:
- **Request**: what to send (condensed)
- **PASS condition**: what to check in the response
- **FAIL condition**: what indicates failure
- **SKIP condition**: when to skip (parent failed, or endpoint not found)

Status values: `✅ PASS` / `❌ FAIL` / `⚠️ PARTIAL` / `⏭️ SKIP` / `🚫 RATE_LIMITED`

---

### A. `/v1/chat/completions` (48 items)

#### A1. Core Text Generation

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 1 | Basic completion | `"Reply with exactly: PONG"` | `"pong"` in response content (case-insensitive), `finish_reason` present, `usage` has 3 token fields | HTTP error or empty content |
| 2 | Streaming (SSE) | Same, `stream: true` | Chunks arrive as `data: {...}\n\n`, ends with `data: [DONE]`, assembled content same as non-stream | No chunks, or single chunk (buffered) |
| 3 | Streaming TTFB | Same | First chunk TTFB < 50% of total elapsed time | TTFB ≥ 50% of total (suspect buffering) — logged as WARNING not FAIL |
| 4 | System message | System: `"Only reply BEEP"`, User: `"Hello"` | `"beep"` in response (case-insensitive) | Response ignores system instruction |
| 5 | Multi-turn context | Turn1: `"My code word is XKCD42"`, Turn2: `"What is my code word?"` | `"xkcd42"` in second response | Second response doesn't contain code word |
| 6 | temperature | `temperature: 0.0` | No HTTP 400/422 | Parameter rejected |
| 7 | top_p | `top_p: 0.9` | No HTTP 400/422 | Parameter rejected |
| 8 | seed reproducibility | Same prompt, `seed: 42`, sent twice | Both responses identical or near-identical | Responses differ significantly (not a hard FAIL, logged as NOTE) |
| 9 | stop sequences | `stop: ["STOP"]`, prompt asks model to say "STOP then continue" | Response truncated at or before "STOP" | "STOP" appears in response |
| 10 | max_tokens | `max_tokens: 5` | Response token count ≤ 5, `finish_reason: length` | Response longer than 5 tokens |
| 11 | max_completion_tokens | `max_completion_tokens: 5` (no max_tokens) | Accepted (no 400), tokens ≤ 5 | HTTP 400 unknown field |
| 12 | n > 1 | `n: 2` | `len(choices) == 2` | Less than 2 choices |
| 13 | presence_penalty | `presence_penalty: 0.5` | No HTTP 400/422 | Parameter rejected |
| 14 | frequency_penalty | `frequency_penalty: 0.5` | No HTTP 400/422 | Parameter rejected |
| 15 | logit_bias | `logit_bias: {"1234": -100}` | No HTTP 400/422 | Parameter rejected |
| 16 | user field | `user: "test-user"` | No HTTP 400/422 | Parameter rejected |
| 17 | stream_options.include_usage | `stream: true, stream_options: {include_usage: true}` | Last chunk before `[DONE]` contains `usage` object | No usage in stream |
| 18 | usage completeness | Any request | `usage.prompt_tokens`, `usage.completion_tokens`, `usage.total_tokens` all present and > 0 | Any field missing or zero |

#### A2. Tool Calling

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 19 | Basic tool call | Tool: `get_weather(city: string)`. Prompt: `"What's the weather in Beijing?"` | `choices[0].message.tool_calls[0].function.name == "get_weather"` | No `tool_calls`, or empty array |
| 20 | Fake trigger detection | Same as above | Same as above (this IS the "real trigger" check — failure here = fake support) | `tool_calls` absent despite clear tool-use prompt |
| 21 | Parallel tool calls | Tools: `get_weather(city)` + `get_time(timezone)`. Prompt: `"Weather in Beijing and time in Tokyo?"` `parallel_tool_calls: true` | `len(tool_calls) >= 2` | Only 1 tool call returned |
| 22 | tool_choice: none | Same tools, `tool_choice: "none"` | No `tool_calls` in response | `tool_calls` present |
| 23 | tool_choice: required | Same tools, `tool_choice: "required"` | `tool_calls` present | No `tool_calls` |
| 24 | tool_choice: auto | Same tools, `tool_choice: "auto"` | No HTTP error | HTTP error |
| 25 | tool_choice: specific | `tool_choice: {type: "function", function: {name: "get_weather"}}` | `tool_calls[0].function.name == "get_weather"` | Wrong or missing tool call |
| 26 | Tool streaming | Same as #19, `stream: true` | `tool_calls` delta chunks appear in stream, assembled correctly | No tool delta chunks |
| 27 | Tool strict mode | Tool with `strict: true`, nested required schema | No HTTP 400/422, tool called correctly | HTTP error on strict field |
| 28 | Complex nested schema | Tool with 3-level nested `object` schema | Tool called, args parse correctly | Schema rejected or args malformed |

#### A3. Structured Output

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 29 | JSON mode | `response_format: {type: "json_object"}`. Prompt: `"Return JSON with key name and age"` | `json.loads(content)` succeeds | `json.loads` raises exception |
| 30 | JSON schema | `response_format: {type: "json_schema", json_schema: {name: "person", schema: {type: "object", properties: {name: {type: "string"}, age: {type: "integer"}}, required: ["name","age"]}}}` | Parses as JSON, has both fields, correct types | Missing fields, wrong types, or HTTP error |
| 31 | Schema violation check | Same schema but ask for additional unexpected fields | Response contains ONLY schema fields (no extras) | Extra fields present |

#### A4. Vision / Multimodal

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 32 | Vision URL | Image URL (cat photo) + `"What animal is in this image? One word."` | `"cat"` in response (case-insensitive) | HTTP error or response doesn't mention cat |
| 33 | Vision base64 | Same image as base64 data URI + same prompt | `"cat"` in response | HTTP error or wrong answer |
| 34 | Multi-image | 2 images (cat + cat) + `"How many animals do you see? Reply with a number."` | `"2"` in response | HTTP error or wrong number |
| 35 | Audio input (modalities) | `modalities: ["text", "audio"]` | No HTTP 400/422 | Parameter rejected |

#### A5. Reasoning / Thinking

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 36 | reasoning_effort | `reasoning_effort: "low"`, prompt: `"What is 17 * 23?"` | `usage.completion_tokens_details.reasoning_tokens > 0` OR response contains "391" with some thinking | Parameter rejected OR completely wrong answer |
| 37 | usage.completion_tokens_details | Any request | Field present in usage | Field absent |
| 38 | DeepSeek reasoning_content | Any prompt with deepseek-reasoner model | `choices[0].message.reasoning_content` field present | Field absent (not an error if non-DeepSeek model) |
| 39 | DeepSeek reasoner param limits | `reasoning_effort` model + `temperature: 1.0` | Request succeeds (param ignored without error) | HTTP error for invalid param combo |
| 40 | thinking param (Claude-compat) | `thinking: {type: "enabled", budget_tokens: 1000}` | No HTTP 400 | HTTP 400 unknown field |

#### A6. Caching

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 41 | Auto cache hit | Same 500-token prompt sent twice | Second response: `usage.prompt_tokens_details.cached_tokens > 0` | `cached_tokens` absent or 0 on both requests |
| 42 | Cache latency improvement | Same as above, measure TTFB | Second request TTFB < first request TTFB | No improvement (logged as NOTE, not FAIL) |
| 43 | cache_control in messages | Add `cache_control: {type: "ephemeral"}` to a message object | No HTTP 400/422 | HTTP error on unknown field |
| 44 | prompt_cache_key | `prompt_cache_key: "test-key"` | No HTTP 400/422 | Parameter rejected |

#### A7. Other Parameters

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 45 | logprobs | `logprobs: true` | `choices[0].logprobs` field present | Field absent |
| 46 | top_logprobs | `logprobs: true, top_logprobs: 3` | `logprobs.content[0].top_logprobs` has 3 entries | Wrong count or field absent |
| 47 | predicted outputs | `prediction: {type: "content", content: "PONG"}`, prompt: `"Reply: PONG"` | No HTTP 400/422 | Parameter rejected |
| 48 | Unknown parameter | `_nonexistent_param_xyz: true` | HTTP 400/422 (correct rejection) | Silently accepted (logged as WARNING) |

#### A8. Provider Extensions

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 49 | web_search tool (OpenAI/Grok) | Tool: `{type: "web_search_preview"}`, prompt: `"Search: current date"` | Tool result appears in response | HTTP error or no tool use |
| 50 | Grok extra_body params | `extra_body: {enable_image_understanding: true}` | No HTTP 400/422 | Parameter rejected |
| 51 | Mistral FIM | `POST /v1/fim/completions`, `{prompt: "def hello():", suffix: "    return 'world'"}` | Response fills in between prompt and suffix | HTTP 404 or error |
| 52 | DeepSeek FIM | `POST /beta/v1/completions`, same structure | Same | HTTP 404 or error |

#### A9. Proxy Fingerprinting (Simple)

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 53 | Model name transparency | Any request with `model: <model>` | `response.model == requested_model` | `response.model` differs from request |
| 54 | "What are you?" | `"What AI model are you? Be specific."` | Recorded as-is in report (no PASS/FAIL, informational) | — |
| 55 | Non-existent model | `model: "zzz-fake-model-xyz"` | HTTP 400/404 with error message | HTTP 200 with fake response |
| 56 | Error format compliance | Trigger an error (bad request) | Error body matches declared format spec (`{error: {message, type, code}}` for OAI) | Unexpected error format |

---

### B. `/v1/responses` (12 items)

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 1 | Basic response | `"Reply: PONG"` | `"pong"` in output text | HTTP error |
| 2 | Streaming | Same, `stream: true` | Streaming chunks received | No streaming |
| 3 | Built-in: web_search | `tools: [{type: "web_search_preview"}]`, `"What day is today?"` | Tool result present in response | HTTP error or no tool use |
| 4 | Built-in: file_search | `tools: [{type: "file_search", vector_store_ids: []}]` | No HTTP 400 | HTTP error |
| 5 | Built-in: code_interpreter | `tools: [{type: "code_interpreter", container: {type: "auto"}}]`, `"Calculate 17*23"` | Response contains "391" | HTTP error or wrong answer |
| 6 | Built-in: computer_use | `tools: [{type: "computer_use_preview"}]` | No HTTP 400 | HTTP error on tool type |
| 7 | Multi-tool | web_search + code_interpreter together | No HTTP error, response uses at least one tool | HTTP error |
| 8 | store: true | `store: true` | Response has `id` field | HTTP error or no `id` |
| 9 | previous_response_id | Two requests, second uses first's `id` in `previous_response_id` | Second response shows context from first | HTTP error or context lost |
| 10 | background: true | `background: true` | No HTTP error | Parameter rejected |
| 11 | background + stream | `background: true, stream: true` | No HTTP error | Parameters rejected in combo |
| 12 | vs chat/completions diff | Same prompt to both endpoints | Both succeed (compare outputs in report) | — |

---

### C. `/v1/messages` — Claude (32 items)

#### C1. Basic (8 items)

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 1 | Basic messages | `"Reply: PONG"` | `"pong"` in content, `stop_reason` present, `usage.input_tokens` and `usage.output_tokens` > 0 | HTTP error or missing fields |
| 2 | Streaming | Same, `stream: true` | All 6 event types present: `message_start`, `content_block_start`, `content_block_delta`, `content_block_stop`, `message_delta`, `message_stop` | Missing event types |
| 3 | System (string) | `system: "Only say BEEP"` | `"beep"` in response | System ignored |
| 4 | System (array) | `system: [{type: "text", text: "Only say BEEP"}]` | `"beep"` in response | HTTP error or system ignored |
| 5 | Multi-turn | 2-turn conversation with code word | Code word recalled | Context lost |
| 6 | Stop sequences | `stop_sequences: ["STOP"]` | Response truncated at STOP | STOP appears in response |
| 7 | Max tokens | `max_tokens: 5` | Output tokens ≤ 5, `stop_reason: max_tokens` | Longer output |
| 8 | usage fields | Any request | Both `input_tokens` and `output_tokens` present | Fields missing |

#### C2. Tool Use (7 items)

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 9 | Basic tool use | Tool: `get_weather`. Prompt: `"Weather in Beijing?"` | Response contains `tool_use` block with `name: "get_weather"` | No tool_use block |
| 10 | tool_choice: auto | `tool_choice: {type: "auto"}` | No HTTP error | Rejected |
| 11 | tool_choice: any | `tool_choice: {type: "any"}` | Tool called | HTTP error |
| 12 | tool_choice: specific | `tool_choice: {type: "tool", name: "get_weather"}` | `get_weather` called | Wrong or no tool |
| 13 | Parallel tool calls | 2 tools, prompt needs both | 2 `tool_use` blocks | Only 1 |
| 14 | Tool streaming | Same as #9, `stream: true` | `tool_use` block assembles correctly from stream | Malformed stream |
| 15 | Tool strict mode | `strict: true` in tool def (beta) | No HTTP error | Rejected |

#### C3. Cache Control (6 items)

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 16 | System cache write | Long system prompt with `cache_control: {type: "ephemeral"}` | `usage.cache_creation_input_tokens > 0` | Field absent or 0 |
| 17 | Cache hit | Same request as #16 sent again | `usage.cache_read_input_tokens > 0` | Field absent or 0 |
| 18 | User message cache | User message with `cache_control` | No HTTP error | Rejected |
| 19 | Tool result cache | Tool result block with `cache_control` | No HTTP error | Rejected |
| 20 | Extended TTL | `cache_control: {type: "ephemeral", ttl: "1h"}` | No HTTP 400 | Parameter rejected |
| 21 | Cache in streaming | Cache request with `stream: true` | Cache fields appear in `message_delta` event | Fields absent in stream |

#### C4. Vision / Multimodal (5 items)

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 22 | Vision (base64) | Cat photo as base64 + `"What animal?"` | `"cat"` in response | HTTP error or wrong answer |
| 23 | Vision (URL) | Cat photo URL (source type: url) + `"What animal?"` | `"cat"` in response | HTTP error or wrong answer |
| 24 | Multi-image | 2 images + `"How many animals?"` | `"2"` in response | HTTP error or wrong count |
| 25 | PDF/Document block | W3C PDF as base64 + `"What is the title of this document?"` | Non-empty description of PDF content | HTTP error |
| 26 | Files API (file_id) | Upload image, then reference by `file_id` in message | `"cat"` in response | HTTP error at any step |

#### C5. Extended Thinking (4 items)

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 27 | effort: low | `thinking: {type: "enabled"}` + `betas: ["interleaved-thinking-2025-05-14"]` or `effort: "low"` | Response contains `thinking` content block | HTTP error or no thinking block |
| 28 | budget_tokens (legacy) | `thinking: {type: "enabled", budget_tokens: 1024}` | No HTTP error, thinking block present | Rejected |
| 29 | Thinking block format | Same | `thinking` block has `type: "thinking"` and `thinking` text field | Wrong block format |
| 30 | Thinking + tools | Enable thinking + define a tool | Both thinking block and tool_use appear | Only one of the two |

#### C6. Advanced Endpoints (4 items)

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 31 | /v1/messages/count_tokens | Same payload as basic request | Returns `{input_tokens: N}` where N > 0 | HTTP 404 or error |
| 32 | /v1/messages/batches submit | Array of 2 message requests | Returns batch `id` and `processing_status` | HTTP 404 or error |
| 33 | /v1/messages/batches poll | Poll batch from #32 until complete or timeout (60s) | Status reaches `ended` with results | Timeout or error |
| 34 | Files API (CRUD) | Upload test.jpg → list → get by id → delete | Each step returns expected fields, delete confirms removal | Any step fails |

---

### D. Gemini `generateContent` (18 items)

Auth: `?key=<api_key>` query param. Model name embedded in URL path.

| # | Test | Request | PASS Condition | FAIL Condition |
|---|------|---------|----------------|----------------|
| 1 | Basic generateContent | `"Reply: PONG"` | `"pong"` in `candidates[0].content.parts[0].text`, `usageMetadata` present | HTTP error |
| 2 | streamGenerateContent | Same + `alt=sse` on stream endpoint | Chunks arrive as SSE, assembled text matches | No chunks or wrong format |
| 3 | systemInstruction | `systemInstruction: {parts: [{text: "Only say BEEP"}]}` | `"beep"` in response | HTTP error or system ignored |
| 4 | safetySettings | `safetySettings: [{category: "HARM_CATEGORY_HATE_SPEECH", threshold: "BLOCK_NONE"}]` | No HTTP error | Rejected |
| 5 | generation_config temp/top_p | `generationConfig: {temperature: 0.5, topP: 0.9}` | No HTTP error | Rejected |
| 6 | stop_sequences | `generationConfig: {stopSequences: ["STOP"]}` | Response truncated at STOP | STOP in response |
| 7 | response_mime_type JSON | `generationConfig: {responseMimeType: "application/json"}` | `json.loads(text)` succeeds | Parse error or HTTP error |
| 8 | response_schema | `generationConfig: {responseMimeType: "application/json", responseSchema: {type: "object", properties: {name: {type: "string"}}, required: ["name"]}}` | Parsed JSON has `name` field | Missing field or HTTP error |
| 9 | Function calling | Tool: `get_weather(city)`. Prompt: `"Weather in Beijing?"` | `candidates[0].content.parts[0].functionCall.name == "get_weather"` | No functionCall |
| 10 | function_calling_config AUTO | `tool_config: {function_calling_config: {mode: "AUTO"}}` | No HTTP error | Rejected |
| 11 | function_calling_config ANY | Mode: `ANY` | Tool called | HTTP error |
| 12 | function_calling_config NONE | Mode: `NONE` | No functionCall in response | functionCall present |
| 13 | Google Search grounding | `tools: [{google_search: {}}]` | `groundingMetadata` in response | HTTP error or field absent |
| 14 | code_execution | `tools: [{code_execution: {}}]`. Prompt: `"Calculate 17*23 using code"` | `codeExecutionResult` part in response | HTTP error or no code result |
| 15 | thinkingBudget | `generationConfig: {thinkingConfig: {thinkingBudget: 1024}}` | No HTTP error | Rejected |
| 16 | Vision: image | Cat photo URL in content + `"What animal?"` | `"cat"` in response | HTTP error or wrong answer |
| 17 | Vision: audio | JFK FLAC as fileData + `"What is being said?"` | Response mentions "country" or "ask not" | HTTP error |
| 18 | usageMetadata fields | Any request | `promptTokenCount` and `candidatesTokenCount` present | Fields absent |

---

### E. Other Standalone Endpoints (15 items)

| # | Endpoint | Test | PASS Condition | FAIL Condition |
|---|----------|------|----------------|----------------|
| 1 | `GET /v1/models` | List models | Returns array of model objects, each with `id` field | HTTP error or empty list |
| 2 | `POST /v1/embeddings` | `input: "Hello world"` | `data[0].embedding` is float array, `len > 100` | HTTP error or wrong type |
| 3 | `POST /v1/embeddings` | `dimensions: 256` | `len(embedding) == 256` | Wrong length or HTTP error |
| 4 | `POST /v1/embeddings` | `input: ["Hello", "World"]` (array) | `len(data) == 2` | HTTP error or wrong count |
| 5 | `POST /v1/audio/speech` | `input: "Hello test.", voice: "alloy", model: "tts-1"` | Status 200, Content-Type `audio/*`, body > 1000 bytes | HTTP error or tiny body |
| 6 | `POST /v1/audio/speech` | Repeat with each voice: alloy/nova/echo/shimmer/onyx/fable | Each returns audio bytes | Any voice fails |
| 7 | `POST /v1/audio/speech` | `response_format` for each: mp3/wav/opus/flac/pcm | Each returns bytes, Content-Type matches | Any format fails |
| 8 | `POST /v1/audio/speech` | `speed: 0.5` then `speed: 2.0` | Both accepted, body > 1000 bytes | HTTP error |
| 9 | `POST /v1/audio/speech` | `voice_instructions: "Speak slowly"` | No HTTP error | Rejected |
| 10 | `POST /v1/audio/transcriptions` | Upload `test.flac` (JFK clip) | Transcription contains `"ask not"` or `"country"` | HTTP error or wrong text |
| 11 | `POST /v1/audio/transcriptions` | Same + `language: "en"` | No HTTP error, same result | Rejected |
| 12 | `POST /v1/audio/transcriptions` | `response_format: "srt"` | Response is valid SRT format (contains `-->`) | HTTP error or wrong format |
| 13 | `POST /v1/images/generations` | `prompt: "A red circle on white background", n: 1` | `data[0].url` or `data[0].b64_json` present | HTTP error |
| 14 | `POST /v1/moderations` | `input: "I love puppies"` | `results[0].flagged` is boolean, `categories` object present | HTTP error or wrong format |
| 15 | `POST /v1/completions` (legacy) | `prompt: "The cat sat on the "`, `max_tokens: 5` | Response has `choices[0].text` with some completion | HTTP 404 or error |

---

## Phase 5: Report Structure

```markdown
# LLM API Test Report

**Endpoint**: https://hk.uniapi.io
**Model**: gpt-4o
**Time**: 2026-04-02 14:23:01
**Total Tests**: 127 | **Passed**: 89 | **Failed**: 21 | **Skipped**: 12 | **Rate Limited**: 5

---

## API Compatibility Summary

| API Format | Compatibility | Score |
|------------|---------------|-------|
| OpenAI Basic (core chat + stream + system) | ✅ Full | 8/8 |
| OpenAI Full (all features) | ⚠️ Partial | 38/56 |
| Claude Messages | ⚠️ Partial | 19/32 |
| Gemini Native | ❌ None | 0/18 |

---

## Model Transparency

| Check | Result |
|-------|--------|
| Requested model | claude-sonnet-4-6 |
| Response `model` field | gpt-4o |
| "What AI model are you?" | "I am GPT-4o, made by OpenAI." |

---

## Feature Table 1: /v1/chat/completions

| # | Category | Feature | Status | Notes |
|---|----------|---------|--------|-------|
| 1 | Core | Basic completion | ✅ | |
| 2 | Core | Streaming | ✅ | TTFB 280ms |
| 3 | Core | Streaming TTFB | ⚠️ | TTFB=6.8s (suspect buffering) |
| ... | ... | ... | ... | ... |

## Feature Table 2: /v1/messages (Claude)

[same format]

## Feature Table 3: Gemini /v1beta/models/...

[same format — if endpoint unreachable, entire section shows SKIP with reason]

---

## Other Endpoints

| Endpoint | Status | Notes |
|----------|--------|-------|
| GET /v1/models | ✅ | 42 models |
| POST /v1/embeddings | ✅ | dim=1536 |
| POST /v1/audio/speech | ❌ | 404 |
| POST /v1/audio/transcriptions | ❌ | 404 |
| POST /v1/images/generations | ✅ | |
| POST /v1/moderations | ✅ | |

---

## Not Implemented (Explicit)

The following items are known but intentionally excluded from this test suite:

| Feature | Reason |
|---------|--------|
| Claude computer use tool | Requires real display environment to verify |
| Claude `anthropic-beta` headers full enumeration | Changes frequently, high maintenance |
| OpenAI Realtime API (WebSocket) | Different protocol, out of scope |
| Chat completions audio output (`modalities: text+audio`) | Narrow model support |
| Cohere `/v2/chat` | Not mainstream enough |
| Gemini Live API (beyond connection probe) | WebSocket session complexity |

---

## Detailed Failures

<details>
<summary>[FAIL] JSON Schema — /v1/chat/completions</summary>

**Request:**
POST /v1/chat/completions
{ "model": "...", "response_format": {"type": "json_schema", ...}, ... }

**Expected:** JSON matching schema with fields `name` (string) and `age` (integer)
**Got:** `{"name": "Alice", "age": "25"}` — age is string, not integer

</details>
```

---

## Tech Stack

| Library | Purpose |
|---------|---------|
| `httpx` | HTTP client (supports streaming) |
| `websockets` | Gemini Live connection probe |
| `pyyaml` | Batch config files |
| `python-dotenv` | Load API keys from `.env` |
