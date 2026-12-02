"""Test doubles shared by the host backend tests."""

from collections.abc import Callable, Iterable

from src.darius_ai.host.runner import CommandResult


class FakeRunner:
    """Records every command and answers from a per-binary table."""

    def __init__(self, results: dict[str, CommandResult] | None = None):
        self.calls: list[list[str]] = []
        self.detached: list[list[str]] = []
        self._results = results or {}

    def __call__(self, args, *, timeout: float = 8.0, detach: bool = False) -> CommandResult:
        argv = [str(a) for a in args]
        (self.detached if detach else self.calls).append(argv)
        return self._results.get(argv[0], CommandResult(0))


def which_with(*available: str) -> Callable[[str], str | None]:
    present: Iterable[str] = set(available)
    return lambda name: f"/usr/bin/{name}" if name in present else None
