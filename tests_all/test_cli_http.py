"""The CLI end to end against a fake provider: HTTP, streaming and retries."""

from __future__ import annotations

import json

import pytest

from tiny_claude_code import cli


def _wire_openai(monkeypatch: pytest.MonkeyPatch, base_url: str) -> None:
    """Point the CLI at the fake server through the ch20 environment switches."""
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_BASE_URL", base_url)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("MODEL_ID", "fake-model")


def _text_turn(text: str) -> dict:
    return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}


def _chunks(*pieces: str) -> list[dict]:
    chunks = [{"choices": [{"delta": {"content": piece}}]} for piece in pieces]
    chunks.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    return chunks


def test_task_mode_prints_a_real_http_answer(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    fake_provider,
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider = fake_provider(_text_turn("hello over http"))
    _wire_openai(monkeypatch, provider.base_url)

    cli.main(["--workspace", str(tmp_path), "say hi"])

    assert capsys.readouterr().out.strip() == "hello over http"
    assert provider.requests[0]["path"] == "/v1/chat/completions"


def test_task_mode_streams_a_real_http_answer(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    fake_provider,
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider = fake_provider(_chunks("str", "eamed"))
    _wire_openai(monkeypatch, provider.base_url)

    cli.main(["--workspace", str(tmp_path), "--stream", "say hi"])

    assert capsys.readouterr().out == "streamed\n"
    assert provider.requests[0]["payload"]["stream"] is True


def test_a_retried_stream_reaches_the_server_twice(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    fake_provider,
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider = fake_provider(("error", 429), _chunks("recovered"))
    _wire_openai(monkeypatch, provider.base_url)
    from tiny_claude_code.error_recovery import ErrorHandler

    monkeypatch.setattr(
        cli,
        "ErrorHandler",
        lambda: ErrorHandler(max_retries=1, backoff_seconds=(0,), sleep=lambda _s: None),
    )

    cli.main(["--workspace", str(tmp_path), "--stream", "--stream-retry", "say hi"])

    out = capsys.readouterr().out
    assert "recovered" in out
    assert len(provider.requests) == 2


def test_a_tool_loop_runs_over_http(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    fake_provider,
    capsys: pytest.CaptureFixture[str],
) -> None:
    provider = fake_provider(
        {
            "choices": [
                {
                    "message": {
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "bash",
                                    "arguments": json.dumps({"command": "echo http-tool"}),
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        },
        _text_turn("tool said hi"),
    )
    _wire_openai(monkeypatch, provider.base_url)

    cli.main(["--workspace", str(tmp_path), "use the tool"])

    assert "tool said hi" in capsys.readouterr().out
    # The second request carries the tool result back to the server.
    second = provider.requests[1]["payload"]["messages"]
    assert second[-1]["role"] == "tool"
    assert "http-tool" in second[-1]["content"]


def test_the_conversation_is_saved_as_plain_json(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    fake_provider,
) -> None:
    provider = fake_provider(_chunks("saved"))
    _wire_openai(monkeypatch, provider.base_url)

    cli.main(["--workspace", str(tmp_path), "--stream", "say hi"])

    from tiny_claude_code.session import SessionManager

    sessions = SessionManager(tmp_path).list_sessions()
    assert len(sessions) == 1
    saved = SessionManager(tmp_path).load(str(sessions[0]["id"]))
    assert saved[-1] == {"role": "assistant", "content": [{"type": "text", "text": "saved"}]}


def test_an_http_error_surfaces_to_the_user(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    fake_provider,
) -> None:
    provider = fake_provider(("error", 404))
    _wire_openai(monkeypatch, provider.base_url)

    from tiny_claude_code.llm import OpenAIError

    with pytest.raises(OpenAIError) as excinfo:
        cli.main(["--workspace", str(tmp_path), "say hi"])

    assert excinfo.value.status_code == 404