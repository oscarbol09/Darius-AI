"""Behaviour shared by the macOS and Linux backends."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import IO

from src.darius_ai.host.base import ActionResult, HostBackend
from src.darius_ai.host.paths import user_data_dir
from src.darius_ai.host.runner import CommandResult, CommandRunner, run_command


class PosixBackend(HostBackend):
    def __init__(
        self,
        *,
        runner: CommandRunner = run_command,
        which: Callable[[str], str | None] = shutil.which,
        lock_dir: Path | None = None,
    ) -> None:
        self._run = runner
        self._which = which
        self._lock_dir = lock_dir
        self._lock_handle: IO[str] | None = None

    # -- helpers -------------------------------------------------------------
    def _have(self, binary: str) -> bool:
        return self._which(binary) is not None

    def _outcome(self, argv: Sequence[str], result: CommandResult) -> ActionResult:
        if result.ok:
            return ActionResult(True, result.stdout.strip())
        detail = result.stderr.strip() or f"{argv[0]} exited with code {result.returncode}"
        return ActionResult(False, detail)

    def _exec(self, argv: Sequence[str], *, timeout: float = 8.0, detach: bool = False) -> ActionResult:
        return self._outcome(argv, self._run(argv, timeout=timeout, detach=detach))

    # -- single instance -----------------------------------------------------
    def acquire_single_instance(self, name: str) -> bool:
        """Hold an exclusive advisory lock; the OS drops it if the process dies."""
        if sys.platform == "win32":  # the Windows backend uses a named mutex instead
            return True
        import fcntl

        directory = self._lock_dir or user_data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        handle = (directory / f"{name}.lock").open("a+")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._lock_handle = handle
        return True

    def release_single_instance(self) -> None:
        handle, self._lock_handle = self._lock_handle, None
        if handle is not None:
            handle.close()  # closing the descriptor releases the flock
