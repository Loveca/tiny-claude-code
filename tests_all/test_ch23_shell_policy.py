"""ch23: the shell tool refuses policy violations before spawning a shell."""

from __future__ import annotations

from pathlib import Path

import pytest

from tiny_claude_code.shell_policy import ShellPolicy
from tiny_claude_code.tools.shell import ShellTool


def _tool(tmp_path: Path) -> ShellTool:
    return ShellTool(workspace=tmp_path)


@pytest.mark.parametrize(
    "command",
    [
        "sudo apt-get install curl",
        "shutdown -h now",
        "mkfs.ext4 /dev/sdb1",
        "systemctl restart nginx",
    ],
)
def test_blocked_commands_never_run(tmp_path: Path, command: str) -> None:
    result = _tool(tmp_path).execute(command)

    assert result.startswith("Error: blocked by shell policy")
    assert "exit_code" not in result


@pytest.mark.parametrize(
    "command",
    [
        "FOO=bar sudo ls",
        "env sudo ls",
        "command sudo ls",
        "exec sudo ls",
        "nohup sudo ls &",
        "nice -n 10 sudo ls",
        "timeout 10 sudo ls",
    ],
)
def test_wrappers_do_not_hide_a_blocked_command(
    tmp_path: Path, command: str
) -> None:
    """Assignments and env/exec/nohup wrappers put the real word later."""
    result = _tool(tmp_path).execute(command)

    assert "blocked by shell policy" in result
    assert "not allowed" in result


@pytest.mark.parametrize(
    "command",
    [
        "timeout -s KILL 10 sudo ls",
        "timeout -k 5 10 sudo ls",
        "timeout --signal=KILL 10 sudo ls",
        "nice -n 10 sudo ls",
    ],
)
def test_wrapper_options_that_take_a_value_are_skipped(
    tmp_path: Path, command: str
) -> None:
    """The value after ``-s`` is not an option; the scan has to step over it."""
    result = _tool(tmp_path).execute(command)

    assert "blocked by shell policy" in result
    assert "not allowed" in result


@pytest.mark.parametrize(
    "command",
    ["rm -rf build", "ls && rm -rf build", "git push --force", "git reset --hard HEAD~3"],
)
def test_destructive_patterns_are_refused(tmp_path: Path, command: str) -> None:
    result = _tool(tmp_path).execute(command)

    assert "blocked by shell policy" in result


@pytest.mark.parametrize(
    "command",
    [
        'echo "rm -rf /"',
        "grep \"rm -rf\" README.md",
        "echo 'chmod 777' note",
    ],
)
def test_destructive_text_inside_quotes_is_not_a_command(
    tmp_path: Path, command: str
) -> None:
    """Quoted text is data; only a command outside quotes can destroy anything."""
    assert ShellPolicy().review(command, tmp_path) is None


def test_a_comment_does_not_count_as_destructive(tmp_path: Path) -> None:
    assert ShellPolicy().review("echo hi # rm -rf /", tmp_path) is None


@pytest.mark.parametrize("command", ["cat .env", "cat ~/.ssh/id_rsa", "cat .aws/credentials"])
def test_secret_paths_are_refused(tmp_path: Path, command: str) -> None:
    result = _tool(tmp_path).execute(command)

    assert "looks like a secret" in result


@pytest.mark.parametrize(
    "command",
    ["cat my.env", "ls my.environment.md", "cat myid_rsa", "cat mycredentials.json"],
)
def test_names_that_merely_contain_a_secret_pattern_are_allowed(
    tmp_path: Path, command: str
) -> None:
    """``.env`` inside ``my.env`` is part of a longer word, not a secret file."""
    assert ShellPolicy().review(command, tmp_path) is None


@pytest.mark.parametrize(
    "command",
    ["echo x > ../outside.txt", "echo x >> /etc/passwd", "ls 2> ../err.log"],
)
def test_redirects_outside_the_workspace_are_refused(tmp_path: Path, command: str) -> None:
    result = _tool(tmp_path).execute(command)

    assert "redirects outside the workspace" in result


@pytest.mark.parametrize(
    "command",
    ["echo x>../outside.txt", "echo x>>/etc/passwd", "ls 2>../err.log"],
)
def test_redirects_without_a_leading_space_are_refused(
    tmp_path: Path, command: str
) -> None:
    """``echo x>../outside.txt`` is a write too; the old regex required a space."""
    result = _tool(tmp_path).execute(command)

    assert "redirects outside the workspace" in result


def test_redirects_inside_the_workspace_are_allowed(tmp_path: Path) -> None:
    result = _tool(tmp_path).execute("echo hello > note.txt")

    assert "exit_code: 0" in result
    assert (tmp_path / "note.txt").read_text(encoding="utf-8").strip() == "hello"


def test_dev_null_is_not_treated_as_an_escape(tmp_path: Path) -> None:
    # The redirect is what the policy judges; the command itself is portable so
    # the assertion does not depend on /dev/null existing on the host.
    tool = _tool(tmp_path)

    assert tool.validate_command("echo quiet > /dev/null") is None


@pytest.mark.parametrize(
    "command",
    [
        "echo hi | tee ../outside.txt",
        "tee -a /etc/x",
        "cp a.txt ../outside.txt",
        "mv a.txt /etc/passwd",
        "cp -t /tmp a b",
    ],
)
def test_commands_that_write_to_a_path_argument_are_refused(
    tmp_path: Path, command: str
) -> None:
    """tee/cp/mv write to an argument, not a redirect, so the redirect scan misses them."""
    result = _tool(tmp_path).execute(command)

    assert "writes outside the workspace" in result


def test_writes_inside_the_workspace_are_allowed(tmp_path: Path) -> None:
    tool = _tool(tmp_path)

    assert tool.validate_command("cp a.txt out.txt") is None
    assert tool.validate_command("tee note.txt") is None


@pytest.mark.parametrize("command", ["echo $(whoami)", "echo `id`"])
def test_command_substitution_is_refused(tmp_path: Path, command: str) -> None:
    result = _tool(tmp_path).execute(command)

    assert "command substitution" in result


@pytest.mark.parametrize(
    "command",
    [
        'sh -c "sudo ls"',
        "bash -c 'shutdown -h now'",
        "cmd /c dir",
        "powershell -Command Get-Item",
    ],
)
def test_a_nested_shell_is_refused(tmp_path: Path, command: str) -> None:
    """The -c payload is invisible to the other checks, so the whole form is refused."""
    result = _tool(tmp_path).execute(command)

    assert "blocked by shell policy" in result


def test_a_shell_script_invocation_is_allowed(tmp_path: Path) -> None:
    # Only ``-c`` hides a payload; running a file is a normal command.
    assert ShellPolicy().review("bash script.sh", tmp_path) is None


@pytest.mark.parametrize(
    "command",
    [
        "env -S 'sudo ls'",
        'env --split-string="sudo ls"',
        'env -iS "rm -rf /"',
    ],
)
def test_env_split_string_is_refused(tmp_path: Path, command: str) -> None:
    """``env -S`` takes a whole command line as an argument."""
    result = _tool(tmp_path).execute(command)

    assert "blocked by shell policy" in result


def test_plain_env_usage_is_still_allowed(tmp_path: Path) -> None:
    assert ShellPolicy().review("env FOO=bar python x", tmp_path) is None
    assert ShellPolicy().review("env -u PATH python x", tmp_path) is None


@pytest.mark.parametrize("command", ["cd .. && ls", "cd /tmp; ls", "ls && cd ../.. && pwd"])
def test_cd_out_of_the_workspace_is_refused(tmp_path: Path, command: str) -> None:
    result = _tool(tmp_path).execute(command)

    assert "leaves the workspace" in result


@pytest.mark.parametrize(
    "command",
    ["cd -P /tmp && ls", "cd -L /tmp && ls", "pushd .. && ls", "pushd /tmp && ls"],
)
def test_cd_options_and_pushd_are_checked_too(tmp_path: Path, command: str) -> None:
    """-P is an option; the directory is the next word. pushd moves too."""
    result = _tool(tmp_path).execute(command)

    assert "leaves the workspace" in result


def test_pushd_with_a_stack_offset_is_not_treated_as_an_escape(tmp_path: Path) -> None:
    # ``+1`` is a stack offset, not a directory; it must not be reported as an escape.
    assert ShellPolicy().cd_target("pushd +1", tmp_path) is None


def test_cd_inside_the_workspace_is_allowed(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()

    tool = _tool(tmp_path)

    assert tool.validate_command("cd pkg && echo ok") is None


def test_ordinary_commands_still_work(tmp_path: Path) -> None:
    result = _tool(tmp_path).execute("echo still-usable")

    assert "exit_code: 0" in result
    assert "still-usable" in result


def test_python_inline_code_is_not_mistaken_for_substitution(tmp_path: Path) -> None:
    result = _tool(tmp_path).execute('python -c "print(1 + 1)"')

    assert "exit_code: 0" in result
    assert "2" in result


def test_custom_policy_can_be_injected(tmp_path: Path) -> None:
    class EverythingIsFine(ShellPolicy):
        def review(self, command: str, workspace: str | Path) -> str | None:
            return None

        def cd_target(self, command: str, workspace: str | Path) -> str | None:
            return None

    tool = ShellTool(workspace=tmp_path, policy=EverythingIsFine())

    assert "exit_code" in tool.execute("rm -rf nothing-here")


def test_policy_refusal_is_a_normal_tool_result(tmp_path: Path) -> None:
    """The agent loop turns any string into a tool_result, so no exception."""

    tool = _tool(tmp_path)

    assert tool.validate_command("sudo ls") is not None
    assert tool.validate_command("ls") is None