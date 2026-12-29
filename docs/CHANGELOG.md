# Changelog

All notable changes to this project are recorded here. The tutorial ships one
chapter per feature, so the version history follows the chapter order.

## [Unreleased]

### Documentation

- Tutorial refresh: ch23 now describes the hardened `ShellPolicy` (wrapper
  skipping, writer commands, `env -S`, quoted text, secret word boundaries,
  `cd` options and `pushd`) and its 74 tests; ch21's test overview matches the
  current 67 tests across nine files; ch20's HTTP exercise points at the real
  `FakeProvider`; ch17/ch18 use the standard `测试讲解` / `本章小结` headings;
  ch02/ch05/ch07/ch08 point forward to ch23/ch22/ch24.
- ch23 now also covers background commands (`BackgroundManager` bypassed
  `ShellTool` before; the chapter explains its own `validate_command`), ch13
  points there, ch10 notes the dataclass session blocks, and ch20's test
  overview mentions the loopback HTTP tests. A new test checks that every
  chapter keeps the standard teaching sections.

### Added

- `scripts/lint.py` plus `python scripts/dev.py lint`: a standard-library-only
  static check (unused imports, mutable default arguments, syntax errors) so the
  repository has a lint gate without adding a dependency. CI runs it before the
  test suite. The student skeleton is excluded on purpose — its imports exist
  for the TODO implementations.
- `tests/test_dev_lint.py` covers the checker.

### Fixed

- `BackgroundManager` ran its commands with `subprocess.run(..., shell=True)`
  without the ch23 `ShellPolicy`, so `BackgroundSubmit` was a way around the
  policy the `ShellTool` enforces. It now takes a `policy`, validates in
  `submit` (raising before a task exists), and `BackgroundSubmitTool` returns
  the refusal as a normal tool result without scheduling anything.
- `ShellPolicy` closed three more gaps after the previous round:
  - `env -S 'sudo ls'` (and `--split-string` / combined short flags such as
    `-iS`) hands a whole command line to `env`; it is now refused like a nested
    shell;
  - the destructive patterns were plain substring matches, so `echo "rm -rf /"`
    and `grep "rm -rf" README.md` were refused even though the text is data;
    quoted text and comments are now stripped before matching;
  - `cd -P /tmp`, `cd -L /tmp` and `pushd ..` moved out of the workspace without
    being caught: the option before the directory hid it, and `pushd` was not
    recognised at all. `cd_target` now parses every segment's command word and
    skips options.
- `ShellPolicy` could be bypassed three more ways after the previous round:
  - a wrapper option that takes a value (`timeout -s KILL 10 sudo ls`) left the
    value as the "command word", so the scan stopped before `sudo`;
  - `tee` / `cp` / `mv` write to a path *argument*, not a redirect, so writing
    outside the workspace (`echo hi | tee ../outside.txt`, `cp a ../x`) was not
    checked at all;
  - secret patterns were matched as substrings, so `my.env` and
    `my.environment.md` were refused as `.env` while being harmless.
  Wrapper options with values are now skipped, writer destinations are resolved
  against the workspace, and a secret pattern only counts at a word boundary.
- `ShellPolicy` could be bypassed three ways while the safety tests stayed
  green:
  - a redirect written without whitespace (`echo x>../outside.txt`) slipped
    past the regex, which required a leading space;
  - environment assignments and wrappers (`FOO=bar sudo ls`, `env sudo ls`,
    `command sudo ls`, `exec sudo ls`, `nohup …`, `nice -n 10 …`,
    `timeout 10 …`) hid the blocked command from the first-word match;
  - a nested shell (`sh -c "sudo ls"`, `cmd /c …`, `powershell -Command …`)
    hides its real payload in a string the other checks never look at.
  All three are refused now; `sh script.sh` (a file, not `-c`) still runs.
- `--stream`'s help text still said streamed turns are never retried, from
  before ch22 added `--stream-retry`. It now points at the flag. A test reads
  the help output and checks both flags are described.
- `.env.example` was missing `TINY_CLAUDE_CODE_TOKENIZER` (ch24). A test now
  compares the variables the code reads with the ones the example documents,
  in both directions.
- `docs/ROADMAP.md` claimed "427 tests green" (stale) and dated its status
  section 2026-11; both now match reality.
- `tests/test_docs_links.py` now also checks links inside chapter markdown
  (skipping fenced code blocks, where sample output like `./...testing.md` is
  not a link).
- `src/tiny_claude_code_ref/subagent.py` imported `pathlib.Path` without using
  it — the first finding of the new lint gate.
- `scripts/dev.py test` and `scripts/dev.py run` now exit with the child
  process's status. A failing test run used to exit 0, so CI could stay green
  while the tests were red; a direct CLI run also lost the agent's exit code.
- `ShellTool` decodes command output with `errors="replace"`. Output that is
  not valid in the local code page no longer makes the reader thread raise
  `UnicodeDecodeError` and silently drop stdout (which turned into
  "exit_code: 0 / (no output)" for a command that did print something).
- `pyproject.toml` now requires `setuptools>=77.0`; PEP 639 license metadata
  (`license = "MIT"`, `license-files`) is rejected by older setuptools at build
  time.

## [1.0.0] — 2026-12-11

Twenty-four chapters, a reference implementation, a student skeleton, and a
test suite that runs without an API key.

### Chapters

**Part 1 — the loop**

- ch01: agent loop and CLI
- ch02: shell tool
- ch03: file read / write / search tools
- ch04: tool registry
- Checkpoint 1: fix a real bug with the agent

**Part 2 — safety and recovery**

- ch05: permission system
- ch06: hook system
- ch07: LLM error recovery
- ch08: context budget
- ch09: `/compact`
- ch10: session and memory
- Checkpoint 2: long conversations and session resume

**Part 3 — scale**

- ch11: todo and task system
- ch12: subagents
- ch13: background tasks and cron
- ch14: real project challenge
- ch15: skills and plugins
- ch16: multi-agent teams and worktree isolation
- ch17: goal loop
- ch18: MCP client
- ch19: workflow runtime with approval gates

**Extension chapters**

- ch20: OpenAI-compatible provider adapter (`LLM_PROVIDER=openai`)
- ch21: streaming output (`--stream`)
- ch22: stream retries with output rollback (`--stream-retry`)
- ch23: shell command policy for every caller
- ch24: pluggable token counting (optional `tiktoken`)

### Added

- `docs/design/` notes for the extension chapters: `ch20-openai-adapter`,
  `ch21-streaming`, `ch22-stream-retry`, `ch23-shell-sandbox`.
- An offline fake provider (`conftest.FakeProvider`) so the HTTP paths — real
  `urllib` requests, SSE line reading, socket errors — are covered in tests
  without network access.
- CI runs the suite on Python 3.10 and 3.12.

### Fixed

- Session files could not be written when assistant content held dataclass
  blocks from the ch20 adapter or the ch21 accumulator (`TypeError: Object of
  type TextBlock is not JSON serializable`). `SessionManager.save` now converts
  dataclasses to plain dictionaries.
- `StreamAccumulator` merged parallel tool calls that arrived without ids into a
  single block; a start arriving after arguments are already streamed is now
  treated as the next call.
- The SSE reader dropped lines it did not understand (blank separators,
  `event:`/`id:`/`retry:` fields, comments) instead of choking on them.
- Nineteen reference sources carried a UTF-8 byte order mark, which broke
  `ast`-based tooling.

### Testing

- 423 tests, all offline; no API key is needed to run them.
- `python scripts/dev.py test --all --ref` runs everything against the
  reference implementation.

## [0.1.0]

Initial repository scaffold: package layout, `scripts/dev.py`, chapter skeleton.
Superseded by 1.0.0 — the version number was never released.