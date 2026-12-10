"""ch24: the context budget can count with a real tokenizer."""

from __future__ import annotations

from typing import Any, Sequence

import pytest

from tiny_claude_code.context import ContextManager
from tiny_claude_code.tokenizer import HeuristicCounter, TokenCounter


class FixedCounter(TokenCounter):
    """Returns a canned count so the assertions do not depend on the encoding."""

    name = "fixed"

    def __init__(self, value: int) -> None:
        self.value = value
        self.seen: list[Sequence[str]] = []

    def count(self, text: str) -> int:
        return self.value

    def count_messages(self, texts: Sequence[str]) -> int:
        self.seen.append(list(texts))
        return self.value if texts else 0


def _messages() -> list[dict[str, Any]]:
    return [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": [{"type": "text", "text": "world"}]},
    ]


def test_default_counter_matches_the_ch08_estimate() -> None:
    manager = ContextManager()

    assert isinstance(manager.counter, HeuristicCounter)
    assert manager.estimate_tokens([{"role": "user", "content": "a" * 40}]) == 10


def test_an_injected_counter_drives_the_estimate() -> None:
    counter = FixedCounter(1234)
    manager = ContextManager(counter=counter)

    assert manager.estimate_tokens(_messages()) == 1234
    # Dict blocks are flattened by ch08's _content_to_text, type field included.
    assert counter.seen == [["hello", "text\nworld"]]


def test_the_counter_receives_every_message_text() -> None:
    counter = FixedCounter(1)
    manager = ContextManager(counter=counter)
    messages = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "second"},
        {"role": "user", "content": "third"},
    ]

    manager.estimate_tokens(messages)

    assert counter.seen == [["first", "second", "third"]]


def test_block_dicts_are_flattened_before_counting() -> None:
    counter = FixedCounter(1)
    manager = ContextManager(counter=counter)

    manager.estimate_tokens(
        [
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": "out"},
                ],
            }
        ]
    )

    # ch08's flattening keeps every value; ch24 does not change that on purpose.
    assert counter.seen == [["tool_result\nt1\nout"]]


def test_empty_history_is_zero_regardless_of_counter() -> None:
    assert ContextManager(counter=FixedCounter(99)).estimate_tokens([]) == 0


def test_a_higher_count_triggers_compaction_earlier() -> None:
    """Same history, different counters: the budget is what moves."""
    messages = [
        {"role": "user", "content": "x" * 400},
        {"role": "assistant", "content": "y" * 400},
    ]
    lenient = ContextManager(max_tokens=1000, counter=FixedCounter(10))
    strict = ContextManager(max_tokens=1000, counter=FixedCounter(5000))

    assert lenient.estimate_tokens(messages) < lenient.target_tokens
    assert strict.estimate_tokens(messages) > strict.target_tokens


def test_compaction_still_runs_with_a_real_counter() -> None:
    pytest.importorskip("tiktoken")
    from tiny_claude_code.tokenizer import TiktokenCounter

    long_text = "这是一个很长的中文段落，用来确认压缩逻辑在真实分词器下仍然工作。" * 40
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": long_text},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "ok"},
            ],
        },
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "z" * 9000},
            ],
        },
    ]
    manager = ContextManager(
        max_tokens=2000, target_tokens=500, counter=TiktokenCounter()
    )

    manager.compact(messages)

    # The oversized tool result was trimmed even though the counter is real.
    tool_result = messages[2]["content"][0]["content"]
    assert len(tool_result) < 9000
    assert "truncated by context budget" in tool_result


def test_the_environment_can_select_tiktoken(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("tiktoken")
    monkeypatch.setenv("TINY_CLAUDE_CODE_TOKENIZER", "tiktoken")

    manager = ContextManager()

    assert manager.counter.name == "tiktoken"