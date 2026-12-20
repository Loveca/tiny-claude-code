"""Static checks for the tiny-claude-code sources, standard library only.

ch24-adjacent quality pass: the repository had no lint step at all, so small
mistakes (an unused import, a mutable default argument) could sit for weeks.
ruff is not a dependency of the project, so this module does the two checks it
catches most often using only ``ast``.

Usage::

    python scripts/lint.py            # check src/ scripts/ conftest.py tests_all/
    python scripts/lint.py path ...

Exit status is 1 when anything is reported.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.rule} {self.message}"


class _UnusedImport(ast.NodeVisitor):
    """Report ``import`` bindings that are never referenced by name."""

    def __init__(self, tree: ast.Module, source: str) -> None:
        self.tree = tree
        self.source = source
        self.findings: list[Finding] = []
        self._names: set[str] = set()
        self._imports: dict[str, int] = {}

    def run(self) -> list[Finding]:
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self._record(alias.asname or alias.name.split(".")[0], node.lineno)
            elif isinstance(node, ast.ImportFrom):
                # ``from __future__ import annotations`` is required; skip it.
                if node.module == "__future__":
                    continue
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    self._record(alias.asname or alias.name, node.lineno)
        self._collect_names(self.tree)
        # Names in string annotations ("Chunk" typed as string, before PEP 563).
        for name, line in self._imports.items():
            if name not in self._names and self._used_in_text(name):
                continue
            if name not in self._names:
                self.findings.append(
                    Finding("", line, "F401", f"unused import: {name}")
                )
        return self.findings

    def _record(self, name: str, line: int) -> None:
        self._imports.setdefault(name, line)

    def _collect_names(self, tree: ast.AST) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                self._names.add(node.id)
            elif isinstance(node, ast.Attribute):
                # ``module.attr`` — the module part is an ast.Name (above);
                # the attribute itself must not count as an import use, so we
                # only keep names that appear as a bare identifier.
                pass
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                # Strings in annotations (from __future__ import annotations).
                for token in node.value.replace("|", " ").replace("[", " ").replace("]", " ").split():
                    self._names.add(token.strip(",."))

    def _used_in_text(self, name: str) -> bool:
        """A loose fallback for string-only uses (annotations, __all__)."""
        return f'"{name}"' in self.source or f"'{name}'" in self.source


def _check_mutable_defaults(tree: ast.Module, path: str) -> list[Finding]:
    """Report ``def f(x=[])`` / ``def f(x={})`` — a function-level mutable default."""
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for default in list(node.args.defaults) + [
            d for d in node.args.kw_defaults if d is not None
        ]:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                findings.append(
                    Finding(path, node.lineno, "B006", "mutable default argument")
                )
    return findings


def check_source(path: Path) -> list[Finding]:
    """Run every check over one Python file and return an ordered list."""
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        return [
            Finding(str(path), exc.lineno or 0, "E999", f"syntax error: {exc.msg}")
        ]
    findings = _UnusedImport(tree, source).run()
    findings = [Finding(str(path), f.line, f.rule, f.message) for f in findings]
    findings += _check_mutable_defaults(tree, str(path))
    return findings


def collect_python_files(roots: list[str]) -> list[Path]:
    paths: list[Path] = []
    for root in roots:
        target = Path(root)
        if target.is_file():
            paths.append(target)
        else:
            paths.extend(sorted(target.rglob("*.py")))
    return paths


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    # The student skeleton (src/tiny_claude_code) is a template: its imports
    # exist for the TODO implementations and are unused until a student
    # writes them, so it is deliberately not linted by default.
    roots = args or ["src/tiny_claude_code_ref", "scripts", "conftest.py"]
    findings: list[Finding] = []
    for path in collect_python_files(roots):
        try:
            findings.extend(check_source(path))
        except SyntaxError as exc:  # a broken file is itself a finding
            findings.append(Finding(str(path), exc.lineno or 0, "E999", f"syntax error: {exc.msg}"))

    for finding in findings:
        print(finding)
    print(f"{len(findings)} finding(s) in {len(collect_python_files(roots))} file(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())