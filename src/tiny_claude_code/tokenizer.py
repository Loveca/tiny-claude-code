"""Token counting for the context budget.

ch08 estimated tokens as "characters divided by four". That is a fine first
approximation for English prose and a bad one for Chinese, code, and JSON tool
output — the places a coding agent actually spends its budget.

ch24: implement the pluggable counter. The heuristic stays the default so
nothing changes; a real tokenizer can be turned on when it is installed.
"""
from __future__ import annotations
import os
from typing import Sequence
DEFAULT_KIND = 'heuristic'
ENV_VAR = 'TINY_CLAUDE_CODE_TOKENIZER'

class TokenizerUnavailable(RuntimeError):
    """Raised when a real tokenizer was asked for but is not installed."""

class TokenCounter:
    """Count tokens for one text, or for a batch of message texts.

    ``count_messages`` exists because the heuristic floor ("a non-empty
    conversation is at least one token") has to apply to the batch, not to
    every message — otherwise a history of ten tiny messages would be counted
    as ten tokens.
    """
    name = 'base'

    def count(self, text: str) -> int:
        raise NotImplementedError('TODO: implement count')

    def count_messages(self, texts: Sequence[str]) -> int:
        raise NotImplementedError('TODO: implement count_messages')

class HeuristicCounter(TokenCounter):
    """One token per four characters — the ch08 estimate, kept as the default."""
    name = 'chars/4'
    chars_per_token = 4

    def count(self, text: str) -> int:
        raise NotImplementedError('TODO: implement count')

    def count_messages(self, texts: Sequence[str]) -> int:
        """Apply the floor to the character total, not to each message."""
        raise NotImplementedError('TODO: implement count_messages')

class TiktokenCounter(TokenCounter):
    """Real BPE counting through ``tiktoken`` (optional dependency).

    ch24: import inside ``__init__`` so the package keeps working without it,
    and raise TokenizerUnavailable with an install hint when it is missing.
    """
    name = 'tiktoken'

    def __init__(self, encoding_name: str='cl100k_base') -> None:
        raise NotImplementedError('TODO: implement __init__')

    def count(self, text: str) -> int:
        raise NotImplementedError('TODO: implement count')

    def count_messages(self, texts: Sequence[str]) -> int:
        raise NotImplementedError('TODO: implement count_messages')

def create_token_counter(kind: str | None=None) -> TokenCounter:
    """Build a counter by name, defaulting to the heuristic one.

    ch24: honour ``TINY_CLAUDE_CODE_TOKENIZER`` when no name is given, accept
    the heuristic aliases (heuristic/chars/chars/4) and the real ones
    (tiktoken/real/bpe), and raise ValueError for anything else — a silently
    ignored typo would make the user think real counting is on.
    """
    raise NotImplementedError('TODO: implement create_token_counter')