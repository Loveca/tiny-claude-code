"""Documentation links must point at files that exist."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_LINK = re.compile(r"\]\(\.{1,2}/([^)#\s]+)\)")


def _local_links(path: Path) -> list[str]:
    return _LINK.findall(path.read_text(encoding="utf-8"))


def test_readme_local_links_resolve() -> None:
    readme = ROOT / "README.md"
    links = _local_links(readme)

    assert links, "README.md should link to local files"
    missing = sorted(link for link in links if not (ROOT / link).exists())
    assert missing == []


def test_chinese_readme_local_links_resolve() -> None:
    readme = ROOT / "README.zh-CN.md"
    links = _local_links(readme)

    missing = sorted(link for link in links if not (ROOT / link).exists())
    assert missing == []


def _chapter_links() -> list[tuple[str, str]]:
    """Local links in chapter markdown, skipping fenced code blocks.

    A chapter's sample output contains things like ``./...testing.md`` inside
    a ```text block; those are not links and must not be checked.
    """
    import re as _re

    links: list[tuple[str, str]] = []
    for path in sorted((ROOT / "chapters" / "src").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        text = _re.sub(r"```.*?```", "", text, flags=_re.S)
        for match in _re.finditer(r"\]\((\.{1,2}/[^)\s]+)\)", text):
            links.append((path.name, match.group(1)))
    return links


def test_chapter_links_resolve_relatively_to_the_chapter() -> None:
    missing = []
    for name, target in _chapter_links():
        if not (ROOT / "chapters" / "src" / target).resolve().exists():
            missing.append(f"{name}: {target}")

    assert missing == []


def test_the_changelog_and_roadmap_are_linked() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "./docs/CHANGELOG.md" in text
    assert "./docs/ROADMAP.md" in text
    assert "./LICENSE" in text


def test_the_license_file_is_linked_from_the_readme_title() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "[MIT](./LICENSE)" in text


def test_chapter_summary_links_resolve() -> None:
    summary = ROOT / "chapters" / "src" / "SUMMARY.md"
    links = _LINK.findall(summary.read_text(encoding="utf-8"))
    chapter_dir = summary.parent

    missing = sorted(link for link in links if not (chapter_dir / link).exists())
    assert missing == []


def test_every_released_chapter_is_in_the_summary() -> None:
    summary_text = (ROOT / "chapters" / "src" / "SUMMARY.md").read_text(encoding="utf-8")
    chapter_files = sorted(p.name for p in (ROOT / "chapters" / "src").glob("ch[0-9][0-9]-*.md"))

    referenced = [f for f in chapter_files if f in summary_text]
    assert len(referenced) == len(chapter_files), (
        f"chapters missing from SUMMARY.md: {sorted(set(chapter_files) - set(referenced))}"
    )


@pytest.mark.parametrize("chapter_file", sorted((ROOT / "chapters" / "src").glob("ch2[0-4]-*.md")))
def test_extension_chapters_have_the_standard_sections(chapter_file: Path) -> None:
    text = chapter_file.read_text(encoding="utf-8")

    for heading in ("本章目标", "本章小结"):
        assert heading in text, f"{chapter_file.name} is missing {heading!r}"
    assert "## 常见错误" in text
    assert "## 思考题" in text
    assert "## Bonus Tasks" in text


STANDARD_SECTIONS = (
    "本章目标",
    "测试讲解",
    "验收任务",
    "常见错误",
    "思考题",
    "Bonus Tasks",
    "本章小结",
)


def test_every_chapter_uses_the_standard_sections() -> None:
    """ch01-ch24 should all carry the same teaching skeleton."""
    chapters = sorted((ROOT / "chapters" / "src").glob("ch[0-9][0-9]-*.md"))
    assert chapters, "no chapter files found"

    missing = []
    for chapter in chapters:
        text = chapter.read_text(encoding="utf-8")
        absent = [name for name in STANDARD_SECTIONS if name not in text]
        if absent:
            missing.append(f"{chapter.name}: {absent}")

    assert missing == []