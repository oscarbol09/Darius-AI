"""macOS backend: AppleScript, pmset, open and say.

Everything here uses tools that ship with macOS, so no extra packages are
needed. Controlling other applications through System Events may trigger the
system's Automation permission prompt the first time.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Sequence
from pathlib import Path

from src.darius_ai.host._posix import PosixBackend
from src.darius_ai.host.base import ActionResult, Capability, MediaKey, ScanProgress
from src.darius_ai.host.runner import CommandRunner, run_command

_SPEECH_TIMEOUT = 120.0
# (Spotify verb, Music verb): Spotify has no "stop", so it pauses instead.
_PLAYER_VERBS = {
    MediaKey.PLAY_PAUSE: ("playpause", "playpause"),
    MediaKey.NEXT: ("next track", "next track"),
    MediaKey.PREVIOUS: ("previous track", "previous track"),
    MediaKey.STOP: ("pause", "stop"),
}
_DEFAULT_APP_DIRS = (
    Path("/Applications"),
    Path("/Applications/Utilities"),
    Path("/System/Applications"),
    Path("/System/Applications/Utilities"),
    Path("/System/Cryptexes/App/System/Applications"),
)


class MacBackend(PosixBackend):
    name = "macos"

    def __init__(
        self,
        *,
        runner: CommandRunner = run_command,
        which: Callable[[str], str | None] = shutil.which,
        lock_dir: Path | None = None,
        apps_dirs: Sequence[Path] | None = None,
    ) -> None:
        super().__init__(runner=runner, which=which, lock_dir=lock_dir)
        self._apps_dirs = apps_dirs
        self.capabilities = self._detect_capabilities()

    def _detect_capabilities(self) -> frozenset[Capability]:
        found = {Capability.INSTALLED_APPS, Capability.SINGLE_INSTANCE}
        checks = {
            Capability.VOLUME: "osascript",
            Capability.MEDIA_KEYS: "osascript",
            Capability.LOCK_SCREEN: "pmset",
            Capability.POWER: "osascript",
            Capability.OPEN_TARGET: "open",
            Capability.LAUNCH_APP: "open",
            Capability.LOCAL_SPEECH: "say",
        }
        found.update(cap for cap, binary in checks.items() if self._have(binary))
        return frozenset(found)

    def _require(self, binary: str, purpose: str) -> ActionResult | None:
        if self._have(binary):
            return None
        return ActionResult(False, f"{binary} is required for {purpose} but was not found")

    def _osascript(self, *lines: str, purpose: str) -> ActionResult:
        missing = self._require("osascript", purpose)
        if missing:
            return missing
        argv = ["osascript"]
        for line in lines:
            argv += ["-e", line]
        return self._exec(argv)

    # -- audio ---------------------------------------------------------------
    def set_volume(self, percent: int) -> ActionResult:
        level = max(0, min(100, int(percent)))
        return self._osascript(f"set volume output volume {level}", purpose="volume control")

    def change_volume(self, delta: int) -> ActionResult:
        return self._osascript(
            f"set v to (output volume of (get volume settings)) + ({int(delta)})",
            "if v > 100 then set v to 100",
            "if v < 0 then set v to 0",
            "set volume output volume v",
            purpose="volume control",
        )

    def toggle_mute(self) -> ActionResult:
        return self._osascript(
            "set volume output muted (not (output muted of (get volume settings)))",
            purpose="volume control",
        )

    def media_key(self, key: MediaKey) -> ActionResult:
        spotify, music = _PLAYER_VERBS[key]
        return self._osascript(
            'if application "Spotify" is running then',
            f'tell application "Spotify" to {spotify}',
            'else if application "Music" is running then',
            f'tell application "Music" to {music}',
            "else",
            'error "no running media player (Spotify or Music)"',
            "end if",
            purpose="media control",
        )

    def speak(self, text: str, *, rate_wpm: int | None = None) -> ActionResult:
        missing = self._require("say", "speech")
        if missing:
            return missing
        spoken = f" {text}" if text.startswith("-") else text  # never parsed as an option
        argv = ["say"] + (["-r", str(int(rate_wpm))] if rate_wpm else []) + [spoken]
        return self._exec(argv, timeout=_SPEECH_TIMEOUT)

    # -- session and power ---------------------------------------------------
    def lock_screen(self) -> ActionResult:
        """Sleeps the display; it locks when 'Require password' is set to immediately."""
        missing = self._require("pmset", "locking the screen")
        return missing or self._exec(["pmset", "displaysleepnow"])

    def sleep(self) -> ActionResult:
        missing = self._require("pmset", "sleeping")
        return missing or self._exec(["pmset", "sleepnow"])

    def _system_event(self, event: str) -> ActionResult:
        return self._osascript(f'tell application "System Events" to {event}', purpose="session control")

    def shutdown(self) -> ActionResult:
        return self._system_event("shut down")

    def restart(self) -> ActionResult:
        return self._system_event("restart")

    def log_out(self) -> ActionResult:
        return self._system_event("log out")

    # -- applications --------------------------------------------------------
    def open_target(self, target: str) -> ActionResult:
        missing = self._require("open", "opening files and links")
        return missing or self._exec(["open", target])

    def launch_app(self, target: str) -> ActionResult:
        missing = self._require("open", "launching applications")
        return missing or self._exec(["open", "-a", target])

    def installed_apps(self, progress: ScanProgress | None = None) -> dict[str, str]:
        directories = self._apps_dirs
        if directories is None:
            directories = [*_DEFAULT_APP_DIRS, Path.home() / "Applications"]
        apps: dict[str, str] = {}
        for directory in directories:
            try:
                bundles = sorted(directory.glob("*.app"))
            except OSError:
                continue
            for bundle in bundles:
                apps.setdefault(bundle.stem.lower(), str(bundle))
        return apps
