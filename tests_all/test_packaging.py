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


def test_the_license_file_exists() -> None:
    license_file = Path(__file__).resolve().parent.parent / "LICENSE"

    assert license_file.exists()
    assert "MIT License" in license_file.read_text(encoding="utf-8")


def test_pyproject_points_at_the_license_file() -> None:
    text = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(
        encoding="utf-8"
    )

    assert re.search(r'^license\s*=\s*"MIT"', text, re.MULTILINE)
    assert "license-files" in text


def test_no_license_classifier_disagrees_with_the_expression() -> None:
    # PEP 639: a license expression supersedes the old classifiers; having both
    # makes setuptools refuse to build.
    text = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(
        encoding="utf-8"
    )

    assert "License ::" not in text


def test_build_requires_setuptools_with_pep639_support() -> None:
    # PEP 639 license metadata is rejected by older setuptools at build time.
    text = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(
        encoding="utf-8"
    )

    match = re.search(r'setuptools>=([0-9.]+)', text)

    assert match, "pyproject.toml should pin a minimum setuptools version"
    assert int(match.group(1).split(".")[0]) >= 77