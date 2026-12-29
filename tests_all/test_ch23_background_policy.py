"""ch23: background commands go through the shell policy too."""

from __future__ import annotations

from pathlib import Path

import pytest

from tiny_claude_code.background import BackgroundManager, BackgroundSubmitTool
from tiny_claude_code.shell_policy import ShellPolicy


def test_background_submit_refuses_a_blocked_command(tmp_path: Path) -> None:
    manager = BackgroundManager(tmp_path)
    try:
        with pytest.raises(ValueError, match="blocked by shell policy"):
            manager.submit("sudo ls")
        assert manager.tasks == {}
    finally:
        manager.shutdown()


def test_background_tool_returns_policy_error(tmp_path: Path) -> None:
    manager = BackgroundManager(tmp_path)
    try:
        result = BackgroundSubmitTool(manager).execute("sudo ls")

        assert result.startswith("Error: blocked by shell policy")
        assert "exit_code" not in result
        assert manager.tasks == {}
    finally:
        manager.shutdown()


@pytest.mark.parametrize(
    "command",
    [
        "echo x > ../outside.txt",
        "echo hi | tee ../outside.txt",
        "sh -c 'sudo ls'",
        "cd .. && ls",
    ],
)
def test_background_refuses_escapes(tmp_path: Path, command: str) -> None:
    manager = BackgroundManager(tmp_path)
    try:
        result = BackgroundSubmitTool(manager).execute(command)

        assert "blocked by shell policy" in result
        assert manager.tasks == {}
    finally:
        manager.shutdown()


def test_background_ordinary_command_is_still_accepted(tmp_path: Path) -> None:
    manager = BackgroundManager(tmp_path)
    try:
        task_id = manager.submit("python -c \"print('ok')\"")

        assert task_id in manager.tasks
    finally:
        manager.shutdown()


def test_background_empty_command_is_refused(tmp_path: Path) -> None:
    manager = BackgroundManager(tmp_path)
    try:
        result = BackgroundSubmitTool(manager).execute("   ")

        assert "cannot be empty" in result
        assert manager.tasks == {}
    finally:
        manager.shutdown()


def test_background_policy_is_injectable(tmp_path: Path) -> None:
    class NothingIsBlocked(ShellPolicy):
        def review(self, command: str, workspace: object) -> str | None:
            return None

        def cd_target(self, command: str, workspace: object) -> str | None:
            return None

    manager = BackgroundManager(tmp_path, policy=NothingIsBlocked())
    try:
        task_id = manager.submit("python -c \"print('ok')\"")

        assert task_id in manager.tasks
    finally:
        manager.shutdown()