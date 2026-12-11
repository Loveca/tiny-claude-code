"""The version identifier has to agree with the package metadata."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import tiny_claude_code


def test_version_is_exposed() -> None:
    assert tiny_claude_code.__version__ == "1.0.0"


def test_version_matches_pyproject() -> None:
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")

    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)

    assert match, "pyproject.toml has no version line"
    assert match.group(1) == tiny_claude_code.__version__


def test_the_changelog_documents_the_current_version() -> None:
    changelog = Path(__file__).resolve().parent.parent / "docs" / "CHANGELOG.md"

    assert f"## [{tiny_claude_code.__version__}]" in changelog.read_text(encoding="utf-8")


@pytest.mark.parametrize("attribute", ["__version__"])
def test_version_looks_like_semver(attribute: str) -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", getattr(tiny_claude_code, attribute))