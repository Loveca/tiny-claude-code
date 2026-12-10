"""Token counting for the context budget.

ch08 estimated tokens as "characters divided by four". That is a fine first
approximation for English prose and a bad one for Chinese, for code, and for
JSON tool output — the places a coding agent actually spends its budget.

ch24 makes the counter pluggable: the heuristic stays the default so nothing
changes, and a real BPE tokenizer can be turned on when it is installed.
"""

from __future__ import annotations

import os
from typing import Sequence

DEFAULT_KIND = "heuristic"

#: Environment variable that selects a counter. Unset means "heuristic".
ENV_VAR = "TINY_CLAUDE_CODE_TOKENIZER"


class TokenizerUnavailable(RuntimeError):
    """Raised when a real tokenizer was asked for but is not installed."""


class TokenCounter:
    """Count tokens for one text, or for a batch of message texts.

    ``count_messages`` exists because the heuristic floor ("a non-empty
    conversation is at least one token") has to apply to the batch, not to
    every message — otherwise a history of ten tiny messages would be counted
    as ten tokens.
    """

    name = "base"

    def count(self, text: str) -> int:
        raise NotImplementedError

    def count_messages(self, texts: Sequence[str]) -> int:
        total = sum(self.count(text) for text in texts)
        return max(1, total) if any(texts) else 0


class HeuristicCounter(TokenCounter):
    """One token per four characters — the ch08 estimate, kept as the default."""

    name = "chars/4"
    chars_per_token = 4

    def count(self, text: str) -> int:
        return len(text) // self.chars_per_token

    def count_messages(self, texts: Sequence[str]) -> int:
        chars = sum(len(text) for text in texts)
        return max(1, chars // self.chars_per_token) if chars else 0


class TiktokenCounter(TokenCounter):
    """Real BPE counting through ``tiktoken`` (optional dependency).

    ch24: import inside ``__init__`` so the package keeps working without it.
    """

    name = "tiktoken"

    def __init__(self, encoding_name: str = "cl100k_base") -> None:
        try:
            import tiktoken
        except ModuleNotFoundError as exc:  # pragma: no cover - depends on env.
            raise TokenizerUnavailable(
                "tiktoken is not installed; run 'pip install tiktoken' or keep "
                f"the heuristic counter (unset {ENV_VAR})"
            ) from exc
        self.encoding_name = encoding_name
        self._encoding = tiktoken.get_encoding(encoding_name)

    def count(self, text: str) -> int:
        if not text:
            return 0
        return len(self._encoding.encode(text))

    def count_messages(self, texts: Sequence[str]) -> int:
        total = sum(self.count(text) for text in texts)
        return max(1, total) if total else 0


def create_token_counter(kind: str | None = None) -> TokenCounter:
    """Build a counter by name, defaulting to the heuristic one.

    Names: ``heuristic`` (alias ``chars``) and ``tiktoken`` (alias ``real``).
    The environment variable ``TINY_CLAUDE_CODE_TOKENIZER`` is honoured when no
    explicit name is given. Asking for tiktoken without it installed raises
    ``TokenizerUnavailable`` instead of silently counting differently.
    """
    chosen = (kind or os.environ.get(ENV_VAR) or DEFAULT_KIND).strip().lower()
    if chosen in {"heuristic", "chars", "chars/4", ""}:
        return HeuristicCounter()
    if chosen in {"tiktoken", "real", "bpe"}:
        return TiktokenCounter()
    raise ValueError(
        f"unknown tokenizer {chosen!r}; use 'heuristic' or 'tiktoken'"
    )