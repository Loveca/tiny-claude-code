"""Command policy for the shell tool.

ch23: decide whether a command may run *before* it is handed to a shell. This
is a defence-in-depth layer, not a sandbox: it catches the common ways a model
gets talked into something destructive (chained commands, ``$()`` substitution,
reading secrets, writing outside the workspace) without trying to interpret
shell semantics in full.

The existing permission hook in ch05 stays: that one asks a human, this one
never does and works for every caller (subagents, teams, background jobs).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: Commands that are refused outright, matched against the *first word* of each
#: pipeline segment. Keep this list short and obvious; anything debatable
#: belongs in ``DESTRUCTIVE_PATTERNS`` where the user can still be prompted.
BLOCKED_COMMANDS = frozenset(
    {
        "sudo",
        "su",
        "shutdown",
        "reboot",
        "halt",
        "poweroff",
        "mkfs",
        "fdisk",
        "parted",
        "chroot",
        "mount",
        "umount",
        "iptables",
        "nft",
        "systemctl",
        "service",
        "useradd",
        "userdel",
        "passwd",
        "crontab",
        "at",
    }
)

#: Substrings that mark a command as destructive-but-sometimes-intended. These
#: are denied by default and can be allowed by a human through ch05's hook.
DESTRUCTIVE_PATTERNS = (
    "rm -rf",
    "rm -fr",
    "rm -r /",
    "git clean -fd",
    "git reset --hard",
    "git push --force",
    "git push -f",
    "chmod 777",
    "chown ",
    "truncate ",
    "> /dev/sd",
    "dd if=",
    ":(){",
)

#: Paths whose contents are secrets. Reading or writing them is refused even
#: inside the workspace.
SECRET_PATH_PATTERNS = (
    ".env",
    ".ssh/",
    "id_rsa",
    "id_ed25519",
    ".aws/credentials",
    ".git-credentials",
    "credentials.json",
    ".netrc",
)

#: Separators that split a command line into independently executed parts.
_SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|&\n]")

#: ``FOO=bar cmd`` and wrappers like ``env``/``exec``/``nohup`` that put the real
#: command one or more words later. Without skipping them the first-word match
#: sees the wrapper and the blocked command slips past.
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = frozenset(
    {"env", "command", "exec", "nohup", "time", "nice", "timeout", "stdbuf"}
)

#: Options of the wrappers that consume the *next* word as their value. Skipping
#: only words that start with ``-`` is not enough: in ``timeout -s KILL 10 sudo ls``
#: the value ``KILL`` is the next word, and without skipping it the scan stops
#: at ``KILL`` and never reaches ``sudo``.
_WRAPPER_OPTIONS_WITH_VALUE: dict[str, frozenset[str]] = {
    "timeout": frozenset({"-s", "--signal", "-k", "--kill-after"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "env": frozenset({"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}),
    "stdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
}

#: Commands that write to a path given as an argument rather than as a
#: redirect. ``tee`` writes every positional argument; ``cp`` and ``mv`` write
#: their destination (the last one, or the ``-t`` target).
_WRITER_COMMANDS = frozenset({"tee", "cp", "mv"})

#: Writes/redirects and their target, so we can check where they land.
#: No leading-space anchor: ``echo x>../outside.txt`` is as much a write as
#: ``echo x > ../outside.txt``. ``>&2``/``2>&1`` are skipped because a target
#: starting with ``&`` is not a path.
_REDIRECT = re.compile(r">>?\s*([^\s;&|]+)")
#: Command substitution, which hides whatever runs inside it.
_SUBSTITUTION = re.compile(r"\$\(|`")
#: A nested shell runs a whole command line inside a string the other checks
#: never see: ``sh -c "sudo ls"`` looks like the command ``sh``.
_SHELL_EXEC = re.compile(
    r"(?:^|[\s;&|(])(?:sh|bash|zsh|dash|ksh|cmd|powershell|pwsh)(?:\.exe)?\s+"
    r"(?:-[cC]\b|/c\b|-Command\b)",
    re.IGNORECASE,
)
def _strip_quoted(command: str) -> str:
    """Remove quoted text and shell comments before matching destructive patterns.

    ``echo "rm -rf /"`` and ``grep "rm -rf" README.md`` are data, not a command;
    a comment never runs. The rest of the line keeps its shape so ``rm -rf``
    outside quotes is still matched.
    """
    out: list[str] = []
    quote: str | None = None
    index = 0
    length = len(command)
    while index < length:
        char = command[index]
        if quote is not None:
            if char == "\\" and quote == '"' and index + 1 < length:
                index += 2
                continue
            if char == quote:
                quote = None
                out.append(" ")
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            out.append(" ")
            index += 1
            continue
        if char == "#" and (index == 0 or command[index - 1] in " \t;&|(\n"):
            while index < length and command[index] != "\n":
                index += 1
            out.append("\n")
            continue
        out.append(char)
        index += 1
    return "".join(out)


@dataclass(frozen=True)
class ShellPolicy:
    """Decide whether a command may run.

    ``denied`` means "refuse, no questions"; ``needs_review`` means "refuse by
    default, but a human may allow it" — the caller decides what to do with the
    second kind.
    """

    blocked_commands: frozenset[str] = BLOCKED_COMMANDS
    destructive_patterns: tuple[str, ...] = DESTRUCTIVE_PATTERNS
    secret_patterns: tuple[str, ...] = SECRET_PATH_PATTERNS

    def review(self, command: str, workspace: str | Path) -> str | None:
        """Return a human-readable reason the command must be reviewed, or None.

        ch23: chain every check so the returned message says *why*; the first
        reason wins so the output stays one line.
        """
        if not command or not command.strip():
            return "command is empty"
        return (
            self._blocked_command(command)
            or self._destructive(command)
            or self._secret_path(command, workspace)
            or self._escape_write(command, workspace)
            or self._substitution(command)
            or self._nested_shell(command)
        )

    def _blocked_command(self, command: str) -> str | None:
        for segment in _SEGMENT_SPLIT.split(command):
            base = self._command_name_of(segment)
            if base and base in self.blocked_commands:
                return f"'{base}' is not allowed"
        return None

    def _command_name_of(self, segment: str) -> str:
        """The real command word of a segment, past assignments and wrappers."""
        words = segment.strip().split()
        while words:
            head = words[0]
            if _ASSIGNMENT.match(head):
                words = words[1:]
                continue
            base = self._command_name(head)
            if base in _WRAPPERS:
                words = words[1:]
                takes_value = _WRAPPER_OPTIONS_WITH_VALUE.get(base, frozenset())
                while words:
                    arg = words[0]
                    if arg in takes_value:
                        # The option's value is the following word.
                        words = words[2:]
                        continue
                    if (
                        arg.startswith("-")
                        or _ASSIGNMENT.match(arg)
                        or arg.isdigit()
                    ):
                        words = words[1:]
                        continue
                    break
                continue
            return base
        return ""

    @staticmethod
    def _command_name(word: str) -> str:
        # ``/sbin/mkfs.ext4`` -> ``mkfs``: a path prefix and a version suffix
        # are both noise when matching the command name.
        first = word.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        return first.split(".", 1)[0]

    def _destructive(self, command: str) -> str | None:
        # Quoted text is data, not a command: ``grep "rm -rf" README.md`` and
        # ``echo "rm -rf /"`` do not run rm. Comments never run either.
        scannable = _strip_quoted(command)
        for pattern in self.destructive_patterns:
            if pattern in scannable:
                return f"'{pattern.strip()}' can destroy data"
        return None

    def _secret_path(self, command: str, workspace: str | Path) -> str | None:
        lowered = command.replace("\\", "/")
        for pattern in self.secret_patterns:
            if self._contains_at_boundary(lowered, pattern):
                return f"'{pattern}' looks like a secret"
        return None

    @staticmethod
    def _contains_at_boundary(text: str, pattern: str) -> bool:
        """True when ``pattern`` occurs without being part of a longer word.

        A plain substring test flags ``my.env`` and ``environment.md`` because
        they contain ``.env``. A secret is a path segment of its own, so the
        character before it must not be a word character.
        """
        start = 0
        while True:
            index = text.find(pattern, start)
            if index < 0:
                return False
            if index == 0 or not (
                text[index - 1].isalnum() or text[index - 1] == "_"
            ):
                return True
            start = index + 1

    def _escape_write(self, command: str, workspace: str | Path) -> str | None:
        root = Path(workspace).resolve()
        for match in _REDIRECT.finditer(command):
            target = match.group(1).strip("\"'")
            if target in {"/dev/null", "&1", "&2"}:
                continue
            if self._escapes(root, target):
                return f"redirects outside the workspace: {target}"
        # Commands that write to a path argument are not redirects, so the loop
        # above never sees them: ``echo hi | tee ../outside.txt``.
        for segment in _SEGMENT_SPLIT.split(command):
            for target in self._writer_targets(segment):
                if self._escapes(root, target):
                    return f"writes outside the workspace: {target}"
        return None

    @staticmethod
    def _escapes(root: Path, target: str) -> bool:
        resolved = (root / target).resolve()
        return resolved != root and root not in resolved.parents

    def _writer_targets(self, segment: str) -> list[str]:
        """Paths a ``tee``/``cp``/``mv`` segment writes to."""
        words = segment.strip().split()
        while words and _ASSIGNMENT.match(words[0]):
            words = words[1:]
        if not words:
            return []
        name = self._command_name(words[0])
        if name not in _WRITER_COMMANDS:
            return []
        args = words[1:]
        if name == "tee":
            return [arg for arg in args if not arg.startswith("-")]
        for index, arg in enumerate(args):
            if arg in {"-t", "--target-directory"} and index + 1 < len(args):
                return [args[index + 1]]
            if arg.startswith("--target-directory="):
                return [arg.split("=", 1)[1]]
        positional = [arg for arg in args if not arg.startswith("-")]
        return positional[-1:] if positional else []

    def _substitution(self, command: str) -> str | None:
        if _SUBSTITUTION.search(command):
            return "command substitution hides what will run"
        return None

    def _nested_shell(self, command: str) -> str | None:
        if _SHELL_EXEC.search(command):
            return "'shell -c' hides what will run"
        if self._env_split_string(command):
            return "'env -S' hides what will run"
        return None

    def _env_split_string(self, command: str) -> bool:
        """``env -S 'sudo ls'`` takes a whole command line as one argument."""
        for segment in _SEGMENT_SPLIT.split(command):
            words = segment.strip().split()
            while words and _ASSIGNMENT.match(words[0]):
                words = words[1:]
            if not words or self._command_name(words[0]) != "env":
                continue
            for arg in words[1:]:
                if arg == "-S" or arg.startswith("--split-string"):
                    return True
                # Combined short flags such as ``-iS`` also enable it.
                if arg.startswith("-") and not arg.startswith("--") and "S" in arg:
                    return True
        return False

    def cd_target(self, command: str, workspace: str | Path) -> str | None:
        """Return the directory a ``cd`` or ``pushd`` moves into, when it escapes."""
        root = Path(workspace).resolve()
        for segment in _SEGMENT_SPLIT.split(command):
            words = segment.strip().split()
            while words and _ASSIGNMENT.match(words[0]):
                words = words[1:]
            if not words or self._command_name(words[0]) not in {"cd", "pushd"}:
                continue
            for arg in words[1:]:
                if arg.startswith("-"):
                    # Options such as -P/-L and ``cd -`` (previous dir).
                    continue
                target = arg.strip("\"'")
                resolved = (root / target).resolve()
                if resolved != root and root not in resolved.parents:
                    return target
                break
        return None

    def describe(self) -> dict[str, Any]:
        """Small summary for logs and docs."""
        return {
            "blocked_commands": len(self.blocked_commands),
            "destructive_patterns": len(self.destructive_patterns),
            "secret_patterns": len(self.secret_patterns),
        }
