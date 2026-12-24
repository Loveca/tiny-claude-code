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

#: Writes/redirects and their target, so we can check where they land.
#: No leading-space anchor: ``echo x>../outside.txt`` is as much a write as
#: ``echo x > ../outside.txt``. ``>&2``/``2>&1`` are skipped because a target
#: starting with ``&`` is not a path.
_REDIRECT = re.compile(r">>?\s*([^\s;&|]+)")
#: Command substitution, which hides whatever runs inside it.
_SUBSTITUTION = re.compile(r"\$\(|`")
#: ``cd`` away from the workspace, which changes where later commands write.
_CD = re.compile(r"(?:^|[;&|]\s*)cd\s+([^\s;&|]+)")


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
        )

    def _blocked_command(self, command: str) -> str | None:
        for segment in _SEGMENT_SPLIT.split(command):
            words = segment.strip().split()
            if not words:
                continue
            # ``/sbin/mkfs.ext4`` -> ``mkfs``: a path prefix and a version
            # suffix are both noise when matching the command name.
            first = words[0].rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
            base = first.split(".", 1)[0]
            if first in self.blocked_commands or base in self.blocked_commands:
                return f"'{base}' is not allowed"
        return None

    def _destructive(self, command: str) -> str | None:
        for pattern in self.destructive_patterns:
            if pattern in command:
                return f"'{pattern.strip()}' can destroy data"
        return None

    def _secret_path(self, command: str, workspace: str | Path) -> str | None:
        lowered = command.replace("\\", "/")
        for pattern in self.secret_patterns:
            if pattern in lowered:
                return f"'{pattern}' looks like a secret"
        return None

    def _escape_write(self, command: str, workspace: str | Path) -> str | None:
        root = Path(workspace).resolve()
        for match in _REDIRECT.finditer(command):
            target = match.group(1).strip("\"'")
            if target in {"/dev/null", "&1", "&2"}:
                continue
            resolved = (root / target).resolve()
            if resolved != root and root not in resolved.parents:
                return f"redirects outside the workspace: {target}"
        return None

    def _substitution(self, command: str) -> str | None:
        if _SUBSTITUTION.search(command):
            return "command substitution hides what will run"
        return None

    def cd_target(self, command: str, workspace: str | Path) -> str | None:
        """Return the directory a leading ``cd`` moves into, when it escapes."""
        root = Path(workspace).resolve()
        for match in _CD.finditer(command):
            target = match.group(1).strip("\"'")
            if target.startswith("-"):
                continue
            resolved = (root / target).resolve()
            if resolved != root and root not in resolved.parents:
                return target
        return None

    def describe(self) -> dict[str, Any]:
        """Small summary for logs and docs."""
        return {
            "blocked_commands": len(self.blocked_commands),
            "destructive_patterns": len(self.destructive_patterns),
            "secret_patterns": len(self.secret_patterns),
        }
