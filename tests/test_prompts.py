"""Tests for prompt templates and the 8K-context budgeting helpers."""

from __future__ import annotations

import re

import pytest

from fmkit.prompts import (
    MAX_INPUT_CHARS,
    SYSTEM_PREAMBLE,
    TRUNCATION_TEMPLATE,
    cmd_messages,
    commit_messages,
    doc_messages,
    estimate_tokens,
    explain_messages,
    fits_context,
    name_messages,
    truncate_smart,
)

LONG_TEXT = "".join(f"line {index:05d} of a very long log\n" for index in range(2000))


def _system_and_user(messages: list[dict[str, str]]) -> tuple[str, str]:
    assert [message["role"] for message in messages] == ["system", "user"]
    return messages[0]["content"], messages[1]["content"]


# -- truncate_smart ---------------------------------------------------------
def test_truncate_smart_keeps_short_text_intact() -> None:
    assert truncate_smart("short", 100) == "short"


def test_truncate_smart_keeps_head_and_tail() -> None:
    text = "HEAD-" + ("x" * 5000) + "-TAIL"
    result = truncate_smart(text, 400)
    assert len(result) <= 400
    assert result.startswith("HEAD-")
    assert result.endswith("-TAIL")
    match = re.search(r"\.\.\. \[(\d+) characters omitted\] \.\.\.", result)
    assert match, "expected a truncation marker"
    omitted = int(match.group(1))
    marker_len = len(TRUNCATION_TEMPLATE.format(omitted=omitted))
    assert omitted + (len(result) - marker_len) == len(text)
    assert omitted > 4000


@pytest.mark.parametrize("budget", [300, 1000, 5000])
@pytest.mark.parametrize("size", [6_000, 50_000])
def test_truncate_smart_accounts_for_every_character(budget: int, size: int) -> None:
    text = "".join(str(index % 10) for index in range(size))
    result = truncate_smart(text, budget)
    assert len(result) <= budget
    match = re.search(r"\.\.\. \[(\d+) characters omitted\] \.\.\.", result)
    assert match
    omitted = int(match.group(1))
    marker_len = len(TRUNCATION_TEMPLATE.format(omitted=omitted))
    assert omitted + (len(result) - marker_len) == size
    assert result.startswith(text[:1])


def test_truncate_smart_respects_max_chars_exactly() -> None:
    for budget in (80, 120, 401, 1000):
        assert len(truncate_smart(LONG_TEXT, budget)) <= budget


def test_truncate_smart_head_ratio_is_configurable() -> None:
    text = "A" * 1000 + "B" * 1000
    head_heavy = truncate_smart(text, 200, head_ratio=0.9)
    tail_heavy = truncate_smart(text, 200, head_ratio=0.1)
    assert head_heavy.count("A") > tail_heavy.count("A")
    assert tail_heavy.count("B") > head_heavy.count("B")


@pytest.mark.parametrize("budget", [0, -1])
def test_truncate_smart_rejects_non_positive_budget(budget: int) -> None:
    with pytest.raises(ValueError):
        truncate_smart("text", budget)


@pytest.mark.parametrize("ratio", [-0.1, 1.5])
def test_truncate_smart_rejects_bad_ratio(ratio: float) -> None:
    with pytest.raises(ValueError):
        truncate_smart(LONG_TEXT, 500, head_ratio=ratio)


def test_truncate_smart_degenerates_gracefully_for_tiny_budget() -> None:
    assert truncate_smart("abcdefghij", 5) == "abcde"


# -- message builders -------------------------------------------------------
def test_commit_messages_shape() -> None:
    diff = "diff --git a/a.py b/a.py\n+print('hi')\n"
    system, user = _system_and_user(
        commit_messages(diff, files=["a.py", "b.py"], style="conventional")
    )
    assert SYSTEM_PREAMBLE in system
    assert "conventional" in system
    assert "Changed files:" in user
    assert "- a.py" in user
    assert diff in user


def test_commit_messages_truncate_huge_diff() -> None:
    _system, user = _system_and_user(commit_messages(LONG_TEXT, max_chars=2000))
    assert len(user) <= 2000 + 100  # header + truncation marker tolerance
    assert "characters omitted" in user


def test_commit_messages_list_the_overflowing_files_as_a_count() -> None:
    files = [f"src/module_{index}.py" for index in range(50)]
    _system, user = _system_and_user(commit_messages("diff", files=files))
    assert "and 10 more files" in user


def test_explain_messages_asks_for_three_sections() -> None:
    system, user = _system_and_user(explain_messages("TypeError: bad", language="python"))
    assert "Cause:" in system
    assert "Fix:" in system
    assert "Prevention:" in system
    assert "Detected language/runtime: python" in user
    assert "TypeError: bad" in user


def test_cmd_messages_demands_one_line_and_a_shell() -> None:
    system, user = _system_and_user(cmd_messages("find files modified today", shell="zsh"))
    assert "zsh" in system
    assert "UNSUPPORTED" in system
    assert user == "Request: find files modified today"


def test_cmd_messages_truncates_absurd_input() -> None:
    _system, user = _system_and_user(cmd_messages(LONG_TEXT, max_chars=500))
    assert len(user) <= 520


def test_name_messages_asks_for_five_ranked_names() -> None:
    system, user = _system_and_user(
        name_messages("branch", "add per user rate limiting", style="kebab")
    )
    assert "five lines" in system
    assert "kebab" in system
    assert "add per user rate limiting" in user


def test_doc_messages_includes_style_and_symbol() -> None:
    system, user = _system_and_user(
        doc_messages("def parse(x): ...", style="numpy", symbol="parse")
    )
    assert "numpy" in system
    assert "Symbol to document: parse" in user
    assert "triple quotes" in system


@pytest.mark.parametrize(
    "builder",
    [
        lambda: commit_messages(LONG_TEXT),
        lambda: explain_messages(LONG_TEXT),
        lambda: cmd_messages(LONG_TEXT),
        lambda: name_messages("var", LONG_TEXT),
        lambda: doc_messages(LONG_TEXT),
    ],
)
def test_default_budget_keeps_prompts_inside_the_context_window(builder) -> None:
    messages = builder()
    total = sum(len(message["content"]) for message in messages)
    assert total < MAX_INPUT_CHARS + 3000
    assert fits_context("x" * total)


def test_estimate_tokens_and_fits_context() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("1234") == 1
    assert estimate_tokens("x" * 4000) == 1000
    assert fits_context("hello")
    assert not fits_context("x" * (MAX_INPUT_CHARS * 4))
