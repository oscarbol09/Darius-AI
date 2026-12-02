"""Interface every operating-system backend implements.

One class per OS (see windows.py, macos.py, linux.py). Every action has a
default that reports "unsupported", so a backend only overrides what the OS can
really do and declares it in ``capabilities``. Callers check ``supports`` or
read the returned ``ActionResult``; they never branch on ``sys.platform``.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass

# Called while scanning for applications as (items_seen, folder_name).
ScanProgress = Callable[[int, str], None]


class Capability(enum.Enum):
    VOLUME = "volume"
    MEDIA_KEYS = "media_keys"
    LOCK_SCREEN = "lock_screen"
    POWER = "power"
    OPEN_TARGET = "open_target"
    LAUNCH_APP = "launch_app"
    INSTALLED_APPS = "installed_apps"
    LOCAL_SPEECH = "local_speech"
    SINGLE_INSTANCE = "single_instance"


class MediaKey(enum.Enum):
    PLAY_PAUSE = "play_pause"
    NEXT = "next"
    PREVIOUS = "previous"
    STOP = "stop"


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    message: str = ""


class HostBackend:
    """Default behaviour: nothing is supported."""

    name: str = "unknown"
    capabilities: frozenset[Capability] = frozenset()

    def supports(self, capability: Capability) -> bool:
        return capability in self.capabilities

    def _unsupported(self, action: str) -> ActionResult:
        return ActionResult(False, f"{action} is not supported on {self.name}")

    # -- audio ---------------------------------------------------------------
    def set_volume(self, percent: int) -> ActionResult:
        return self._unsupported("set_volume")

    def change_volume(self, delta: int) -> ActionResult:
        return self._unsupported("change_volume")

    def toggle_mute(self) -> ActionResult:
        return self._unsupported("toggle_mute")

    def media_key(self, key: MediaKey) -> ActionResult:
        return self._unsupported("media_key")

    def speak(self, text: str, *, rate_wpm: int | None = None) -> ActionResult:
        return self._unsupported("speak")

    # -- session and power ---------------------------------------------------
    def lock_screen(self) -> ActionResult:
        return self._unsupported("lock_screen")

    def sleep(self) -> ActionResult:
        return self._unsupported("sleep")

    def shutdown(self) -> ActionResult:
        return self._unsupported("shutdown")

    def restart(self) -> ActionResult:
        return self._unsupported("restart")

    def log_out(self) -> ActionResult:
        return self._unsupported("log_out")

    # -- applications --------------------------------------------------------
    def open_target(self, target: str) -> ActionResult:
        """Open a URL or file with the default application."""
        return self._unsupported("open_target")

    def launch_app(self, target: str) -> ActionResult:
        """Launch a value previously returned by ``installed_apps``."""
        return self._unsupported("launch_app")

    def installed_apps(self, progress: ScanProgress | None = None) -> dict[str, str]:
        """Map a lowercase application name to something ``launch_app`` accepts."""
        return {}

    # -- process -------------------------------------------------------------
    def acquire_single_instance(self, name: str) -> bool:
        """Return False when another copy of the app already holds ``name``."""
        return True

    def release_single_instance(self) -> None:
        return None


class UnsupportedBackend(HostBackend):
    """Used for operating systems without a dedicated backend."""

    def __init__(self, platform_name: str) -> None:
        self.name = platform_name
