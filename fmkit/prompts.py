"""Prompt templates and context budgeting.

The on-device model sees roughly 8K tokens (~32K characters) and that budget has
to cover *both* the prompt and the reply, so every template here truncates its
variable input well below the window and pins the output shape.
"""

from __future__ import annotations

from collections.abc import Iterable

from fmkit.config import CHARS_PER_TOKEN, MAX_CONTEXT_TOKENS

__all__ = [
    "MAX_INPUT_CHARS",
    "SYSTEM_PREAMBLE",
    "cmd_messages",
    "commit_messages",
    "doc_messages",
    "estimate_tokens",
    "explain_messages",
    "name_messages",
    "truncate_smart",
]

#: Characters we allow ourselves to put in a single prompt. 18K chars is roughly
#: 4.5K tokens, which leaves room for the reply and for chat-template overhead
#: inside the ~8K window.
#: Hard cap on the user-supplied text a prompt template embeds. Kept well
#: inside the smallest real window (4096 tokens on M1/M2, minus the reply
#: reserve) so every template is valid on every Mac.
MAX_INPUT_CHARS = 6_000

TRUNCATION_TEMPLATE = "\n... [{omitted} characters omitted] ...\n"

SYSTEM_PREAMBLE = (
    "You are fmk, a command line coding assistant running on a small on-device model. "
    "Your context window is small (as little as 4K tokens), so stay focused: "
    "answer only what was asked, "
    "never invent file contents or APIs that are not in the input, and respect the exact "
    "output format requested. Plain text only, no markdown fences unless asked."
)


def estimate_tokens(text: str) -> int:
    """Cheap upper-ish estimate of the token count of ``text``."""
    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def truncate_smart(text: str, max_chars: int, *, head_ratio: float = 0.6) -> str:
    """Trim ``text`` to ``max_chars`` while keeping both its start and its end.

    Diffs and compiler errors are most informative at the beginning (what
    changed / which file) and at the end (the actual error). Cutting only the
    tail — the naive approach — throws the interesting part away.

    The returned string always contains the head, a marker with the number of
    omitted characters, and the tail, and is never longer than ``max_chars``.
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if not 0.0 <= head_ratio <= 1.0:
        raise ValueError("head_ratio must be between 0 and 1")
    if len(text) <= max_chars:
        return text
    if max_chars <= len(TRUNCATION_TEMPLATE.format(omitted=0)) + 2:
        # Pathologically small budget: keep the head only, no marker.
        return text[:max_chars]

    # The marker's own width depends on the number of digits in the omitted
    # count, so solve for that count in a couple of fixed-point iterations.
    omitted = len(text) - max_chars
    for _ in range(6):
        marker = TRUNCATION_TEMPLATE.format(omitted=omitted)
        kept = max_chars - len(marker)
        updated = len(text) - kept
        if updated == omitted:
            break
        omitted = updated
    marker = TRUNCATION_TEMPLATE.format(omitted=omitted)
    kept = max_chars - len(marker)

    head = int(kept * head_ratio)
    tail = kept - head
    tail_text = text[len(text) - tail :] if tail > 0 else ""
    return text[:head] + marker + tail_text


def _messages(system: str, user: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": f"{SYSTEM_PREAMBLE}\n\n{system}"},
        {"role": "user", "content": user},
    ]


def _truncated(value: str, max_chars: int) -> str:
    return truncate_smart(value, max_chars)


def _file_summary(files: Iterable[str]) -> str:
    names = list(files)
    if not names:
        return ""
    shown = names[:40]
    lines = "\n".join(f"- {name}" for name in shown)
    if len(names) > len(shown):
        lines += f"\n- ... and {len(names) - len(shown)} more files"
    return lines


def commit_messages(
    diff: str,
    *,
    files: Iterable[str] = (),
    stat: str = "",
    style: str = "conventional",
    max_chars: int = MAX_INPUT_CHARS,
) -> list[dict[str, str]]:
    """Prompt for ``fmk commit``."""
    files = list(files)
    summary = _file_summary(files)
    system = (
        "Task: write a git commit message for the diff below.\n"
        f"Style: {style} commits, shaped exactly '<type>(<scope>): <subject>'.\n"
        "Allowed types: feat, fix, docs, refactor, test, chore, perf, build, ci.\n"
        "Rules:\n"
        "- Subject: imperative mood, lowercase first word, at most 72 characters, "
        "no trailing period.\n"
        "- Body: optional, one blank line after the subject, at most three short "
        "lines explaining why.\n"
        "- Describe only changes visible in the input; never invent files or intent.\n"
        "- If a hunk is marked as omitted, do not describe the omitted part.\n"
        "- Output the commit message only: no code fences, quotes, or preamble."
    )
    stat_block = truncate_smart(stat.strip(), 1_200) if stat.strip() else ""
    header_parts = []
    if summary:
        header_parts.append(f"Changed files:\n{summary}")
    if stat_block:
        header_parts.append(f"Diff stat:\n{stat_block}")
    header = "\n\n".join(header_parts)
    if header:
        header += "\n\n"
    budget = max(max_chars - len(header), 512)
    user = f"{header}Diff:\n{_truncated(diff, budget)}"
    return _messages(system, user)


def explain_messages(
    error_text: str,
    *,
    language: str | None = None,
    max_chars: int = MAX_INPUT_CHARS,
) -> list[dict[str, str]]:
    """Prompt for ``fmk explain``."""
    language_hint = f"Detected language/runtime: {language}.\n" if language else ""
    system = (
        "Task: explain a compiler or runtime error to a developer.\n"
        "Answer in exactly three short sections, in this order:\n"
        "Cause: one or two sentences naming the real problem.\n"
        "Fix: the smallest concrete change, with a short code snippet if needed.\n"
        "Prevention: one sentence on how to avoid it next time.\n"
        "If the log is truncated or ambiguous, say which line you need instead of guessing."
    )
    user = f"{language_hint}Error output:\n{_truncated(error_text, max_chars)}"
    return _messages(system, user)


def cmd_messages(
    description: str,
    *,
    shell: str = "bash",
    os_name: str = "macOS",
    max_chars: int = MAX_INPUT_CHARS,
) -> list[dict[str, str]]:
    """Prompt for ``fmk cmd``."""
    system = (
        f"Task: turn a request into exactly one {shell} command for {os_name}.\n"
        "Rules:\n"
        "- Reply with one single line: the command itself, no prompt, no numbering.\n"
        "- No markdown fences, no trailing explanation on the same line.\n"
        "- Prefer the standard macOS tool for the job; avoid GNU-only flags.\n"
        "- Never emit destructive or privileged commands unless the request says so "
        "explicitly; if the request is ambiguous, reply with UNSUPPORTED and one short reason."
    )
    return _messages(system, f"Request: {_truncated(description, max_chars)}")


def name_messages(
    kind: str,
    description: str,
    *,
    style: str = "snake",
    language: str | None = None,
    max_chars: int = MAX_INPUT_CHARS,
) -> list[dict[str, str]]:
    """Prompt for ``fmk name``."""
    language_hint = f"Language: {language}.\n" if language else ""
    system = (
        f"Task: suggest names for a {kind}.\n"
        f"Format: five lines, ranked best first, each 'name: one short reason'.\n"
        f"Style: {style} case, ASCII letters and digits only, no quotes, no markdown.\n"
        "Names must be specific and short; do not repeat synonyms of the same idea."
    )
    user = f"{language_hint}Description: {_truncated(description, max_chars)}"
    return _messages(system, user)


def doc_messages(
    code: str,
    *,
    style: str = "google",
    symbol: str | None = None,
    language: str | None = None,
    max_chars: int = MAX_INPUT_CHARS,
) -> list[dict[str, str]]:
    """Prompt for ``fmk doc``."""
    language_hint = f"Language: {language}.\n" if language else ""
    target = f"Symbol to document: {symbol}.\n" if symbol else ""
    system = (
        "Task: write a short docstring for the given code.\n"
        f"Style: {style} docstring conventions.\n"
        "Rules:\n"
        "- Document behaviour only: what it does, parameters, return value, raised errors.\n"
        "- At most five lines; no examples unless the behaviour is non-obvious.\n"
        "- Output only the docstring body, without the surrounding triple quotes."
    )
    user = f"{language_hint}{target}Code:\n{_truncated(code, max_chars)}"
    return _messages(system, user)


def fits_context(text: str, *, reserve_tokens: int = 1024) -> bool:
    """True when ``text`` plus a reply reserve still fits the model window."""
    return estimate_tokens(text) + reserve_tokens <= MAX_CONTEXT_TOKENS
