"""Tests for ch02: Shell Tool."""

from tiny_claude_code.tools.shell import ShellTool


def test_shell_schema_has_required_command() -> None:
    tool = ShellTool()
    schema = tool.schema

    assert schema["name"] == "bash"
    assert "command" in schema["input_schema"]["required"]


def test_shell_executes_command() -> None:
    tool = ShellTool()

    result = tool.execute("python -c \"print('hello')\"")

    assert "exit_code: 0" in result
    assert "hello" in result


def test_shell_runs_in_bound_workspace(tmp_path) -> None:
    tool = ShellTool(workspace=tmp_path)

    result = tool.execute("python -c \"from pathlib import Path; print(Path.cwd().name)\"")

    assert tmp_path.name in result


def test_shell_reports_nonzero_exit() -> None:
    tool = ShellTool()

    result = tool.execute("python -c \"import sys; sys.exit(7)\"")

    assert "exit_code: 7" in result


def test_shell_rejects_empty_command() -> None:
    tool = ShellTool()

    result = tool.execute("   ")

    assert "empty" in result.lower()


def test_shell_rejects_too_long_command() -> None:
    tool = ShellTool()

    result = tool.execute("x" * (tool.max_command_length + 1))

    assert "too long" in result.lower()


def test_shell_timeout() -> None:
    tool = ShellTool()

    result = tool.execute("python -c \"import time; time.sleep(2)\"", timeout=1)

    assert "timed out" in result.lower()


def test_shell_truncates_long_output() -> None:
    tool = ShellTool(max_output_chars=80)

    result = tool.execute(
        "python -c \"print('start'); print('x' * 100); print('end')\""
    )

    assert "[truncated" in result
    assert "start" in result
    assert "end" in result


def test_shell_keeps_stderr_when_output_is_truncated() -> None:
    tool = ShellTool(max_output_chars=80)

    result = tool.execute(
        "python -c \"import sys; print('x' * 500); print('boom', file=sys.stderr)\""
    )

    assert "[truncated" in result
    assert "boom" in result


def test_shell_replaces_bytes_it_cannot_decode(tmp_path) -> None:
    # A command that writes invalid bytes used to make the reader thread raise
    # UnicodeDecodeError, leaving stdout as None: the tool then reported a
    # successful run with no output at all.
    (tmp_path / "bad.py").write_text(
        "import sys\nsys.stdout.buffer.write(b'\\xff\\xfeok')\n", encoding="utf-8"
    )
    tool = ShellTool(workspace=tmp_path)

    result = tool.execute("python bad.py")

    assert "exit_code: 0" in result
    assert "ok" in result
