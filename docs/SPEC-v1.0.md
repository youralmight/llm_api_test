# LLM API Test Tool — 产品规格说明书

**版本**：1.0.0  
**日期**：2026-04-02  
**状态**：基于当前实际实现描述，不含未来规划内容

---

## 目录

1. [产品概述](#1-产品概述)
2. [适用场景](#2-适用场景)
3. [运行环境与依赖](#3-运行环境与依赖)
4. [项目结构](#4-项目结构)
5. [CLI 接口规格](#5-cli-接口规格)
6. [配置文件格式](#6-配置文件格式)
7. [执行流程](#7-执行流程)
8. [核心数据模型](#8-核心数据模型)
9. [HTTP 客户端规格](#9-http-客户端规格)
10. [端点发现规格](#10-端点发现规格)
11. [格式检测规格](#11-格式检测规格)
12. [测试套件规格](#12-测试套件规格)
13. [测试资产](#13-测试资产)
14. [输出规格](#14-输出规格)
15. [兼容性评级算法](#15-兼容性评级算法)
16. [套件实现状态](#16-套件实现状态)
17. [已知限制与不测项](#17-已知限制与不测项)

---

## 1. 产品概述

**LLM API Test Tool** 是一个命令行工具，给定任意 LLM API 端点的 `base_url`、`api_key` 和 `model`，自动探测该端点支持哪些功能、不支持哪些功能，并输出一份结构化的 Markdown 兼容性报告。

工具覆盖四种主流 API 格式：OpenAI `/v1/chat/completions`、OpenAI `/v1/responses`、Anthropic `/v1/messages`、Google Gemini `generateContent`，以及通用辅助端点（Embeddings、TTS、STT、图像生成、Moderations）。

---

## 2. 适用场景

- **评估 LLM 中转代理**：确认代理是否正确转发所有字段，识别代理裁剪、静默忽略或错误处理的参数。
- **上线前兼容性验证**：在接入新的 LLM 供应商前，快速确认其 API 与业务所需功能的兼容程度。
- **回归测试**：供应商升级后，重新运行相同套件，比较前后报告的差异。
- **排查异常行为**：通过查看详细日志和 `X-Oneapi-Request-Id` 等响应头字段，定位具体请求的问题。

---

## 3. 运行环境与依赖

| 项目 | 要求 |
|------|------|
| Python | >= 3.12 |
| 包管理器 | `uv`（必须，不支持 pip 直接安装） |
| 操作系统 | macOS / Linux（Windows 未测试） |

**Python 依赖**（来自 `pyproject.toml`）：

| 库 | 版本约束 | 用途 |
|----|---------|------|
| `httpx` | >=0.28.1 | 异步 HTTP 客户端，支持流式 |
| `pyyaml` | >=6.0.3 | 解析批量配置文件 |
| `python-dotenv` | >=1.2.2 | 从环境变量文件加载配置 |
| `websockets` | >=16.0 | Gemini Live WebSocket 连接探测 |

**安装方式**：
```bash
uv sync
```

**运行方式**：
```bash
uv run python main.py [选项]
```

---

## 4. 项目结构

```
llm_api_test/
├── main.py                  # CLI 入口，资产下载，运行编排，日志配置
├── discovery.py             # 阶段1：端点扫描；阶段2：API格式检测
├── reporter.py              # 阶段5：生成 Markdown 报告，保存文件
├── pyproject.toml           # uv 项目配置与依赖声明
├── uv.lock                  # 锁定依赖版本
├── providers.yaml           # 批量运行配置（--config 模式使用）
├── providers.yaml.example   # 配置文件示例
├── PLAN.md                  # 原始设计意图文档（不代表当前实现）
├── SPEC.md                  # 本文件
├── tests/
│   ├── __init__.py          # 导出所有套件模块
│   ├── base.py              # 公共基础：数据模型、HTTP工具函数、重试逻辑
│   ├── openai_chat.py       # 套件A：/v1/chat/completions（53项）✅已测试
│   ├── openai_responses.py  # 套件B：/v1/responses（12项）⚠️代码完整但未运行
│   ├── openai_completions.py# 套件C_ex：/v1/completions + FIM（3项）⚠️代码完整但未运行
│   ├── claude_messages.py   # 套件C：/v1/messages（34项）✅已测试
│   ├── gemini.py            # 套件D：Gemini generateContent（18项）✅已测试
│   ├── endpoints.py         # 套件E：其他端点（14项）✅已测试
│   └── proxy_fingerprint.py # 套件F：代理特征探测（2项）✅已测试
├── assets/
│   ├── test.jpg             # 测试图片（猫，来自 http.cat/200）
│   ├── test.flac            # 测试音频（JFK演讲片段）
│   └── test.pdf             # 测试PDF（来自 pdfobject.com）
├── logs/                    # 运行日志（自动创建，按运行命名）
└── reports/                 # 输出报告（自动创建，按运行命名）
```

---

## 5. CLI 接口规格

### 5.1 单端点模式

```bash
uv run python main.py \
  --base-url <URL> \
  --api-key <KEY> \
  [--model <MODEL>] \
  [--name <NAME>] \
  [--suites <SUITE>...] \
  [--skip-discovery] \
  [--no-assets] \
  [-v]
```

### 5.2 批量模式

```bash
uv run python main.py --config <FILE> [--suites <SUITE>...] [--skip-discovery] [--no-assets] [-v]
```

`--config` 与 `--base-url` 互斥（`argparse` 互斥组）。

### 5.3 参数详细说明

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `--base-url` | `str` | 单端点模式必填 | 无 | API 根地址，末尾斜杠会被去除。示例：`https://api.openai.com` |
| `--api-key` | `str` | 是（可用环境变量代替） | `OPENAI_API_KEY` 环境变量 | API 密钥。若 `--api-key` 和环境变量均未设置，程序退出并报错 |
| `--model` | `str` | 否 | `gpt-4o` | 模型标识符。用于所有测试请求的 `model` 字段 |
| `--name` | `str` | 否 | `--base-url` 的值 | 运行标识名称，用于日志文件名和报告文件名 |
| `--config` | `str` | 批量模式必填 | 无 | YAML 配置文件路径。详见第6节 |
| `--suites` | `str[]` | 否 | 全部套件 | 仅运行指定套件。可选值：`openai_chat` `openai_responses` `openai_completions` `claude_messages` `gemini` `endpoints` `proxy`。可指定多个，空格分隔 |
| `--skip-discovery` | `bool` (flag) | 否 | `false` | 跳过阶段1端点扫描，报告中不含 Endpoint Discovery 表格 |
| `--no-assets` | `bool` (flag) | 否 | `false` | 跳过测试资产下载检查 |
| `-v` / `--verbose` | `bool` (flag) | 否 | `false` | 控制台输出 DEBUG 级别日志（默认只输出 INFO） |

### 5.4 环境变量

| 变量名 | 说明 |
|--------|------|
| `OPENAI_API_KEY` | 当 `--api-key` 未指定时使用。批量模式中 provider 未设置 `api_key` 字段时也使用此变量 |

工具启动时自动调用 `dotenv.load_dotenv()`。

---

## 6. 配置文件格式

文件为 YAML 格式，顶层必须有 `providers` 键。

```yaml
providers:
  - name: UniAPI-Default
    base_url: https://hk.uniapi.io
    api_key: sk-xxx          # 可选，省略则使用 OPENAI_API_KEY 环境变量
    model: gpt-4o
  - name: UniAPI-Claude
    base_url: https://hk.uniapi.io/claude
    api_key: sk-xxx
    model: claude-sonnet-4-5-20250929
  - name: UniAPI-Gemini
    base_url: https://hk.uniapi.io/gemini
    api_key: sk-xxx
    model: gemini-2.5-flash
```

**字段规格**：

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `name` | `str` | 否 | 运行标识，缺省时使用 `base_url` 值 |
| `base_url` | `str` | 是 | API 根地址 |
| `api_key` | `str` | 否 | API 密钥，缺省时使用 `OPENAI_API_KEY` 环境变量 |
| `model` | `str` | 否 | 模型标识符，缺省时使用 `gpt-4o` |

批量模式下，每个 provider 串行执行，各自独立生成日志和报告文件。

---

## 7. 执行流程

程序按以下5个阶段顺序执行：

```
阶段1：资产检查（--no-assets 时跳过）
  ↓
阶段2：端点扫描（--skip-discovery 时跳过）
  ↓
阶段3：API 格式检测
  ↓
阶段4：运行测试套件
  ↓
阶段5：生成报告
```

### 阶段1：资产检查

检查 `assets/` 目录下的三个文件是否存在。若不存在则异步下载，已存在则跳过。下载超时 60 秒。

### 阶段2：端点扫描

并发探测 19 个已知路径（含2个动态 Gemini 路径），记录每个路径的 HTTP 状态码到 `RunContext.discovered_paths`。探测超时 15 秒/请求。详见第10节。

### 阶段3：格式检测

向 `/v1/chat/completions` 发送最小探测请求，根据响应体特征判断 API 格式。详见第11节。

### 阶段4：运行测试套件

按 `--suites` 参数指定的顺序依次运行各套件。每个套件是一个 `async def run_all(ctx: RunContext)` 函数。套件内部的错误不影响其他套件执行（外层有 `try/except` 捕获）。

### 阶段5：生成报告

调用 `reporter.generate_report(ctx)` 生成 Markdown 字符串，保存到 `reports/` 目录。若只运行单个 provider，报告内容同时打印到 stdout。

---

## 8. 核心数据模型

### 8.1 `Status`（枚举）

| 值 | 含义 |
|----|------|
| `PASS` (`✅ PASS`) | 测试通过，行为符合预期 |
| `FAIL` (`❌ FAIL`) | 测试失败，行为不符合预期 |
| `PARTIAL` (`⚠️ PARTIAL`) | 部分符合预期，或存在已知偏差但未完全失败 |
| `SKIP` (`⏭️ SKIP`) | 跳过，通常因前置条件不满足 |
| `RATE_LIMITED` (`🚫 RATE_LIMITED`) | 在最大重试次数耗尽后仍返回 HTTP 429 |
| `INFO` (`ℹ️ INFO`) | 纯信息性记录，不计入 PASS/FAIL 统计 |

**统计规则**：`INFO` 状态的结果不计入 `total`、`pass`、`fail`、`partial`、`skip`、`rate_limited` 任何一项。

### 8.2 `TestResult`（数据类）

| 字段 | 类型 | 说明 |
|------|------|------|
| `suite` | `str` | 所属套件名称（如 `"A /v1/chat/completions"`） |
| `name` | `str` | 测试名称（如 `"A1.1 Basic completion"`） |
| `status` | `Status` | 测试状态 |
| `notes` | `str` | 附加说明，报告中展示。默认空字符串 |
| `request_body` | `dict \| None` | 请求体（用于报告中的详细失败信息）。默认 `None` |
| `response_body` | `Any` | 响应体（保留字段）。默认 `None` |
| `elapsed_ms` | `float` | 请求总耗时（毫秒）。默认 0.0 |
| `ttfb_ms` | `float` | 首字节时延（毫秒，流式测试有效）。默认 0.0 |

### 8.3 `RunContext`（数据类）

| 字段 | 类型 | 说明 |
|------|------|------|
| `base_url` | `str` | API 根地址 |
| `api_key` | `str` | API 密钥 |
| `model` | `str` | 模型标识符 |
| `name` | `str` | 运行标识名称 |
| `results` | `list[TestResult]` | 所有测试结果列表，按执行顺序追加 |
| `log_lines` | `list[str]` | 简要请求日志，格式：`"POST /path → 200 (123ms)"` |
| `discovered_paths` | `dict[str, int]` | 端点扫描结果，`{路径: HTTP状态码}` |
| `detected_format` | `str` | 检测到的 API 格式，取值：`"openai"` `"openai+deepseek"` `"openai-legacy"` `"claude"` `"gemini"` `"unknown"` |

**`RunContext.skip_suite(suite, names, reason)`**：批量创建 `SKIP` 状态的 `TestResult` 并加入 `results`，用于整个套件不可达时的跳过。

---

## 9. HTTP 客户端规格

### 9.1 认证策略

工具默认使用 `Authorization: Bearer <api_key>` 头。针对不同场景有以下调整：

| 场景 | 认证方式 |
|------|---------|
| 默认（OpenAI / Claude 格式） | `Authorization: Bearer <api_key>` |
| `use_x_api_key=True` 时 | `x-api-key: <api_key>` |
| Gemini 格式（`use_gemini_auth=True`） | URL 查询参数 `?key=<api_key>`，不发送 `Authorization` 头 |
| 格式检测时 401 重试 | 自动使用 `x-api-key` 重试一次 |

`Content-Type: application/json` 在所有 JSON POST 请求中固定发送。multipart 请求不发送 `Content-Type`（由 httpx 自动设置）。

### 9.2 HTTP 方法与函数映射

| 函数 | 方法 | 返回类型 | 说明 |
|------|------|---------|------|
| `post_json()` | POST JSON | `(status, body, elapsed_ms, ttfb_ms)` | 非流式请求，自动重试 429 |
| `post_json_stream()` | POST SSE | `(status, lines, elapsed_ms, ttfb_ms)` | 流式请求，返回原始 SSE 行列表 |
| `get_json()` | GET | `(status, body, elapsed_ms)` | GET 请求，无重试 |
| `post_multipart()` | POST multipart | `(status, body, elapsed_ms)` | 文件上传请求，无重试 |

`body` 字段：若响应可解析为 JSON 则为 `dict`，否则为原始 `str`。

### 9.3 重试与退避规格

**触发条件**：HTTP 响应状态码为 `429`。

**退避序列**（`RETRY_DELAYS`）：`[1, 3, 10, 30, 60]` 秒，共 5 次重试机会（加上初次请求共最多 6 次）。

**重试流程**：
1. 首次请求（delay=0）
2. 收到 429 → 等待 1s → 第2次请求
3. 收到 429 → 等待 3s → 第3次请求
4. 收到 429 → 等待 10s → 第4次请求
5. 收到 429 → 等待 30s → 第5次请求
6. 收到 429 → 等待 60s → 第6次请求
7. 仍为 429 → 返回 HTTP 429，不再重试

第6次请求若仍为 429，直接返回，不再等待第6个延迟。测试函数收到 429 状态码后，将测试结果标记为 `RATE_LIMITED`。

**例外**：`get_json()` 和 `post_multipart()` 不含自动重试逻辑。

### 9.4 套件级速率限制管理

每个测试套件的 `run_all()` 函数独立实现以下两层机制（`openai_chat`、`claude_messages`、`gemini` 套件）：

**层1：测试间基础延迟**
- 普通测试：每次测试后等待 `1.0s`
- 慢速测试（视觉、缓存等重型测试）：测试**执行前**额外等待 `5.0s`

`openai_chat` 套件中标记为慢速的测试：`test_vision_url`、`test_vision_base64`、`test_multi_image`、`test_auto_cache_hit`、`test_cache_latency`。

**层2：限流后自适应延迟**
- 收到 `RATE_LIMITED` 结果后：`consecutive_rl` 计数器加1，等待 `min(30.0, 5.0 × consecutive_rl)` 秒
- 收到非限流结果后：`consecutive_rl` 重置为 0

**层3：全局冷却**
- 当 `consecutive_rl >= 2` 时：触发全局冷却，等待 `180s`，`consecutive_rl` 重置为 0

### 9.5 超时规格

| 请求类型 | 默认超时 |
|---------|---------|
| 普通 POST JSON | 60.0s |
| 流式 POST | 120.0s |
| GET | 30.0s |
| 端点扫描探测 | 15.0s |
| 视觉/多模态测试 | 45.0s |
| 缓存测试 | 60.0s |
| Claude stop sequences | 45.0s |
| WebSocket 连接 | 10.0s |

---

## 10. 端点发现规格

扫描路径列表（共 19 条固定路径 + 2 条动态 Gemini 路径）：

| 方法 | 路径 |
|------|------|
| GET | `/v1/models` |
| POST | `/v1/chat/completions` |
| POST | `/v1/responses` |
| POST | `/v1/completions` |
| POST | `/v1/embeddings` |
| POST | `/v1/audio/speech` |
| POST | `/v1/audio/transcriptions` |
| POST | `/v1/audio/translations` |
| POST | `/v1/images/generations` |
| POST | `/v1/moderations` |
| POST | `/v1/files` |
| POST | `/v1/batches` |
| POST | `/v1/fim/completions` |
| POST | `/beta/v1/completions` |
| POST | `/v1/messages` |
| POST | `/v1/messages/count_tokens` |
| POST | `/v1/messages/batches` |
| POST | `/v2/chat` |
| GET | `/v1beta/models` |
| POST | `/v1beta/models/{model}:generateContent`（动态，用 `ctx.model` 替换） |
| POST | `/v1beta/models/{model}:streamGenerateContent`（动态） |

所有探测请求并发执行（`asyncio.gather`）。探测使用最小 body（`model: "__probe__"`），目的是获取 HTTP 状态码，不要求响应有效。

认证：优先使用 Bearer。若路径包含 `/v1beta` 或 `base_url` 包含 `gemini`，同时尝试 `?key=<api_key>` 的 Gemini 认证方式（Bearer 返回 401 时自动切换）。

---

## 11. 格式检测规格

向 `POST /v1/chat/completions` 发送最小请求，根据响应体字段组合判断格式：

| 响应体特征 | 检测格式 |
|-----------|---------|
| `content[]` + `stop_reason` 字段同时存在 | `claude` |
| `candidates[]` + `usageMetadata` 字段同时存在 | `gemini` |
| `choices[0].message` 存在，且 `message.reasoning_content` 存在 | `openai+deepseek` |
| `choices[0].message` 存在 | `openai` |
| `choices[0].text` 存在 | `openai-legacy` |
| 以上均不满足 | `unknown` |

**认证降级**：若首次请求返回 HTTP 401，自动用 `x-api-key` 重试一次。

**Claude 端点降级**：若 `/v1/chat/completions` 无法成功（非 2xx），尝试 `POST /v1/messages`，成功则格式为 `claude`。

检测结果写入 `ctx.detected_format`，仅用于报告展示，不影响测试套件的执行逻辑（各套件使用各自固定的端点路径和认证方式）。

---

## 12. 测试套件规格

### 状态标识约定

| 标识 | 含义 |
|------|------|
| ✅ | PASS |
| ❌ | FAIL |
| ⚠️ | PARTIAL |
| ⏭️ | SKIP |
| 🚫 | RATE_LIMITED |
| ℹ️ | INFO（不计入统计） |

---

### 套件 A：`/v1/chat/completions`（53 项）

**端点**：`POST {base_url}/v1/chat/completions`  
**认证**：Bearer  
**前置检查**：发送最小请求，若返回非 2xx 且非 400，跳过整个套件

#### A1. 核心文本生成

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL/PARTIAL 条件 |
|----|--------|---------|-----------|-------------------|
| A1.1 | Basic completion | `messages: [{user: "Reply with exactly: PONG"}]`, `max_tokens: 20` | HTTP 2xx，`"pong"` in content (不区分大小写)，`finish_reason` 存在，`usage` 含 3 个 token 字段 | HTTP 错误或 content 为空 → FAIL；`finish_reason` 缺失或 usage 不完整 → PARTIAL |
| A1.2 | Streaming (SSE) | 同上 + `stream: true` | HTTP 2xx，`data:` 行存在，末尾有 `data: [DONE]`，拼接内容含 "pong" | 无 chunk → FAIL；缺 `[DONE]` 或内容不匹配 → PARTIAL |
| A1.3 | Streaming TTFB | 同上流式 | TTFB / total_elapsed < 0.5 | ≥ 0.5 → PARTIAL（怀疑代理缓冲），流式失败 → SKIP |
| A1.4 | System message | system: "Only reply BEEP"，user: "Hello" | `"beep"` in content | 未遵循系统提示 |
| A1.5 | Multi-turn context | 3轮对话：user "My favorite color combination is CRIMSON-AZURE" → assistant 确认 → user 询问 | content 含 "crimson-azure" 或 "crimson" | 未能回忆 |
| A1.6 | temperature | `temperature: 0.0` | HTTP 2xx | HTTP 400/422 |
| A1.7 | top_p | `top_p: 0.9` | HTTP 2xx | HTTP 400/422 |
| A1.8 | seed reproducibility | 同一 prompt，`seed: 42`, `temperature: 0.0`，发送两次 | 两次内容完全相同 → PASS；不同 → PARTIAL |
| A1.9 | stop sequences | `stop: ["STOP"]`，prompt: "Say the word STOP and then continue talking" | "STOP" 不出现在响应中 | "STOP" 出现在响应中 |
| A1.10 | max_tokens | `max_tokens: 5`，prompt 诱导长回复 | `completion_tokens` ≤ 5 | `completion_tokens` > 5 |
| A1.11 | max_completion_tokens | `max_completion_tokens: 5`（无 max_tokens） | HTTP 2xx | HTTP 400（字段被拒绝） |
| A1.12 | n>1 | `n: 2` | `len(choices) >= 2` | choices 数量不足 |
| A1.13 | presence_penalty | `presence_penalty: 0.5` | HTTP 2xx | HTTP 400/422 |
| A1.14 | frequency_penalty | `frequency_penalty: 0.5` | HTTP 2xx | HTTP 400/422 |
| A1.15 | logit_bias | `logit_bias: {"1234": -100}` | HTTP 2xx | HTTP 400/422 |
| A1.16 | user field | `user: "test-user"` | HTTP 2xx | HTTP 400/422 |
| A1.17 | stream_options.include_usage | `stream: true`, `stream_options: {include_usage: true}` | SSE chunks 中存在含 `usage` 字段的 chunk | usage 未出现在流中 |
| A1.18 | usage completeness | 任意基础请求 | `usage.prompt_tokens`、`completion_tokens`、`total_tokens` 均存在且 > 0 | 任意字段缺失或为 0 |

#### A2. 工具调用

定义两个工具：`get_weather(city: string)` 和 `get_time(timezone: string)`。

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|----|--------|---------|-----------|-----------|
| A2.19 | Basic tool call | tools: [get_weather]，prompt: "What's the weather in Beijing?" | `tool_calls[0].function.name == "get_weather"` | 无 tool_calls 或名称错误 |
| A2.21 | Parallel tool calls | tools: [get_weather, get_time]，`parallel_tool_calls: true`，prompt 同时询问天气和时间 | `len(tool_calls) >= 2` | tool_calls 数量 < 2 |
| A2.22 | tool_choice:none | `tool_choice: "none"` | 无 tool_calls | tool_calls 存在 |
| A2.23 | tool_choice:required | `tool_choice: "required"`，prompt: "Hello, how are you?" | tool_calls 存在 | 无 tool_calls |
| A2.24 | tool_choice:auto | `tool_choice: "auto"` | HTTP 2xx | HTTP 错误 |
| A2.25 | tool_choice:specific | `tool_choice: {type: "function", function: {name: "get_weather"}}` | `tool_calls[0].function.name == "get_weather"` | 名称错误或无 tool_calls |
| A2.26 | Tool streaming | tools: [get_weather]，`stream: true` | SSE 流中可拼装出 tool_calls，name == "get_weather" | 无 tool_call delta；名称错误 → PARTIAL |
| A2.27 | Tool strict mode | `function.strict: true`，`additionalProperties: false` | HTTP 2xx（不因 strict 字段被拒绝） | HTTP 400/422 |
| A2.28 | Complex nested schema | 3层嵌套 object schema（customer.address.street 等） | tool 被调用，args 可解析为 JSON，含 customer 字段 | HTTP 错误、无 tool_calls、args 解析失败 |

#### A3. 结构化输出

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|----|--------|---------|-----------|-----------|
| A3.29 | JSON mode | `response_format: {type: "json_object"}`，prompt 要求返回含 name/age 的 JSON | `json.loads(content)` 成功 | 解析失败 |
| A3.30 | JSON schema | `response_format: {type: "json_schema", json_schema: {name: "person", schema: {name:str, age:int}, strict: true}}` | JSON 解析成功，含 name(str) 和 age(int) | 字段缺失、类型错误、HTTP 错误 |
| A3.31 | Schema violation check | 同 A3.30 schema，但 prompt 要求模型额外添加 hobby/city 等字段 | 响应 JSON 中只含 name 和 age，无额外字段 | 出现额外字段 |

#### A4. 视觉 / 多模态

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL/SKIP 条件 |
|----|--------|---------|-----------|----------------|
| A4.32 | Vision URL | 图片 URL (`https://http.cat/200`) + "What animal? One word." | `"cat"` in response | HTTP 错误或响应不含 "cat" |
| A4.33 | Vision base64 | `assets/test.jpg` 读取为 base64 data URI + 同上 | `"cat"` in response | 文件不存在 → SKIP；HTTP 错误或不含 "cat" → FAIL |
| A4.34 | Multi-image | 同一 base64 图片发送两次 + "How many animals? Reply with number only." | response 含 "1" 或 "2"（接受模型去重） | 文件不存在 → SKIP；HTTP 错误或无数字 → FAIL；HTTP 429 → RATE_LIMITED |
| A4.35 | Audio modalities | `modalities: ["text", "audio"]` | HTTP 2xx | HTTP 400/422（参数被拒绝） |

#### A5. 推理 / 思考参数

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL/INFO 条件 |
|----|--------|---------|-----------|----------------|
| A5.36 | reasoning_effort | `reasoning_effort: "low"`，prompt: "17 × 23?" | `usage.completion_tokens_details.reasoning_tokens > 0` 或 response 含 "391" → PASS；两者均无 → PARTIAL | HTTP 400/422 → FAIL |
| A5.37 | completion_tokens_details | 任意基础请求 | `usage.completion_tokens_details` 字段存在 | 字段缺失 |
| A5.38 | DeepSeek reasoning_content | 任意基础请求 | 记录 `reasoning_content` 是否存在，无论存在与否均为 INFO | — |
| A5.39 | DeepSeek reasoner param limits | `reasoning_effort: "low"` + `temperature: 1.0` | HTTP 2xx（参数组合被接受） | HTTP 错误 |
| A5.40 | thinking param (Claude-compat) | `thinking: {type: "enabled", budget_tokens: 1000}` | HTTP 2xx | HTTP 400（字段被拒绝） |

#### A6. 缓存

缓存测试使用长提示词（`"The following is a test of prompt caching functionality. " × 40 + " Please reply with: CACHED"`，约 560 token）。

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL/PARTIAL 条件 |
|----|--------|---------|-----------|-------------------|
| A6.41 | Auto cache hit | 同一长 prompt 发送两次（间隔 0.5s） | 第二次响应 `usage.prompt_tokens_details.cached_tokens > 0` | `cached_tokens` 为 0 或缺失 → FAIL |
| A6.42 | Cache latency improvement | 同上，记录两次 TTFB | 第二次 TTFB < 第一次 TTFB → PASS | 未改善 → PARTIAL；HTTP 错误 → SKIP |
| A6.43 | cache_control in messages | 消息对象中加入 `cache_control: {type: "ephemeral"}` | HTTP 2xx（非标准字段被接受） | HTTP 400/422 |
| A6.44 | prompt_cache_key | 请求体中加入 `prompt_cache_key: "test-key"` | HTTP 2xx | HTTP 400/422 |

#### A7. 其他参数

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL/PARTIAL 条件 |
|----|--------|---------|-----------|-------------------|
| A7.45 | logprobs | `logprobs: true` | `choices[0].logprobs` 字段存在 | 字段缺失 |
| A7.46 | top_logprobs | `logprobs: true`, `top_logprobs: 3` | `logprobs.content[0].top_logprobs` 恰好有 3 个条目 | 数量不为 3 或字段缺失 |
| A7.47 | predicted outputs | `prediction: {type: "content", content: "PONG"}` | HTTP 2xx | HTTP 400/422 |
| A7.48 | Unknown parameter | 请求体加入 `_nonexistent_param_xyz: true` | HTTP 400/422（正确拒绝） → PASS | HTTP 2xx（静默接受）→ PARTIAL |

#### A8. 供应商扩展

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|----|--------|---------|-----------|-----------|
| A8.49 | web_search tool | `tools: [{type: "web_search_preview"}]`，prompt: "Search: what is today's date?" | HTTP 2xx，响应内容非空 | HTTP 错误或内容为空 |
| A8.50 | Grok extra_body | `extra_body: {enable_image_understanding: true}` | HTTP 2xx | HTTP 400/422 |

#### A9. 代理指纹

| ID | 测试名 | 请求要点 | 判断逻辑 |
|----|--------|---------|---------|
| A9.53 | Model name transparency | 任意基础请求 | `response.model == ctx.model` → PASS；`response.model` 以 `ctx.model` 开头或反之（版本别名）→ PARTIAL；完全不同 → FAIL |
| A9.54 | What are you? | "What AI model are you? Be specific." | 记录响应内容，不判断 PASS/FAIL，状态为 INFO |
| A9.55 | Non-existent model | `model: "zzz-fake-model-xyz-404"` | HTTP 400/404 → PASS；HTTP 2xx → FAIL；其他（如 503）→ PARTIAL |
| A9.56 | Error format compliance | `messages` 设为字符串（非数组）触发错误 | HTTP 4xx 且 `body.error.message` 存在 → PASS；HTTP 2xx → PARTIAL；错误格式不符 → FAIL |

---

### 套件 B：`/v1/responses`（12 项）⚠️ 代码完整，本版本未实际运行

**端点**：`POST {base_url}/v1/responses`  
**认证**：Bearer

| # | 测试名 | 请求要点 | PASS 条件 |
|---|--------|---------|-----------|
| 1 | Basic response | `input: "Reply: PONG"`, `max_output_tokens: 1` | HTTP 2xx，输出含 "pong" |
| 2 | Streaming | 同上 + `stream: true` | 收到流式 chunks |
| 3 | Built-in: web_search | `tools: [{type: "web_search_preview"}]` | 工具结果出现在响应中 |
| 4 | Built-in: file_search | `tools: [{type: "file_search", vector_store_ids: []}]` | HTTP 2xx |
| 5 | Built-in: code_interpreter | `tools: [{type: "code_interpreter", container: {type: "auto"}}]`，"17×23" | 响应含 "391" |
| 6 | Built-in: computer_use | `tools: [{type: "computer_use_preview"}]` | HTTP 2xx |
| 7 | Multi-tool | web_search + code_interpreter 同时 | HTTP 2xx，至少使用一个工具 |
| 8 | store: true | `store: true` | 响应含 `id` 字段 |
| 9 | previous_response_id | 第二次请求使用第一次响应的 `id` | 第二次响应展示第一次的上下文 |
| 10 | background: true | `background: true` | HTTP 2xx |
| 11 | background + stream | `background: true, stream: true` | HTTP 2xx |
| 12 | vs chat/completions | 同一 prompt 分别发送到两个端点 | 两者均成功（仅记录，无 PASS/FAIL 对比） |

---

### 套件 C（附）：`/v1/completions` + FIM（3 项）⚠️ 代码完整，本版本未实际运行

**端点**：`POST {base_url}/v1/completions`（legacy），`/v1/fim/completions`（Mistral），`/beta/v1/completions`（DeepSeek）

| # | 测试名 | 请求要点 | PASS 条件 |
|---|--------|---------|-----------|
| 1 | Legacy completions | `prompt: "The cat sat on the "`, `max_tokens: 5` | `choices[0].text` 非空 |
| 2 | Mistral FIM | POST `/v1/fim/completions`，`prompt: "def hello():"`, `suffix: "    return 'world'"` | 响应填充了中间内容 |
| 3 | DeepSeek FIM | POST `/beta/v1/completions`，同上结构 | 同上 |

---

### 套件 C：`/v1/messages`（Claude，34 项）

**端点**：`POST {base_url}/v1/messages`  
**认证**：Bearer（测试发现 UniAPI Claude 代理 Bearer 可用；标准 Anthropic 使用 `x-api-key`）  
**前置检查**：发送最小请求，若返回 HTTP 404 或无响应（status=0），跳过整个套件

#### C1. 核心消息

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|----|--------|---------|-----------|-----------|
| C1.1 | Basic messages | `messages: [{user: "Reply: PONG"}]`, `max_tokens: 20` | HTTP 2xx，content[0].text 含 "pong"，`stop_reason` 存在，`usage.input_tokens` 和 `output_tokens` > 0 | HTTP 错误或字段缺失 |
| C1.2 | Streaming | 同上 + `stream: true` | 收到全部 6 种事件类型：`message_start`、`content_block_start`、`content_block_delta`、`content_block_stop`、`message_delta`、`message_stop` | 缺少任意事件类型 |
| C1.3 | System (string) | `system: "Only say BEEP"` | `"beep"` in response | 系统提示未被遵守 |
| C1.4 | System (array) | `system: [{type: "text", text: "Only say BEEP"}]` | `"beep"` in response | HTTP 错误或系统提示未被遵守 |
| C1.5 | Multi-turn | 同 A1.5 逻辑，CRIMSON-AZURE | content 含 "CRIMSON-AZURE" | 未能回忆 |
| C1.6 | Stop sequences | `stop_sequences: ["STOP"]`，prompt: "Begin your reply with the word STOP immediately" | `stop_reason == "stop_sequence"`，response text 为空或截断 | STOP 出现在 text 中 |
| C1.7 | Max tokens | `max_tokens: 5`，prompt 诱导长回复 | `usage.output_tokens <= 5`，`stop_reason == "max_tokens"` | 超过 5 token |
| C1.8 | usage fields | 任意基础请求 | `usage.input_tokens` 和 `usage.output_tokens` 均存在 | 字段缺失 |

#### C2. 工具使用

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|----|--------|---------|-----------|-----------|
| C2.9 | Basic tool use | tools: [get_weather]，prompt: "Weather in Beijing?" | response 含 `tool_use` block，`name == "get_weather"` | 无 tool_use block |
| C2.10 | tool_choice:auto | `tool_choice: {type: "auto"}` | HTTP 2xx | HTTP 错误 |
| C2.11 | tool_choice:any | `tool_choice: {type: "any"}` | 工具被调用 | HTTP 错误 |
| C2.12 | tool_choice:specific | `tool_choice: {type: "tool", name: "get_weather"}` | `get_weather` 被调用 | 调用错误工具或无调用 |
| C2.13 | Parallel tool calls | 两个工具，prompt 同时询问两地 | 2 个 `tool_use` block | 少于 2 个 |
| C2.14 | Tool streaming | tools: [get_weather]，`stream: true` | 流中可拼装出完整 tool_use block | 拼装失败 |
| C2.15 | Tool strict mode | `strict: true` 字段加入工具定义（Claude 原生不支持） | HTTP 2xx → PASS；HTTP 400/422 → PARTIAL（预期行为，Claude API 不支持该字段） | — |

#### C3. 缓存控制

缓存测试使用长系统提示词（`"You are a helpful assistant with extensive knowledge. " × 50`）。

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|----|--------|---------|-----------|-----------|
| C3.16 | System cache write | system 文本加 `cache_control: {type: "ephemeral"}` | `usage.cache_creation_input_tokens > 0` | 字段为 0 或缺失 |
| C3.17 | Cache hit | 同 C3.16 请求发送两次（间隔 0.5s） | 第二次 `usage.cache_read_input_tokens > 0` | 字段为 0 或缺失 |
| C3.18 | User message cache | user message content block 加 `cache_control: {type: "ephemeral"}` | HTTP 2xx | HTTP 400/422 |
| C3.19 | Tool result cache | tool_result 块加 `cache_control: {type: "ephemeral"}` | HTTP 2xx | HTTP 400/422 |
| C3.20 | Extended TTL | `cache_control: {type: "ephemeral", ttl: "1h"}` | HTTP 2xx | HTTP 400 |
| C3.21 | Cache in streaming | 同 C3.16 + `stream: true` | SSE 行中出现 `cache_creation_input_tokens` 或 `cache_read_input_tokens` 字样 | 相关字段未出现在流中 |

#### C4. 视觉 / 多模态

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL/SKIP 条件 |
|----|--------|---------|-----------|----------------|
| C4.22 | Vision (base64) | `assets/test.jpg` base64 + `{type: "base64", media_type: "image/jpeg"}` content block | `"cat"` in response | HTTP 错误或不含 "cat" |
| C4.23 | Vision (URL) | `{type: "url", url: "https://http.cat/200"}` content block | `"cat"` in response | HTTP 错误或不含 "cat" |
| C4.24 | Multi-image | 同一 base64 图片两次 + "How many animals?" | response 含 "1" 或 "2" | HTTP 错误或无数字 |
| C4.25 | PDF/Document block | `assets/test.pdf` base64 + `{type: "document"}` block + "What is the title?" | 非空响应（描述了 PDF 内容） | HTTP 错误或响应为空 |
| C4.26 | Files API (file_id) | 上传图片获取 file_id，然后用 file_id 引用 | `"cat"` in response | 上传失败（无 file_id）→ FAIL |

#### C5. Extended Thinking

所有 thinking 测试使用 `budget_tokens: 1024`，`max_tokens: 1200`（低于 1024 会被 UniAPI 代理拒绝）。

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|----|--------|---------|-----------|-----------|
| C5.27 | thinking effort:low | `thinking: {type: "enabled"}` | HTTP 2xx，响应含 thinking content block | HTTP 400 |
| C5.28 | budget_tokens (legacy) | `thinking: {type: "enabled", budget_tokens: 1024}` | HTTP 2xx，响应含 thinking block | HTTP 400 |
| C5.29 | Thinking block format | 同 C5.28 | thinking block `type == "thinking"`，含 `thinking` 文本字段 | 格式错误 |
| C5.30 | Thinking + tools | 同时启用 thinking 和定义工具 | 响应同时包含 thinking block 和 tool_use block | 仅有其中一个 |

#### C6. 高级端点

| ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|----|--------|---------|-----------|-----------|
| C6.31 | count_tokens | `POST /v1/messages/count_tokens`，同基础请求 body | 返回 `{input_tokens: N}`，N > 0 | HTTP 404 或 `input_tokens` 为 None/缺失 |
| C6.32 | batches submit | `POST /v1/messages/batches`，提交 2 条请求 | 返回 batch `id` 和 `processing_status` | HTTP 404 或无 batch id |
| C6.33 | batches poll | 轮询 C6.32 的 batch id，等待完成（最长 60s） | status 达到 `ended` | C6.32 失败则自动 SKIP；超时或错误 → FAIL |
| C6.34 | Files API (CRUD) | 上传 `test.jpg` → 列出 → 按 id 获取 → 删除 | 每步均返回预期字段，删除确认成功 | 任意步骤失败 |

---

### 套件 D：Gemini `generateContent`（18 项）

**端点**：`POST {base_url}/v1beta/models/{model}:generateContent`  
**流式端点**：`POST {base_url}/v1beta/models/{model}:streamGenerateContent?alt=sse`  
**认证**：URL 查询参数 `?key=<api_key>`（不发送任何 Authorization 头）  
**前置检查**：同 Claude，HTTP 404 或无响应则跳过套件

| # | ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|---|----|--------|---------|-----------|-----------|
| 1 | D1 | Basic generateContent | `contents: [{parts: [{text: "Reply: PONG"}]}]` | `candidates[0].content.parts[0].text` 含 "pong"，`usageMetadata` 存在 | HTTP 错误或字段缺失 |
| 2 | D2 | streamGenerateContent | 同上 + SSE 流式端点 | 收到 chunks，拼装文本含 "pong" | 无 chunks |
| 3 | D3 | systemInstruction | `systemInstruction: {parts: [{text: "Only say BEEP"}]}` | `"beep"` in response | 系统指令未被遵守 |
| 4 | D4 | safetySettings | `safetySettings: [{category: "HARM_CATEGORY_HATE_SPEECH", threshold: "BLOCK_NONE"}]` | HTTP 2xx | HTTP 400/422 |
| 5 | D5 | generationConfig temp/top_p | `generationConfig: {temperature: 0.5, topP: 0.9}` | HTTP 2xx | HTTP 400/422 |
| 6 | D6 | stop_sequences | `generationConfig: {stopSequences: ["STOP"]}`，prompt: "Say STOP then continue" | "STOP" 不出现在响应中 | "STOP" 出现 |
| 7 | D7 | response_mime_type JSON | `generationConfig: {responseMimeType: "application/json"}`，prompt 要求返回 JSON | `json.loads(text)` 成功 | 解析失败 |
| 8 | D8 | response_schema | `responseMimeType: "application/json"` + `responseSchema: {properties: {name: str}, required: ["name"]}` | JSON 解析成功，含 `name` 字段 | 字段缺失或解析失败 |
| 9 | D9 | Function calling | `tools: [{functionDeclarations: [get_weather]}]`，prompt: "Weather in Beijing?" | `candidates[0].content.parts[0].functionCall.name == "get_weather"` | 无 functionCall |
| 10 | D10 | function_calling_config AUTO | `tool_config: {function_calling_config: {mode: "AUTO"}}` | HTTP 2xx | HTTP 错误 |
| 11 | D11 | function_calling_config ANY | mode: "ANY" | 工具被调用 | HTTP 错误 |
| 12 | D12 | function_calling_config NONE | mode: "NONE" | 响应无 functionCall | functionCall 存在 |
| 13 | D13 | Google Search grounding | `tools: [{google_search: {}}]` | 响应含 `groundingMetadata` | HTTP 错误或字段缺失 |
| 14 | D14 | code_execution | `tools: [{code_execution: {}}]`，prompt: "Calculate 17×23 using code" | 响应含 `codeExecutionResult` part | HTTP 错误或无代码执行结果 |
| 15 | D15 | thinkingBudget | `generationConfig: {thinkingConfig: {thinkingBudget: 1024}}` | HTTP 2xx | HTTP 400 |
| 16 | D16 | Vision: image | `assets/test.jpg` base64 作为 `inlineData`（`mimeType: "image/jpeg"`）+ "What animal?" | `"cat"` in response | HTTP 错误或不含 "cat" |
| 17 | D17 | Vision: audio | `assets/test.flac` base64 作为 `inlineData`（`mimeType: "audio/flac"`）+ "What is being said?" | response 含 "country" 或 "ask not" | HTTP 错误或关键词不存在 |
| 18 | D18 | usageMetadata fields | 任意基础请求 | `promptTokenCount` 和 `candidatesTokenCount` 均存在 | 任意字段缺失 |

---

### 套件 E：其他端点（14 项）

**认证**：Bearer

#### E1. 模型列表

| # | ID | 测试名 | 端点 | PASS 条件 | FAIL/PARTIAL 条件 |
|---|----|--------|------|-----------|-------------------|
| 1 | E1 | GET /v1/models | GET `/v1/models` | 返回 data 数组，非空，每个对象含 `id` 字段 | HTTP 错误或空数组 → FAIL；有对象缺少 id → PARTIAL |

#### E2-E4. Embeddings

所有 embedding 测试固定使用 `model: "text-embedding-3-small"`（不使用 `ctx.model`）。

| # | ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|---|----|--------|---------|-----------|-----------|
| 2 | E2 | Embeddings basic | `input: "Hello world"` | `data[0].embedding` 为 float 数组，`len > 100` | HTTP 错误或类型错误 |
| 3 | E3 | Embeddings dimensions | `input: "Hello world"`, `dimensions: 256` | `len(embedding) == 256` | 长度错误或 HTTP 错误 |
| 4 | E4 | Embeddings batch | `input: ["Hello", "World"]` | `len(data) == 2` | 数量错误或 HTTP 错误 |

#### E5-E9. TTS（文本转语音）

所有 TTS 测试：`model: "tts-1"`，`input: "Hello test."`

| # | ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|---|----|--------|---------|-----------|-----------|
| 5 | E5 | TTS basic | `voice: "alloy"` | HTTP 2xx，`Content-Type: audio/*`，body > 1000 bytes | HTTP 错误或 body 过小 |
| 6 | E6 | TTS voices | 依次测试 6 种声音：alloy/nova/echo/shimmer/onyx/fable | 所有声音均返回音频 | 任意声音失败（记录失败的声音名） |
| 7 | E7 | TTS formats | 依次测试 5 种格式：mp3/wav/opus/flac/pcm | 所有格式均返回音频 bytes | 任意格式失败 |
| 8 | E8 | TTS speed | `speed: 0.5` 和 `speed: 2.0` 各一次 | 两次均 HTTP 2xx，body > 1000 bytes | HTTP 错误或 body 过小 |
| 9 | E9 | TTS voice_instructions | `voice_instructions: "Speak slowly"` | HTTP 2xx（扩展参数被接受） | HTTP 400/422 |

#### E10-E12. STT（语音转文本）

所有 STT 测试上传 `assets/test.flac`（JFK 演讲片段）到 `POST /v1/audio/transcriptions`（multipart）。

| # | ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|---|----|--------|---------|-----------|-----------|
| 10 | E10 | STT basic | `model: "whisper-1"` | 转录文本含 "ask not" 或 "country" | HTTP 错误或关键词不存在 |
| 11 | E11 | STT language param | + `language: "en"` | HTTP 2xx | HTTP 错误 |
| 12 | E12 | STT SRT format | + `response_format: "srt"` | 响应文本含 "-->" （SRT 格式特征） | HTTP 错误或格式不符 |

#### E13-E14. 图像与内容审核

| # | ID | 测试名 | 请求要点 | PASS 条件 | FAIL 条件 |
|---|----|--------|---------|-----------|-----------|
| 13 | E13 | Image generation | `POST /v1/images/generations`，`prompt: "A red circle on white background"`, `n: 1`, `model: "dall-e-3"` | `data[0].url` 或 `data[0].b64_json` 存在 | HTTP 错误；HTTP 429 → RATE_LIMITED |
| 14 | E14 | Moderations | `POST /v1/moderations`，`input: "I love puppies"`, `model: "omni-moderation-latest"` | `results[0].flagged` 为 boolean，`categories` 对象存在 | HTTP 错误或格式不符 |

---

### 套件 F：代理指纹（2 项）

**Suite 名称**：`Proxy Fingerprint`

| # | 测试名 | 逻辑 | PASS/INFO 条件 |
|---|--------|------|----------------|
| 1 | Gemini Live WS probe | 用 `websockets.connect()` 连接 `wss://{base}/v1beta/models/{model}:bidiGenerateContent?key={api_key}`，超时 10s | 连接成功并干净关闭 → PASS；任何异常 → FAIL |
| 2 | Auth Bearer vs x-api-key | 同一请求分别用 Bearer 和 x-api-key 发送 | 记录哪种方式被接受，状态为 INFO（不判断 PASS/FAIL） |

---

## 13. 测试资产

| 文件名 | 用途 | 来源 URL | 特征 |
|--------|------|---------|------|
| `assets/test.jpg` | 视觉测试图片（猫） | `https://http.cat/200` | 包含一只猫的 JPEG 图片 |
| `assets/test.flac` | 语音识别测试音频 | `https://github.com/openai/whisper/raw/main/tests/jfk.flac` | JFK 就职演讲片段，含 "ask not" 和 "country" |
| `assets/test.pdf` | 文档解析测试 PDF | `https://pdfobject.com/pdf/sample.pdf` | 包含可识别标题的 PDF 文件 |

**下载行为**：首次运行时自动下载并缓存，后续运行跳过（幂等）。使用 `--no-assets` 跳过检查。下载超时 60 秒，失败仅打印警告，不中断运行（相关测试会 SKIP）。

---

## 14. 输出规格

### 14.1 日志文件

**路径格式**：`logs/run_{safe_name}_{YYYYMMDD_HHMMSS}.log`

`safe_name` = `name` 参数，空格替换为 `_`，`/` 替换为 `_`。

**日志级别**：
- 文件：`DEBUG`（含所有 httpx 请求/响应头的详细记录）
- 控制台：`INFO`（仅测试结果行）；`-v` 开启时控制台也输出 DEBUG

**日志格式**：`%(asctime)s %(levelname)s %(message)s`  
示例：`2026-04-02 19:50:19,026 INFO [❌ FAIL] A /v1/chat/completions / A6.41 Auto cache hit — cached_tokens=0 on second request`

**响应头记录**：httpx 的 DEBUG 级别日志包含每次响应的完整响应头，含 `X-Oneapi-Request-Id`、`X-Usage-Money`、`Date`（UTC）等字段，可用于追溯具体请求。

### 14.2 报告文件

**路径格式**：`reports/report_{safe_name}_{YYYYMMDD_HHMMSS}.md`

**报告结构**（按顺序）：

```
# LLM API Test Report

**Endpoint**: {base_url}
**Model**: {model}
**Time**: {YYYY-MM-DD HH:MM:SS}
**Total Tests**: N | **Passed**: N | **Failed**: N | **Partial**: N | **Skipped**: N | **Rate Limited**: N

---

## API Compatibility Summary
（5行表格：OpenAI chat / OpenAI responses / Claude / Gemini / Other Endpoints）

---

## Model Transparency
（4行表格：Requested model / Detected format / Model transparency / "What are you?"）

---

## Endpoint Discovery
（仅在运行了 Phase 1 扫描时出现）

---

## {Suite 名称}
（每个有结果的套件一个表格，按套件出现顺序）

---

## Detailed Failures
（仅 FAIL 和 PARTIAL 的条目，用 <details> 折叠）

---

## Not Implemented (Intentionally Excluded)
（固定 5 行表格）
```

**API Compatibility Summary 兼容性评级**（见第15节）：

| 评级 | 显示 |
|------|------|
| 通过率 ≥ 90% | `✅ Full` |
| 通过率 50%–90% | `⚠️ Partial` |
| 通过率 < 50% | `❌ None` |
| 无测试结果（套件未运行） | `⏭️ Skip` |

**Notes 截断**：报告表格中单条 notes 最多显示 200 字符，超出截断。

---

## 15. 兼容性评级算法

报告中 API Compatibility Summary 的评级计算方法：

1. 按 suite 名称前缀筛选 results（排除 INFO 状态）
2. 统计 `status == PASS` 的数量为 `passed`，全部数量为 `total`
3. `ratio = passed / total`（若 `total == 0` 则显示 Skip）
4. `ratio >= 0.9` → Full；`ratio >= 0.5` → Partial；`ratio < 0.5` → None

各 suite 与前缀的对应关系：

| API 格式 | 前缀 |
|---------|------|
| OpenAI /v1/chat/completions | `A /v1/chat/completions` |
| OpenAI /v1/responses | `B /v1/responses` |
| Claude /v1/messages | `C /v1/messages` |
| Gemini generateContent | `D Gemini` |
| Other Endpoints | `E Other` |

注：Proxy Fingerprint 套件的结果不计入 API Compatibility Summary。

---

## 16. 套件实现状态

| 套件标识 | 文件 | 测试项数 | 实现状态 |
|---------|------|---------|---------|
| `openai_chat` | `tests/openai_chat.py` | 53 | ✅ 实现并测试 |
| `openai_responses` | `tests/openai_responses.py` | 12 | ⚠️ 代码完整，本版本未实际运行 |
| `openai_completions` | `tests/openai_completions.py` | 3 | ⚠️ 代码完整，本版本未实际运行 |
| `claude_messages` | `tests/claude_messages.py` | 34 | ✅ 实现并测试 |
| `gemini` | `tests/gemini.py` | 18 | ✅ 实现并测试 |
| `endpoints` | `tests/endpoints.py` | 14 | ✅ 实现并测试 |
| `proxy` | `tests/proxy_fingerprint.py` | 2 | ✅ 实现并测试 |

已实现的套件内**不含**套件间依赖剪枝。每个测试独立执行，父测试失败不会自动跳过子测试。

---

## 17. 已知限制与不测项

### 故意不测

| 功能 | 原因 |
|------|------|
| Claude computer use tool | 需要真实显示环境，无法在 CI 或纯 API 层面验证 |
| OpenAI Realtime API (WebSocket) | 使用不同协议，超出当前工具范围 |
| Chat completions 音频输出 (`modalities: audio`) | 模型支持范围极窄 |
| Cohere `/v2/chat` | 非主流，维护成本高 |
| Gemini Live API（连接探测除外） | WebSocket 会话协议复杂度高 |

### 当前已知行为限制

| 限制 | 描述 |
|------|------|
| 套件内无依赖剪枝 | 若基础请求失败，工具调用等依赖测试仍然执行而非自动 SKIP |
| `openai_responses` / `openai_completions` 未运行 | 这两个套件代码完整但本版本测试记录中无运行结果 |
| 报告为单次运行粒度 | 不支持跨多次运行的汇总报告，多套件结果散落在多个文件中 |
| 缓存统计依赖代理透传 | A6.41、C3.16、C3.17 等测试的通过依赖代理正确透传 `cached_tokens` / `cache_creation_input_tokens` 字段，代理若抹除则必然 FAIL |
| 视觉测试图片质量依赖 URL 可达性 | `https://http.cat/200` 如不可达则视觉 URL 测试失败 |
| `test.flac` 下载可能被 GitHub 限速 | 若下载失败，STT 相关测试（E10-E12）和 Gemini D17 均 SKIP |
