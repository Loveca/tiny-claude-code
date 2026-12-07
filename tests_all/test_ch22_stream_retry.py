"""ch22: retrying a streamed turn without leaving duplicate text."""

from __future__ import annotations

from typing import Any

import pytest

from tiny_claude_code.error_recovery import ErrorHandler
from tiny_claude_code.llm import (
    MessageStop,
    OpenAIError,
    TextDelta,
    ToolUseArgsDelta,
    ToolUseStart,
)


class ScriptedStream:
    """Serves one scripted turn per call, then repeats the last script.

    Each script is a list of events; an exception instance in the list is
    raised at that point instead of being yielded.
    """

    def __init__(self, *scripts: list[Any]) -> None:
        self.scripts = list(scripts)
        self.calls = 0

    def chat_stream(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        index = min(self.calls, len(self.scripts) - 1)
        self.calls += 1
        for item in self.scripts[index]:
            if isinstance(item, BaseException):
                raise item
            yield item


def _handler(**kwargs: Any) -> ErrorHandler:
    return ErrorHandler(
        max_retries=kwargs.pop("max_retries", 3),
        backoff_seconds=(0, 0, 0),
        sleep=lambda _seconds: None,
        **kwargs,
    )


def test_failure_before_any_text_is_retried_silently() -> None:
    client = ScriptedStream(
        [OpenAIError("boom", status_code=503)],
        [TextDelta(text="recovered"), MessageStop()],
    )
    printed: list[str] = []
    rewound: list[str] = []

    response = _handler().chat_stream(
        client, [{"role": "user", "content": "hi"}],
        on_text=printed.append, on_rewind=rewound.append,
    )

    assert printed == ["recovered"]
    assert rewound == []  # nothing was on screen, so nothing to erase
    assert client.calls == 2
    assert [block.text for block in response.content] == ["recovered"]


def test_text_shown_before_the_failure_is_rewound_first() -> None:
    client = ScriptedStream(
        [TextDelta(text="half "), TextDelta(text="an answer"), OpenAIError("429", status_code=429)],
        [TextDelta(text="full answer"), MessageStop()],
    )
    printed: list[str] = []
    rewound: list[str] = []

    response = _handler().chat_stream(
        client, [{"role": "user", "content": "hi"}],
        on_text=printed.append, on_rewind=rewound.append,
    )

    assert rewound == ["half an answer"]
    assert printed == ["half ", "an answer", "full answer"]
    assert [block.text for block in response.content] == ["full answer"]


def test_without_a_rewind_callback_shown_text_is_not_retried() -> None:
    client = ScriptedStream(
        [TextDelta(text="half "), OpenAIError("429", status_code=429)],
        [TextDelta(text="never"), MessageStop()],
    )
    printed: list[str] = []

    with pytest.raises(OpenAIError):
        _handler().chat_stream(
            client, [{"role": "user", "content": "hi"}], on_text=printed.append
        )

    assert printed == ["half "]
    assert client.calls == 1


def test_budget_exhaustion_keeps_the_text_already_shown() -> None:
    client = ScriptedStream(
        [TextDelta(text="a"), OpenAIError("429", status_code=429)]
    )
    rewound: list[str] = []

    with pytest.raises(OpenAIError):
        _handler(max_retries=2).chat_stream(
            client, [{"role": "user", "content": "hi"}],
            on_rewind=rewound.append,
        )

    # Two retries were rewound, the last failure is surfaced as-is.
    assert rewound == ["a", "a"]
    assert client.calls == 3


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_client_errors_are_not_retried(status: int) -> None:
    client = ScriptedStream([OpenAIError("bad request", status_code=status)])

    with pytest.raises(OpenAIError):
        _handler().chat_stream(client, [{"role": "user", "content": "hi"}])

    assert client.calls == 1


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504, 529])
def test_transient_statuses_are_retried(status: int) -> None:
    client = ScriptedStream(
        [OpenAIError("transient", status_code=status)],
        [TextDelta(text="ok"), MessageStop()],
    )

    response = _handler().chat_stream(client, [{"role": "user", "content": "hi"}])

    assert client.calls == 2
    assert [block.text for block in response.content] == ["ok"]


def test_connection_failures_are_retried() -> None:
    client = ScriptedStream(
        [OpenAIError("connection failed")],
        [TextDelta(text="ok"), MessageStop()],
    )

    response = _handler().chat_stream(client, [{"role": "user", "content": "hi"}])

    assert client.calls == 2
    assert response.content[0].text == "ok"


def test_unknown_exceptions_are_not_retried() -> None:
    client = ScriptedStream([ValueError("a bug, not a network problem")])

    with pytest.raises(ValueError):
        _handler().chat_stream(client, [{"role": "user", "content": "hi"}])

    assert client.calls == 1


def test_retry_after_header_controls_the_wait() -> None:
    sleeps: list[float] = []
    client = ScriptedStream(
        [OpenAIError("slow down", status_code=429, headers={"Retry-After": "7"})],
        [TextDelta(text="ok"), MessageStop()],
    )
    handler = ErrorHandler(
        max_retries=1, backoff_seconds=(0.5,), sleep=sleeps.append
    )

    handler.chat_stream(client, [{"role": "user", "content": "hi"}])

    assert sleeps == [7.0]


def test_backoff_is_used_without_a_retry_after_header() -> None:
    sleeps: list[float] = []
    client = ScriptedStream(
        [OpenAIError("slow down", status_code=503)],
        [TextDelta(text="ok"), MessageStop()],
    )
    handler = ErrorHandler(max_retries=1, backoff_seconds=(0.25,), sleep=sleeps.append)

    handler.chat_stream(client, [{"role": "user", "content": "hi"}])

    assert sleeps == [0.25]


def test_tool_arguments_are_rebuilt_after_a_retry() -> None:
    client = ScriptedStream(
        [
            ToolUseStart(id="t1", name="bash"),
            ToolUseArgsDelta(partial_json='{"command": "l'),
            OpenAIError("429", status_code=429),
        ],
        [
            ToolUseStart(id="t1", name="bash"),
            ToolUseArgsDelta(partial_json='{"command": "ls"}'),
            MessageStop(stop_reason="tool_use"),
        ],
    )

    response = _handler().chat_stream(client, [{"role": "user", "content": "hi"}])

    assert response.stop_reason == "tool_use"
    assert response.content[0].input == {"command": "ls"}