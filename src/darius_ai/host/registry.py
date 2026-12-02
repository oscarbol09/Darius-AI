"""Pick the backend for the running operating system."""

from __future__ import annotations

import sys

from src.darius_ai.host.base import HostBackend, UnsupportedBackend

_current: HostBackend | None = None


def create_backend(platform_name: str) -> HostBackend:
    """Build the backend for a ``sys.platform`` value (imports stay lazy)."""
    if platform_name == "win32":
        from src.darius_ai.host.windows import WindowsBackend

        return WindowsBackend()
    if platform_name == "darwin":
        from src.darius_ai.host.macos import MacBackend

        return MacBackend()
    if platform_name.startswith("linux"):
        from src.darius_ai.host.linux import LinuxBackend

        return LinuxBackend()
    return UnsupportedBackend(platform_name)


def get_host() -> HostBackend:
    global _current
    if _current is None:
        _current = create_backend(sys.platform)
    return _current


def set_host(backend: HostBackend) -> None:
    """Override the detected backend (tests, embedding)."""
    global _current
    _current = backend


def reset_host() -> None:
    global _current
    _current = None
