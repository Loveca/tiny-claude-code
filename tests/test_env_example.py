"""Every environment variable the code reads should be documented somewhere."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

VAR = re.compile(r'(?:environ\.get|getenv)\(\s*["\']([A-Z][A-Z0-9_]+)["\']')
CONST_VAR = re.compile(r'^ENV_VAR\s*=\s*["\']([A-Z][A-Z0-9_]+)["\']', re.MULTILINE)


def _code_env_vars() -> set[str]:
    found: set[str] = set()
    for path in (ROOT / "src" / "tiny_claude_code_ref").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        found.update(VAR.findall(text))
        found.update(CONST_VAR.findall(text))
    return found


def _documented_vars() -> set[str]:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", text, re.MULTILINE))


def test_env_example_covers_every_variable_the_code_reads() -> None:
    missing = sorted(_code_env_vars() - _documented_vars())

    assert missing == [], f"missing from .env.example: {missing}"


def test_env_example_has_no_variables_nobody_reads() -> None:
    # A stale key in .env.example is a doc bug too: the user sets it, nothing happens.
    extra = sorted(_documented_vars() - _code_env_vars())

    assert extra == [], f"documented but never read: {extra}"


def test_the_tokenizer_switch_is_mentioned() -> None:
    assert "TINY_CLAUDE_CODE_TOKENIZER" in (ROOT / ".env.example").read_text(encoding="utf-8")


def test_llm_provider_and_openai_vars_are_listed() -> None:
    documented = _documented_vars()

    assert {"LLM_PROVIDER", "OPENAI_API_KEY", "OPENAI_BASE_URL"} <= documented


def test_anthropic_vars_are_listed() -> None:
    documented = _documented_vars()

    assert {"ANTHROPIC_API_KEY", "MODEL_ID"} <= documented