# Apple Foundation Models — research notes

Verified facts behind fmkit's design. Facts marked **[fact]** come from Apple
documentation or the published `fm(1)` man page; **[community]** means
reproduced by more than one independent developer; **[unverified]** is left
explicitly open.

## `fm` CLI

- **[fact]** `fm` ships pre-installed with macOS 27 (`/usr/bin/fm`), built on the
  Foundation Models framework (WWDC26 session 334:
  <https://developer.apple.com/videos/play/wwdc2026/334/>).
- **[fact]** Commands documented in the man page
  (<https://keith.github.io/xcode-man-pages/fm.1.html>): `fm respond` (single
  prompt), `fm chat`, `fm serve`, plus model/provider and license helpers.

## `fm serve` HTTP API

| Method | Path | Notes |
|---|---|---|
| POST | `/v1/chat/completions` | OpenAI Chat Completions |
| GET | `/v1/models` | lists `system` and `pcc` |
| GET | `/health` | model status and `limit_reached` |

- Base URL `http://127.0.0.1:1976/v1`, default port **1976**, loopback only.
  **[community: 4 independent sources]** — the man page documents `--host`
  / `--port` / `--socket` flags but not the defaults.
- No authentication: any API key is ignored. Do not expose the port.

### Request behaviour

| Field / feature | Status |
|---|---|
| `model` | required: `system` (on-device) or `pcc` (Private Cloud Compute) |
| `messages` | supported, including the `system` role and multi-turn |
| `stream` | supported; **defaults to `true` when omitted** — always send `"stream": false` for a single JSON reply **[community]** |
| `max_tokens` | ignored **[community]** |
| `max_completion_tokens` | works; `finish_reason` still reports `stop` when cut **[community]** |
| `response_format: {"type": "json_schema"}` | supported — best for `fmk cmd` / `fmk name` **[community]** |
| `response_format: {"type": "json_object"}` | rejected ("Use 'json_schema' instead.") |
| tool calling | **[unverified]** — conflicting reports; do not build on it |
| `/v1/responses`, `/v1/embeddings` | not available |
| guardrail hit | HTTP **500**, not 400 **[community]** |

## Context window

- **[fact]** Apple: "the on-device foundation model has a context window of 4096
  tokens per session", and the budget is shared by prompts, instructions, and
  responses (<https://developer.apple.com/documentation/FoundationModels/managing-the-context-window>).
- **[fact]** WWDC26 session 241 prints `model.contextSize == 8192`
  (<https://developer.apple.com/videos/play/wwdc2026/241/>).
- **[community]** Resolution: two on-device models — *AFM 3 Core Advanced*
  (8192 tokens, M3+ with 12 GB+) and *AFM 3 Core* (4096 tokens, M1/M2).
  Sources: <https://github.com/Arthur-Ficial/apfel>,
  <https://apfel.franzai.com/a/apfel-vs-fm/>.
- Practical rule: budget against the **4096 floor**, keep a safety margin, and
  budget the reply inside the same window (fmkit uses `MAX_CONTEXT_TOKENS =
  4096` and `MAX_INPUT_CHARS = 6000`).
- Over-budget sessions fail with
  "The session's transcript exceeded the model's context size" — treat it as an
  error, not an empty reply.
- `pcc` raises the window to **32,000 tokens** (WWDC26 session 241) but
  **[community]** it only works when launched from Terminal.app.

## License caveat

The macOS 27 license accepted with `sudo fm license` contains:
*"YOU ARE ALSO AGREEING TO NOT PROGRAMMATICALLY ACCESS OR USE APPLE MODELS
THROUGH APPLE SOFTWARE OR SERVICES EXCEPT AS EXPRESSLY PERMITTED."*
fmkit drives `fm serve` programmatically — read that clause before relying on
this tool or distributing it.

## Implications for fmkit

1. Defaults: `FM_BASE_URL=http://127.0.0.1:1976/v1`, `FM_MODEL=system`.
2. Always send `"stream": false`; parse one JSON object per request.
3. Prefer `response_format: json_schema` for machine-readable commands
   (`cmd`, `name`), plain text elsewhere.
4. Handle HTTP 500 (guardrails) and context-overflow messages explicitly.
5. Keep prompts inside 4096 tokens: truncate inputs, never assume 8K.
