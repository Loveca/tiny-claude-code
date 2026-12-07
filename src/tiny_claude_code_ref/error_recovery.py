"""Retry and fallback handling for LLM calls.

ch07: retry a plain ``chat()`` call with backoff and model fallback.
ch22: retry a streamed turn too — after asking the UI to erase what it printed.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from tiny_claude_code_ref.llm import OpenAIError, StreamAccumulator

#: Status codes worth repeating. Everything else (400/401/404/422…) means the
#: request itself is wrong, so a retry would just fail again.
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504, 529})


class ErrorHandler:
    """Wrap LLM calls with simple retry, token growth, and model fallback."""

    def __init__(
        self,
        max_retries: int = 3,
        backoff_seconds: tuple[float, ...] = (2.0, 4.0, 8.0),
        fallback_models: list[str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.fallback_models = fallback_models or []
        self.sleep = sleep

    def chat(
        self,
        client: Any,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        system: str | None = None,
        max_tokens: int = 8000,
    ) -> Any:
        original_model = getattr(client, "model", None)
        models = [original_model] + self.fallback_models
        models = [model for model in models if model]
        last_error: Exception | None = None

        try:
            for model in models or [None]:
                if model and hasattr(client, "model"):
                    client.model = model
                current_tokens = max_tokens

                for attempt in range(self.max_retries + 1):
                    try:
                        return client.chat(
                            messages, tools=tools, max_tokens=current_tokens, system=system
                        )
                    except Exception as exc:  # noqa: BLE001 - this is a boundary wrapper.
                        last_error = exc
                        if self._is_token_limit(exc) and current_tokens < 64000:
                            current_tokens = min(current_tokens * 2, 64000)
                            continue
                        if self._status_code(exc) == 529:
                            self.sleep(self._retry_after(exc) or self._backoff(attempt))
                            continue
                        if self._status_code(exc) == 429 and attempt < self.max_retries:
                            self.sleep(self._backoff(attempt))
                            continue
                        break
        finally:
            # Restore the original model so the next call starts from the
            # primary model instead of staying stuck on a fallback.
            if original_model is not None and hasattr(client, "model"):
                client.model = original_model

        if last_error is not None:
            raise last_error
        raise RuntimeError("LLM call failed without an exception")

    def chat_stream(
        self,
        client: Any,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        system: str | None = None,
        max_tokens: int = 8000,
        on_text: Callable[[str], None] | None = None,
        on_rewind: Callable[[str], None] | None = None,
    ) -> Any:
        """Stream one turn and retry it without leaving duplicate text behind.

        A retry is attempted when the failure looks transient **and** either
        nothing was shown yet or ``on_rewind`` can take the printed text back.
        Once the budget is spent the error is raised as-is: the text already on
        screen is real model output and stays there.
        """
        attempt = 0
        while True:
            accumulator = StreamAccumulator()
            printed: list[str] = []
            try:
                for event in client.chat_stream(
                    messages, tools=tools, max_tokens=max_tokens, system=system
                ):
                    if getattr(event, "type", None) == "text_delta":
                        text = getattr(event, "text", "") or ""
                        if text:
                            printed.append(text)
                            if on_text is not None:
                                on_text(text)
                    accumulator.feed(event)
                return accumulator.response()
            except Exception as exc:  # noqa: BLE001 - boundary wrapper, like chat().
                visible = "".join(printed)
                if not self._retryable(exc) or attempt >= self.max_retries:
                    raise
                if visible:
                    if on_rewind is None:
                        # Nothing can take the text back, so do not duplicate it.
                        raise
                    on_rewind(visible)
                self.sleep(self._retry_after(exc) or self._backoff(attempt))
                attempt += 1

    def _retryable(self, exc: Exception) -> bool:
        status = self._status_code(exc)
        if status is not None:
            return status in RETRYABLE_STATUS
        # The chat-completions transport reports connection failures without a
        # status code; nothing reached the model, so repeating is safe.
        return isinstance(exc, OpenAIError)

    def _backoff(self, attempt: int) -> float:
        if not self.backoff_seconds:
            return 0
        return self.backoff_seconds[min(attempt, len(self.backoff_seconds) - 1)]

    def _status_code(self, exc: Exception) -> int | None:
        return getattr(exc, "status_code", None)

    def _retry_after(self, exc: Exception) -> float | None:
        headers = getattr(exc, "headers", None) or {}
        value = headers.get("retry-after") or headers.get("Retry-After")
        if value is None:
            return None
        try:
            return float(value)
        except ValueError:
            return None

    def _is_token_limit(self, exc: Exception) -> bool:
        message = str(exc).lower()
        return "max_tokens" in message or (
            "token" in message and "limit" in message
        )

