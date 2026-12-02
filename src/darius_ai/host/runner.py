"""Run external commands without a shell and report uniform results."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

NOT_FOUND = 127
TIMED_OUT = 124
CANNOT_EXECUTE = 126


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class CommandRunner(Protocol):
    """Callable used by backends to run commands; tests inject a fake."""

    def __call__(self, args: Sequence[str], *, timeout: float = 8.0, detach: bool = False) -> CommandResult: ...


def run_command(args: Sequence[str], *, timeout: float = 8.0, detach: bool = False) -> CommandResult:
    """Run ``args`` directly (never through a shell).

    A missing binary, a timeout or an OS error is returned as a result with a
    conventional exit code instead of raising, so callers can try the next
    tool in a fallback chain. With ``detach`` the process is started in its own
    session and not waited for, which is what launching an application needs.
    """
    argv = [str(a) for a in args]
    try:
        if detach:
            subprocess.Popen(  # noqa: S603
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return CommandResult(0)
        proc = subprocess.run(  # noqa: S603
            argv,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return CommandResult(NOT_FOUND, stderr=f"command not found: {argv[0]}")
    except subprocess.TimeoutExpired:
        return CommandResult(TIMED_OUT, stderr=f"timed out after {timeout}s: {argv[0]}")
    except OSError as exc:
        return CommandResult(CANNOT_EXECUTE, stderr=str(exc))
    return CommandResult(proc.returncode, proc.stdout or "", proc.stderr or "")
