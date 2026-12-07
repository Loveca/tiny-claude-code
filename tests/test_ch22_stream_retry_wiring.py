"""ch22: rewinding and retrying plugged into the loop and the CLI."""

from __future__ import annotations

from typing import Any

import pytest

from tiny_claude_code.agent import agent_loop
from tiny_claude_code.cli import StreamPrinter, main
from tiny_claude_code.llm import MessageStop, OpenAIError, TextDelta


class FlakyStream:
    """Fails once mid-stream, then completes."""

    def __init__(self, failure: BaseException, first_text: str = "half ") -> None:
        self.failure = failure
        self.first_text = first_text
        self.calls = 0

    def chat_stream(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        self.calls += 1
        if self.calls == 1:
            if self.first_text:
                yield TextDelta(text=self.first_text)
            raise self.failure
        yield TextDelta(text="recovered")
        yield MessageStop()


def test_rewind_erases_the_current_line(capsys: pytest.CaptureFixture[str]) -> None:
    printer = StreamPrinter()
    printer("half ")
    capsys.readouterr()  # ignore what normal printing produced

    printer.rewind("half ")

    assert capsys.readouterr().out == "\x1b[2K\r"
    assert printer.shown_finally("half ") is False


def test_rewind_climbs_one_line_per_newline(capsys: pytest.CaptureFixture[str]) -> None:
    printer = StreamPrinter()
    printer("one\ntwo\n")
    capsys.readouterr()

    printer.rewind("one\ntwo\n")

    assert capsys.readouterr().out == "\x1b[2K\x1b[1A\x1b[2K\x1b[1A\x1b[2K\r"
    assert printer.tail == ""


def test_rewind_ignores_empty_text(capsys: pytest.CaptureFixture[str]) -> None:
    StreamPrinter().rewind("")

    assert capsys.readouterr().out == ""


def test_rewind_of_text_longer_than_the_tail_clears_it() -> None:
    printer = StreamPrinter()
    printer("short")

    printer.rewind("something much longer")

    assert printer.tail == ""


def test_loop_retries_a_streamed_turn_when_rewind_is_given() -> None:
    from tiny_claude_code.error_recovery import ErrorHandler

    client = FlakyStream(OpenAIError("429", status_code=429))
    printer = StreamPrinter()
    printed: list[str] = []
    messages: list[dict[str, Any]] = [{"role": "user", "content": "hi"}]
    handler = ErrorHandler(
        max_retries=1, backoff_seconds=(0,), sleep=lambda _seconds: None
    )

    def on_text(text: str) -> None:
        printed.append(text)
        printer(text)

    final = agent_loop(
        messages,
        client=client,
        error_handler=handler,
        on_text=on_text,
        on_rewind=printer.rewind,
    )

    assert final == "recovered"
    assert printed == ["half ", "recovered", "\n"]
    assert client.calls == 2


def test_loop_does_not_retry_without_a_rewind_callback() -> None:
    from tiny_claude_code.error_recovery import ErrorHandler

    client = FlakyStream(OpenAIError("429", status_code=429))
    messages: list[dict[str, Any]] = [{"role": "user", "content": "hi"}]
    handler = ErrorHandler(
        max_retries=3, backoff_seconds=(0, 0, 0), sleep=lambda _seconds: None
    )

    with pytest.raises(OpenAIError):
        agent_loop(
            messages,
            client=client,
            error_handler=handler,
            on_text=lambda text: None,
        )

    assert client.calls == 1


def test_stream_retry_requires_the_stream_flag(tmp_path) -> None:
    with pytest.raises(SystemExit):
        main(["--workspace", str(tmp_path), "--stream-retry", "say hi"])


def test_cli_retries_when_both_flags_are_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from tiny_claude_code import cli
    from tiny_claude_code.error_recovery import ErrorHandler

    client = FlakyStream(OpenAIError("429", status_code=429))
    monkeypatch.setattr(cli, "create_client", lambda: client)
    monkeypatch.setattr(
        cli,
        "ErrorHandler",
        lambda: ErrorHandler(
            max_retries=1, backoff_seconds=(0,), sleep=lambda _seconds: None
        ),
    )

    main(["--workspace", str(tmp_path), "--stream", "--stream-retry", "say hi"])

    out = capsys.readouterr().out
    assert "recovered" in out
    assert client.calls == 2


def test_cli_does_not_retry_without_the_retry_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from tiny_claude_code import cli

    client = FlakyStream(OpenAIError("429", status_code=429))
    monkeypatch.setattr(cli, "create_client", lambda: client)

    with pytest.raises(OpenAIError):
        main(["--workspace", str(tmp_path), "--stream", "say hi"])

    assert client.calls == 1