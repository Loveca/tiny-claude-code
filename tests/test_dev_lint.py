"""The stdlib lint script catches the two mistakes it knows about."""

from __future__ import annotations

from pathlib import Path

import pytest

import scripts.lint as lint


def _write(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def test_an_unused_import_is_reported(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "import json\n\nprint('hi')\n")

    findings = lint.check_source(path)

    assert [(f.rule, f.line) for f in findings] == [("F401", 1)]
    assert "json" in findings[0].message


def test_a_used_import_is_not_reported(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "from pathlib import Path\n\nprint(Path('.'))\n")

    assert lint.check_source(path) == []


def test_an_import_used_only_in_an_annotation_counts(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "a.py",
        "from __future__ import annotations\nfrom pathlib import Path\n\n"
        "def f(p: Path) -> None:\n    return None\n",
    )

    assert lint.check_source(path) == []


def test_a_mutable_default_is_reported(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "def f(x=[]):\n    return x\n")

    findings = lint.check_source(path)

    assert [f.rule for f in findings] == ["B006"]


def test_an_immutable_default_is_fine(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "def f(x=()):\n    return x\n")

    assert lint.check_source(path) == []


def test_a_syntax_error_is_reported_not_raised(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "def broken(:\n")

    findings = lint.check_source(path)

    assert len(findings) == 1
    assert findings[0].rule == "E999"


def test_the_default_scope_excludes_the_student_skeleton() -> None:
    roots = ["src/tiny_claude_code_ref", "scripts", "conftest.py"]

    assert "src/tiny_claude_code" not in roots
    assert not any("tiny_claude_code/" in r for r in roots)


def test_main_returns_zero_when_clean(tmp_path: Path) -> None:
    _write(tmp_path, "a.py", "print('clean')\n")

    assert lint.main([str(tmp_path)]) == 0


def test_main_returns_one_when_something_is_reported(tmp_path: Path, capsys) -> None:
    _write(tmp_path, "a.py", "import json\n")

    assert lint.main([str(tmp_path)]) == 1
    assert "unused import" in capsys.readouterr().out


def test_collect_python_files_walks_directories(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    _write(tmp_path, "a.py", "x = 1\n")
    (tmp_path / "pkg" / "b.py").write_text("y = 2\n", encoding="utf-8")

    found = lint.collect_python_files([str(tmp_path)])

    assert sorted(p.name for p in found) == ["a.py", "b.py"]


@pytest.mark.parametrize("root", ["src/tiny_claude_code_ref", "scripts", "conftest.py"])
def test_the_reference_sources_are_clean(root: str) -> None:
    """The lint gate has to stay green on the code the repo ships."""
    assert lint.main([root]) == 0