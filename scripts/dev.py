#!/usr/bin/env python3
"""Development tool for tiny-claude-code.

Usage:
    python scripts/dev.py test --ch 01     Run tests for chapter 01
    python scripts/dev.py test --all       Run all tests
    python scripts/dev.py test --all --ref Run all tests against the reference implementation
    python scripts/dev.py run              Run your agent (real LLM)
    python scripts/dev.py run --ref        Run reference implementation
    python scripts/dev.py check            Check remaining TODOs
"""

import argparse
import glob
import os
import shutil
import subprocess
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS_ALL_DIR = os.path.join(PROJECT_ROOT, "tests_all")
TESTS_DIR = os.path.join(PROJECT_ROOT, "tests")
SRC_DIR = os.path.join(PROJECT_ROOT, "src")


def _run(command, env=None):
    """Run a child process and exit with the same status.

    subprocess.run without checking the return code turns a failing test run
    into a successful command — CI would stay green while tests are red.
    """
    result = subprocess.run(command, cwd=PROJECT_ROOT, env=env)
    if result.returncode != 0:
        sys.exit(result.returncode)
    return result


def cmd_test(args):
    """Run tests for a specific chapter or all chapters."""
    env = os.environ.copy()
    if args.ref:
        env["TINY_CLAUDE_CODE_TEST_TARGET"] = "ref"

    if args.all:
        # Copy all test files
        for f in os.listdir(TESTS_ALL_DIR):
            if f.startswith("test_") and f.endswith(".py"):
                shutil.copy2(os.path.join(TESTS_ALL_DIR, f), os.path.join(TESTS_DIR, f))
        _run(
            [sys.executable, "-m", "pytest", TESTS_DIR, "-v"],
            env=env,
        )
        return

    if not args.ch:
        print("Specify --ch N or --all")
        sys.exit(1)

    ch_num = int(args.ch)
    pattern = f"test_ch{ch_num:02d}*.py"
    src_paths = sorted(glob.glob(os.path.join(TESTS_ALL_DIR, pattern)))

    if not src_paths:
        print(f"No test file found for chapter {ch_num}: test_ch{ch_num:02d}.py")
        sys.exit(1)

    # Copy test files to working tests directory
    dst_paths = []
    for src_path in src_paths:
        dst_path = os.path.join(TESTS_DIR, os.path.basename(src_path))
        shutil.copy2(src_path, dst_path)
        dst_paths.append(dst_path)

    # Run pytest
    _run(
        [sys.executable, "-m", "pytest", *dst_paths, "-v"],
        env=env,
    )


def cmd_run(args):
    """Run the agent with real LLM."""
    if args.ref:
        package = "tiny_claude_code_ref"
    else:
        package = "tiny_claude_code"

    module_path = os.path.join(SRC_DIR, package, "cli.py")
    env = os.environ.copy()
    env["PYTHONPATH"] = SRC_DIR
    agent_args = list(args.agent_args)
    if agent_args and agent_args[0] == "--":
        agent_args = agent_args[1:]

    _run(
        [sys.executable, module_path, *agent_args],
        env=env,
    )


def cmd_check(args):
    """Check remaining TODOs / NotImplementedError in skeleton code."""
    skeleton_dir = os.path.join(SRC_DIR, "tiny_claude_code")
    todos = []
    for root, dirs, files in os.walk(skeleton_dir):
        for fname in files:
            if not fname.endswith(".py"):
                continue
            fpath = os.path.join(root, fname)
            with open(fpath, encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    if "raise NotImplementedError" in line or "TODO" in line:
                        rel = os.path.relpath(fpath, PROJECT_ROOT)
                        todos.append(f"  {rel}:{i}  {line.strip()}")

    if not todos:
        print("All TODOs completed!")
    else:
        print(f"Remaining TODOs ({len(todos)}):")
        for t in todos:
            print(t)


def cmd_lint(args):
    """Run the static checks (stdlib only, see scripts/lint.py)."""
    lint_path = os.path.join(PROJECT_ROOT, "scripts", "lint.py")
    _run([sys.executable, lint_path, *list(args.paths or [])])


def main():
    parser = argparse.ArgumentParser(description="tiny-claude-code dev tool")
    sub = parser.add_subparsers(dest="command")

    # test
    test_parser = sub.add_parser("test", help="Run tests")
    test_parser.add_argument("--ch", type=str, help="Chapter number (e.g. 01)")
    test_parser.add_argument("--all", action="store_true", help="Run all tests")
    test_parser.add_argument(
        "--ref",
        action="store_true",
        help="Run tests against the reference implementation",
    )

    # run
    run_parser = sub.add_parser("run", help="Run the agent")
    run_parser.add_argument("--ref", action="store_true", help="Use reference implementation")
    run_parser.add_argument(
        "agent_args", nargs=argparse.REMAINDER, help="Arguments passed to the CLI"
    )

    # check
    sub.add_parser("check", help="Check remaining TODOs")

    # lint
    lint_parser = sub.add_parser("lint", help="Run static checks")
    lint_parser.add_argument(
        "paths", nargs="*", help="Files or directories to check (default: reference sources)"
    )

    args = parser.parse_args()

    if args.command == "test":
        cmd_test(args)
    elif args.command == "run":
        cmd_run(args)
    elif args.command == "check":
        cmd_check(args)
    elif args.command == "lint":
        cmd_lint(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
