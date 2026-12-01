"""ch21: the CLI's end-of-turn printing, shared by task mode and the REPL."""

from __future__ import annotations

import pytest

from tiny_claude_code.cli import StreamPrinter, _after_task, _after_turn


def test_without_streaming_the_answer_is_printed_with_margins(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _after_turn(None, "hello")

    assert capsys.readouterr().out == "\nhello\n\n"


def test_task_mode_prints_the_answer_plainly(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _after_task(None, "hello")

    assert capsys.readouterr().out == "hello\n"


def test_task_mode_skips_an_answer_that_was_streamed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    printer = StreamPrinter()
    printer("hello")
    printer("\n")
    capsys.readouterr()

    _after_task(printer, "hello")

    assert capsys.readouterr().out == ""


def test_task_mode_prints_an_unstreamed_tail(
    capsys: pytest.CaptureFixture[str],
) -> None:
    printer = StreamPrinter()
    printer("working")
    printer("\n")
    capsys.readouterr()

    _after_task(printer, "Error: maximum number of turns reached.")

    assert capsys.readouterr().out == "Error: maximum number of turns reached.\n"


def test_streamed_answer_only_gets_a_blank_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    printer = StreamPrinter()
    printer("hello")
    printer("\n")
    capsys.readouterr()

    _after_turn(printer, "hello")

    assert capsys.readouterr().out == "\n"


def test_unstreamed_tail_message_is_still_printed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    printer = StreamPrinter()
    printer("working")
    printer("\n")
    capsys.readouterr()

    _after_turn(printer, "Error: maximum number of turns reached.")

    out = capsys.readouterr().out
    assert "maximum number of turns" in out
    assert out.startswith("\n")


def test_empty_response_with_streaming_only_adds_margins(
    capsys: pytest.CaptureFixture[str],
) -> None:
    printer = StreamPrinter()
    printer("some text")
    printer("\n")
    capsys.readouterr()

    _after_turn(printer, "")

    # An empty response is never "already shown", so it takes the print path —
    # which for an empty string is just the surrounding blank lines.
    assert capsys.readouterr().out == "\n\n\n"
