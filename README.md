# fmkit

> Small, focused developer tools powered by the on-device Apple Foundation Model.

## why?

macOS 27 exposes Apple's Foundation Models to developers outside of apps. It ships with a
built-in `fm` command line tool that can talk to the on-device model, and `fm serve` starts a
local OpenAI-compatible chat completions server on your Mac.

The catch is the size of the model: its context window is only about **8K tokens**, which is too
small for long agent prompts and tool lists — but plenty for small, focused jobs.

**fmkit** is a set of CLI tools built around exactly those jobs. Every command sends one short,
purpose-built prompt, truncates oversized input from the middle (keeping both ends) and prints
something you can paste straight into your workflow.

## Status

The package skeleton, HTTP client, prompt templates, tests and CI are in place, and the first
command is implemented:

| Command | Purpose | State |
|---|---|---|
| `fmk commit` | commit message from the staged diff (+ git hook installer) | **implemented** |
| `fmk explain` | explain a compiler or runtime error in plain language | not implemented (issue #3) |
| `fmk cmd` | natural language → one shell command, confirmed before running | not implemented (issue #4) |
| `fmk name` | name suggestions for variables, functions and branches | not implemented (issue #5) |
| `fmk doc` | short docstrings for public symbols | not implemented (issue #6) |

Unimplemented commands exit with status `3` and a one-line message, so scripts can tell "not
built yet" apart from "something broke".

## Requirements

- macOS 27 with the Foundation Model available (`fm serve` reachable)
- Python **3.11+**
- No runtime dependencies — the package is stdlib only

## Install

```bash
pipx install fmkit
# or
uv tool install fmkit
```

From a checkout:

```bash
pipx install .
# or
python -m pip install --user .
```

## Usage

Start the local model server once (outside fmkit):

```bash
fm serve                      # OpenAI-compatible endpoint on 127.0.0.1
```

Then:

```bash
fmk --help
fmk --version
fmk commit --no-edit
fmk explain build.log
pbpaste | fmk explain -
fmk cmd "find files modified today"
fmk name var "number of login attempts before lockout"
fmk doc src/fmkit/client.py --style google
```

All other commands are stubs for now: they parse their flags, then print
`fmk <command>: not implemented yet — tracked as issue #N` on stderr.

### `fmk commit`

```bash
fmk commit                  # staged diff; prints the message and offers to commit when interactive
fmk commit --no-edit        # print the message only (scripts, CI)
fmk commit --staged-only    # never fall back to unstaged changes
fmk commit --print          # show the exact request without calling the model
fmk commit --install-hook   # write .git/hooks/prepare-commit-msg (idempotent, keeps your own hook)
```

It reads `git diff --staged`, falls back to `git diff` when nothing is staged, reduces the diff to
the model's budget (file list, diff stat, middle-out truncation), and validates the reply as a
conventional commit (`type(scope): lowercase summary`). One repair attempt is made before it gives
up with exit `7`. With stdin closed it never prompts.

## Configuration

Configuration comes from the environment; flags override it for a single run.

| Env var | Flag | Default | Meaning |
|---|---|---|---|
| `FM_BASE_URL` | `--base-url` | `http://127.0.0.1:1976/v1` | OpenAI-compatible base URL (`/chat/completions` is appended) |
| `FM_MODEL` | `--model` | `system` | `system` (on-device) or `pcc` (Private Cloud Compute) |
| `FM_API_KEY` | — | unset | sent as `Authorization: Bearer …` when set |
| `FM_TIMEOUT` | `--timeout` | `60` | per-request timeout in seconds |
| `FM_MAX_RETRIES` | — | `2` | retries for timeouts, connection errors and `429` (`500` means a guardrail hit: never retried) |

Example:

```bash
export FM_BASE_URL=http://127.0.0.1:1976/v1
export FM_MODEL=system
export FM_TIMEOUT=30
```

`FM_API_KEY` is only needed if your endpoint requires one; fmkit never writes it to disk or logs.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | success |
| `1` | the endpoint failed or returned an unusable answer |
| `2` | bad flags or invalid configuration |
| `3` | command not implemented yet |
| `130` | interrupted (Ctrl-C) |

## Design notes

- **One request per command.** The model sees a system preamble, a task contract and a truncated
  payload — no conversation history, no tool lists.
- **Middle truncation.** `prompts.truncate_smart()` keeps the head and the tail of long input
  (diffs, compiler logs) and drops the middle, because the interesting parts are at both ends.
- **Prompts stay under ~4.5K tokens** (`MAX_INPUT_CHARS = 18_000`) so the reply still fits the
  ~8K window.
- **Retries are conservative.** Timeouts, connection errors, 408/409/425/429 and 5xx are retried
  with exponential backoff; 4xx client errors fail immediately.
- **Streaming is off.** `POST /chat/completions` is always sent with `"stream": false`.

## Development

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest
```

or with uv:

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
.venv/bin/pytest
```

The test suite never touches the network: `tests/mock_server.py` runs an in-process
OpenAI-compatible server on a loopback port and records the requests it receives.

## Limitations

- Linux/Windows CI only checks the Python side; the real `fm serve` endpoint is macOS-only and
  cannot be exercised in CI.
- The context window is **not a fixed 8K**: 4096 tokens on M1/M2 and 8192 on M3+ with
  12 GB+ of RAM. Prompt and reply share the budget, so fmkit budgets against 4096.
  behaviour is documented — see issue #7.
- The 8K window is an assumption baked into prompt budgeting; if the model exposes a different
  window, adjust `MAX_CONTEXT_TOKENS` and `MAX_INPUT_CHARS` in `fmkit/`.
- Files are processed one at a time; there is no repository-wide indexing or caching.

## License

MIT — see [LICENSE](LICENSE).

## Model limits

- The context window is **not a fixed 8K**: 4096 tokens on M1/M2 and 8192 on
  M3+ with 12 GB+ of RAM. The prompt and the reply share that budget, and
  fmkit budgets against the 4096 floor so prompts stay valid on every Mac.
- Accepted model names are `system` (on-device, default) and `pcc`
  (Private Cloud Compute). Anything else is routed to `--model-provider`
  or rejected.
- `fm serve` listens on loopback only and does not authenticate; any
  `FM_API_KEY` is ignored. Do not expose the port.

## Before you rely on this

The macOS 27 license you accept with `sudo fm license` includes a clause
that you agree **not to programmatically access or use Apple Models through
Apple software or services except as expressly permitted**. fmkit drives
`fm serve` programmatically, so read that clause before relying on this
tool or distributing it.
