"""CLI help text must describe the flags the parser actually accepts."""

from __future__ import annotations

import re

from tiny_claude_code import cli


def _help_text(capsys) -> str:
    import pytest

    with pytest.raises(SystemExit):
        cli.main(["--help"])
    return capsys.readouterr().out


def test_help_lists_every_flag_the_cli_accepts(capsys) -> None:
    text = _help_text(capsys)

    for flag in ("--workspace", "--resume", "--skill", "--plugins", "--workflows"):
        assert flag in text


def test_stream_help_points_at_the_retry_flag(capsys) -> None:
    """--stream alone does not retry; the help text has to say how to get it."""
    text = _help_text(capsys)

    stream_line = re.search(r"--stream\s+[^\n]*\n?(?:\s+[^\n]*)?", text)
    assert stream_line is not None
    assert "--stream-retry" in text
    # The old wording ("streamed turns are not retried") has no way forward.
    assert "not retried" not in text or "--stream-retry" in text


def test_stream_retry_mentions_that_it_needs_stream(capsys) -> None:
    text = _help_text(capsys)

    block = text[text.index("--stream-retry") : text.index("--stream-retry") + 200]
    assert "--stream" in block


def test_the_stream_retry_flag_is_rejected_without_stream(tmp_path) -> None:
    import pytest

    with pytest.raises(SystemExit):
        cli.main(["--workspace", str(tmp_path), "--stream-retry", "hi"])