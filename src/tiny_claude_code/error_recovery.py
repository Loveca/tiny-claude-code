"""Retry and fallback handling for LLM calls.

ch07: retry a plain ``chat()`` call with backoff and model fallback.
ch22: retry a streamed turn too — after asking the UI to erase what it printed.
"""
from __future__ import annotations
import time
from typing import Any, Callable

#: Status codes worth repeating. Everything else (400/401/404/422…) means the
#: request itself is wrong, so a retry would just fail again.
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504, 529})

class ErrorHandler:
    """Wrap LLM calls with simple retry, token growth, and model fallback."""

    def __init__(self, max_retries: int=3, backoff_seconds: tuple[float, ...]=(2.0, 4.0, 8.0), fallback_models: list[str] | None=None, sleep: Callable[[float], None]=time.sleep) -> None:
        raise NotImplementedError('TODO: implement __init__')

    def chat(self, client: Any, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None=None, system: str | None=None, max_tokens: int=8000) -> Any:
        raise NotImplementedError('TODO: implement chat')

    def chat_stream(self, client: Any, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None=None, system: str | None=None, max_tokens: int=8000, on_text: Callable[[str], None] | None=None, on_rewind: Callable[[str], None] | None=None) -> Any:
        """Stream one turn and retry it without leaving duplicate text behind.

        ch22: a retry is attempted when the failure looks transient and either
        nothing was shown yet or ``on_rewind`` can take the printed text back.
        Build a fresh accumulator per attempt, decide retryability *before*
        rewinding, and once the budget is spent raise as-is — the text already
        on screen stays there.
        """
        raise NotImplementedError('TODO: implement chat_stream')

    def _retryable(self, exc: Exception) -> bool:
        """Status codes in RETRYABLE_STATUS, plus status-less connection errors."""
        raise NotImplementedError('TODO: implement _retryable')

    def _backoff(self, attempt: int) -> float:
        raise NotImplementedError('TODO: implement _backoff')

    def _status_code(self, exc: Exception) -> int | None:
        raise NotImplementedError('TODO: implement _status_code')

    def _retry_after(self, exc: Exception) -> float | None:
        raise NotImplementedError('TODO: implement _retry_after')

    def _is_token_limit(self, exc: Exception) -> bool:
        raise NotImplementedError('TODO: implement _is_token_limit')