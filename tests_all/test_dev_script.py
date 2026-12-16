"""The dev script must not turn a failing run into a passing command.

Before this, ``dev.py test`` called ``subprocess.run`` without checking the
return code, so a red test run still exited 0 — CI stayed green while tests
were failing. These tests pin the propagation.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import scripts.dev as dev


class _FakeResult:
    def __init__(self, returncode: int) -> None:
        self.returncode = returncode


def _no_copy(*args: Any, **kwargs: Any) -> None:
    return None


def test_a_passing_run_returns_normally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dev.shutil, "copy2", _no_copy)
    monkeypatch.setattr(dev.subprocess, "run", lambda *a, **k: _FakeResult(0))

    result = dev.cmd_test(SimpleNamespace(all=True, ch=None, ref=True))

    assert result is None


def test_a_failing_all_run_exits_with_the_test_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dev.shutil, "copy2", _no_copy)
    monkeypatch.setattr(dev.subprocess, "run", lambda *a, **k: _FakeResult(1))

    with pytest.raises(SystemExit) as excinfo:
        dev.cmd_test(SimpleNamespace(all=True, ch=None, ref=False))

    assert excinfo.value.code == 1


def test_a_failing_single_chapter_run_exits_with_the_test_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dev.shutil, "copy2", _no_copy)
    monkeypatch.setattr(dev.subprocess, "run", lambda *a, **k: _FakeResult(2))

    with pytest.raises(SystemExit) as excinfo:
        dev.cmd_test(SimpleNamespace(all=False, ch="21", ref=True))

    assert excinfo.value.code == 2


def test_missing_target_argument_exits_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit) as excinfo:
        dev.cmd_test(SimpleNamespace(all=False, ch=None, ref=False))

    assert excinfo.value.code == 1


def test_run_mode_propagates_the_cli_status(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> _FakeResult:
        seen["command"] = command
        seen["env"] = kwargs.get("env", {})
        return _FakeResult(3)

    monkeypatch.setattr(dev.subprocess, "run", fake_run)

    with pytest.raises(SystemExit) as excinfo:
        dev.cmd_run(SimpleNamespace(ref=True, agent_args=["--help"]))

    assert excinfo.value.code == 3
    assert seen["env"]["PYTHONPATH"] == dev.SRC_DIR


def test_run_mode_strips_the_double_dash_separator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(command: list[str], **kwargs: Any) -> _FakeResult:
        seen["command"] = command
        return _FakeResult(0)

    monkeypatch.setattr(dev.subprocess, "run", fake_run)

    dev.cmd_run(SimpleNamespace(ref=False, agent_args=["--", "--stream", "hi"]))

    assert seen["command"][-2:] == ["--stream", "hi"]
    assert "--" not in seen["command"]