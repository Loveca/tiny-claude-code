"""ch24-check: the chat-completions clients over a real socket.

Everything else in the suite injects a transport, which leaves the actual
``urllib`` request, the SSE line reader and the HTTP error mapping unexecuted.
These tests start a real server on localhost, so the whole wire path runs.
"""

from __future__ import annotations

import pytest

from conftest import MockLLMClient

from tiny_claude_code.llm import (
    ChatResponse,
    OpenAICompatibleClient,
    OpenAIError,
    StreamAccumulator,
    TextDelta,
    ToolUseArgsDelta,
    ToolUseStart,
)


def _text_turn(text: str) -> dict:
    return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}


def _tool_turn(name: str, arguments: dict) -> dict:
    import json

    return {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(arguments),
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ]
    }


def _chunks(*pieces: str) -> list[dict]:
    chunks = [{"choices": [{"delta": {"content": piece}}]} for piece in pieces]
    chunks.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    return chunks


def _client(base_url: str) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(model="fake-model", api_key="secret", base_url=base_url)


def test_a_plain_chat_runs_over_the_wire(fake_provider) -> None:
    provider = fake_provider(_text_turn("hello from the server"))

    response = _client(provider.base_url).chat(
        [{"role": "user", "content": "hi"}], system="be brief"
    )

    assert isinstance(response, ChatResponse)
    assert response.stop_reason == "end_turn"
    assert response.content[0].text == "hello from the server"


def test_the_request_carries_the_expected_wire_shape(fake_provider) -> None:
    provider = fake_provider(_text_turn("ok"))

    _client(provider.base_url).chat([{"role": "user", "content": "hi"}])

    request = provider.requests[0]
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["Authorization"] == "Bearer secret"
    assert request["headers"]["Content-Type"] == "application/json"
    assert request["payload"]["model"] == "fake-model"
    assert request["payload"]["messages"] == [{"role": "user", "content": "hi"}]


def test_a_tool_call_travels_back_as_blocks(fake_provider) -> None:
    provider = fake_provider(_tool_turn("bash", {"command": "ls"}))

    response = _client(provider.base_url).chat([{"role": "user", "content": "list"}])

    assert response.stop_reason == "tool_use"
    assert response.content[0].name == "bash"
    assert response.content[0].input == {"command": "ls"}


def test_an_http_error_becomes_an_openai_error(fake_provider) -> None:
    provider = fake_provider(("error", 429))

    with pytest.raises(OpenAIError) as excinfo:
        _client(provider.base_url).chat([{"role": "user", "content": "hi"}])

    assert excinfo.value.status_code == 429
    assert excinfo.value.headers.get("Retry-After") == "1"


def test_streaming_runs_over_the_wire(fake_provider) -> None:
    provider = fake_provider(_chunks("Hel", "lo!"))

    events = list(_client(provider.base_url).chat_stream([{"role": "user", "content": "hi"}]))

    assert [event.type for event in events] == [
        "text_delta",
        "text_delta",
        "message_stop",
    ]
    assert "".join(event.text for event in events if isinstance(event, TextDelta)) == "Hello!"
    assert provider.requests[0]["payload"]["stream"] is True
    assert provider.requests[0]["headers"]["Accept"] == "text/event-stream"


def test_streamed_tool_fragments_arrive_over_the_wire(fake_provider) -> None:
    provider = fake_provider(
        [
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_9",
                                    "function": {"name": "bash", "arguments": '{"comm'},
                                }
                            ]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'and": "ls"}'}}]}}
                ]
            },
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        ]
    )
    accumulator = StreamAccumulator()

    for event in _client(provider.base_url).chat_stream([{"role": "user", "content": "hi"}]):
        accumulator.feed(event)

    response = accumulator.response()
    assert response.stop_reason == "tool_use"
    assert response.content[0].id == "call_9"
    assert response.content[0].input == {"command": "ls"}


def test_a_streaming_http_error_is_an_openai_error(fake_provider) -> None:
    provider = fake_provider(("error", 503))

    with pytest.raises(OpenAIError) as excinfo:
        list(_client(provider.base_url).chat_stream([{"role": "user", "content": "hi"}]))

    assert excinfo.value.status_code == 503


def test_the_stream_reader_tolerates_extra_sse_fields(fake_provider) -> None:
    """The server may send ``event:`` lines; only ``data:`` carries payloads."""
    provider = fake_provider(_chunks("only once"))

    events = [
        event
        for event in _client(provider.base_url).chat_stream([{"role": "user", "content": "hi"}])
        if isinstance(event, TextDelta)
    ]

    assert [event.text for event in events] == ["only once"]


def test_a_missing_server_is_a_connection_error() -> None:
    # Port 1 on localhost refuses connections on every platform we support.
    with pytest.raises(OpenAIError) as excinfo:
        _client("http://127.0.0.1:1/v1").chat([{"role": "user", "content": "hi"}])

    assert excinfo.value.status_code is None


def test_the_mock_client_is_still_usable_alongside(fake_provider) -> None:
    """The fake provider must not disturb the in-process mocks."""
    provider = fake_provider(_text_turn("network"))
    mock = MockLLMClient()
    mock.add_text_response("in-process")

    assert _client(provider.base_url).chat([{"role": "user", "content": "hi"}]).content[0].text == "network"
    assert mock.chat([{"role": "user", "content": "hi"}]).content[0].text == "in-process"