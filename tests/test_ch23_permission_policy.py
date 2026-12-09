"""ch23: the permission hook asks about what the policy would refuse."""

from __future__ import annotations

from typing import Any

from tiny_claude_code.permissions import PermissionManager


def _manager(tmp_path: Any, answer: str = "y") -> tuple[PermissionManager, list[str]]:
    asked: list[str] = []

    def prompt(tool_name: str, tool_input: dict[str, Any], reason: str) -> str:
        asked.append(reason)
        return answer

    return PermissionManager(workspace=tmp_path, prompt_user=prompt), asked


def test_policy_reasons_become_prompts(tmp_path) -> None:
    permissions, asked = _manager(tmp_path)

    assert permissions.check("bash", {"command": "git reset --hard HEAD~1"}) is None
    assert len(asked) == 1
    assert "potentially destructive" in asked[0]
    assert "git reset --hard" in asked[0]


def test_redirect_escapes_are_asked_about(tmp_path) -> None:
    permissions, asked = _manager(tmp_path)

    permissions.check("bash", {"command": "echo x > ../outside.txt"})

    assert asked and "redirects outside the workspace" in asked[0]


def test_secret_reads_are_asked_about(tmp_path) -> None:
    permissions, asked = _manager(tmp_path)

    permissions.check("bash", {"command": "cat .env"})

    assert asked and "looks like a secret" in asked[0]


def test_ordinary_commands_are_not_asked_about(tmp_path) -> None:
    permissions, asked = _manager(tmp_path)

    assert permissions.check("bash", {"command": "python -m pytest -q"}) is None
    assert asked == []


def test_denying_the_prompt_blocks_the_command(tmp_path) -> None:
    permissions, _ = _manager(tmp_path, answer="n")

    result = permissions.check("bash", {"command": "git push --force"})

    assert result is not None
    assert "Permission denied" in result


def test_policy_is_injectable(tmp_path) -> None:
    from tiny_claude_code.shell_policy import ShellPolicy

    class NothingIsDestructive(ShellPolicy):
        def review(self, command: str, workspace: Any) -> str | None:
            return None

    asked: list[str] = []
    permissions = PermissionManager(
        workspace=tmp_path,
        prompt_user=lambda *args: asked.append(args[2]) or "y",
        policy=NothingIsDestructive(),
    )

    assert permissions.check("bash", {"command": "git reset --hard"}) is None
    assert asked == []
