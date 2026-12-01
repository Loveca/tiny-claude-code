"""ch21: the SSE reader tolerates the other fields a strict server may send."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tiny_claude_code.llm import OpenAIError, _http_stream_transport, _stream_stop_reason


class _FakeResponse:
    """Stands in for ``urllib``'s response: iteration yields raw byte lines."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = [line.encode("utf-8") for line in lines]

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        return None


def _wire(monkeypatch: pytest.MonkeyPatch, lines: list[str]) -> list[dict[str, Any]]:
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda request, timeout=None: _FakeResponse(lines)
    )
    return list(_http_stream_transport("http://t/v1/chat/completions", {}, {}))


def test_only_data_lines_are_decoded(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"choices": [{"delta": {"content": "hi"}}]}

    chunks = _wire(
        monkeypatch,
        [
            "event: message\n",
            "id: 42\n",
            "retry: 1000\n",
            ": keep-alive\n",
            "\n",
            "data: " + json.dumps(payload) + "\n",
            "data: [DONE]\n",
        ],
    )

    assert chunks == [payload]


def test_stream_stops_at_the_done_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    first = {"choices": [{"delta": {"content": "one"}}]}
    ignored = {"choices": [{"delta": {"content": "two"}}]}

    chunks = _wire(
        monkeypatch,
        [
            "data: " + json.dumps(first) + "\n",
            "data: [DONE]\n",
            "data: " + json.dumps(ignored) + "\n",
        ],
    )

    assert chunks == [first]


def test_empty_data_line_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"choices": [{"delta": {"content": "ok"}}]}

    chunks = _wire(monkeypatch, ["data:\n", "data:   \n", "data: " + json.dumps(payload) + "\n"])

    assert chunks == [payload]


def test_http_error_becomes_openai_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.error

    def _raise(request: Any, timeout: Any = None) -> Any:
        raise urllib.error.HTTPError(
            url="http://t",
            code=429,
            msg="Too Many Requests",
            hdrs={"Retry-After": "7"},  # type: ignore[arg-type]
            fp=None,
        )

    monkeypatch.setattr("urllib.request.urlopen", _raise)

    with pytest.raises(OpenAIError) as excinfo:
        list(_http_stream_transport("http://t/v1/chat/completions", {}, {}))

    assert excinfo.value.status_code == 429
    assert excinfo.value.headers.get("Retry-After") == "7"


@pytest.mark.parametrize(
    "finish_reason, expected",
    [("tool_calls", "tool_use"), ("length", "max_tokens"), ("stop", "end_turn"), ("", "end_turn")],
)
def test_finish_reason_mapping(finish_reason: str, expected: str) -> None:
    assert _stream_stop_reason(finish_reason) == expected
