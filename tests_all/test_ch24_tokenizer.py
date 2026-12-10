"""ch24: counting tokens with the heuristic or a real BPE tokenizer."""

from __future__ import annotations

import pytest

from tiny_claude_code.tokenizer import (
    ENV_VAR,
    HeuristicCounter,
    TiktokenCounter,
    TokenizerUnavailable,
    create_token_counter,
)


def test_heuristic_counts_one_token_per_four_characters() -> None:
    counter = HeuristicCounter()

    assert counter.count("") == 0
    assert counter.count("abc") == 0  # floors, like the ch08 estimate
    assert counter.count("abcd") == 1
    assert counter.count("a" * 400) == 100


def test_heuristic_batch_applies_the_floor_once() -> None:
    counter = HeuristicCounter()

    # Ten messages of three characters are six characters total, not ten
    # separate "at least one token" conversations.
    assert counter.count_messages(["abc"] * 10) == 7
    assert counter.count_messages([]) == 0
    assert counter.count_messages(["", ""]) == 0
    assert counter.count_messages(["x"]) == 1


def test_heuristic_underestimates_chinese(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("tiktoken")
    text = "这是一个中文句子，用来测试分词效果。"

    heuristic = HeuristicCounter().count(text)
    real = TiktokenCounter().count(text)

    # The whole point of ch24: CJK is not four characters per token.
    assert heuristic * 3 < real


def test_factory_defaults_to_the_heuristic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)

    assert isinstance(create_token_counter(), HeuristicCounter)


@pytest.mark.parametrize("kind", ["heuristic", "chars", "chars/4"])
def test_factory_accepts_heuristic_aliases(kind: str) -> None:
    assert isinstance(create_token_counter(kind), HeuristicCounter)


@pytest.mark.parametrize("kind", ["tiktoken", "real", "bpe"])
def test_factory_accepts_tiktoken_aliases(kind: str) -> None:
    pytest.importorskip("tiktoken")

    assert isinstance(create_token_counter(kind), TiktokenCounter)


def test_factory_reads_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_VAR, "heuristic")

    assert isinstance(create_token_counter(), HeuristicCounter)


def test_factory_prefers_the_explicit_argument(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ENV_VAR, "tiktoken")

    assert isinstance(create_token_counter("heuristic"), HeuristicCounter)


def test_factory_rejects_unknown_names() -> None:
    with pytest.raises(ValueError, match="unknown tokenizer"):
        create_token_counter("wordpiece")


def test_tiktoken_counts_a_known_string() -> None:
    pytest.importorskip("tiktoken")
    counter = TiktokenCounter()

    assert counter.count("") == 0
    assert counter.count("hello world") == 2
    assert counter.count_messages([]) == 0


def test_tiktoken_batch_is_the_sum_of_the_parts() -> None:
    pytest.importorskip("tiktoken")
    counter = TiktokenCounter()
    texts = ["hello world", "def f(x):", "这是一个测试"]

    assert counter.count_messages(texts) == sum(counter.count(t) for t in texts)


def test_missing_tiktoken_says_how_to_fix_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "tiktoken":
            raise ModuleNotFoundError("No module named 'tiktoken'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(TokenizerUnavailable, match="pip install tiktoken"):
        TiktokenCounter()