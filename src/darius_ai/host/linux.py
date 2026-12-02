"""Linux backend: PipeWire/PulseAudio/ALSA, systemd-logind and freedesktop tools."""

from __future__ import annotations

import os
import shlex
from collections.abc import Callable, Sequence
from pathlib import Path

from src.darius_ai.host._posix import PosixBackend
from src.darius_ai.host.base import ActionResult, Capability, MediaKey, ScanProgress
from src.darius_ai.host.runner import CommandRunner, run_command

_LOCKERS: tuple[tuple[str, ...], ...] = (
    ("loginctl", "lock-session"),
    ("xdg-screensaver", "lock"),
    ("gnome-screensaver-command", "--lock"),
    ("qdbus", "org.freedesktop.ScreenSaver", "/ScreenSaver", "Lock"),
)
_PLAYERCTL = {
    MediaKey.PLAY_PAUSE: "play-pause",
    MediaKey.NEXT: "next",
    MediaKey.PREVIOUS: "previous",
    MediaKey.STOP: "stop",
}
_NO_AUDIO_TOOL = "no volume tool found; install wireplumber (wpctl), pulseaudio-utils (pactl) or alsa-utils (amixer)"
_SPEECH_TIMEOUT = 120.0


class LinuxBackend(PosixBackend):
    name = "linux"

    def __init__(
        self,
        *,
        runner: CommandRunner = run_command,
        which: Callable[[str], str | None] | None = None,
        lock_dir: Path | None = None,
        apps_dirs: Sequence[Path] | None = None,
    ) -> None:
        if which is None:
            import shutil

            which = shutil.which
        super().__init__(runner=runner, which=which, lock_dir=lock_dir)
        self._apps_dirs = apps_dirs
        self.capabilities = self._detect_capabilities()

    def _detect_capabilities(self) -> frozenset[Capability]:
        found = {Capability.INSTALLED_APPS, Capability.LAUNCH_APP, Capability.SINGLE_INSTANCE}
        checks = {
            Capability.VOLUME: ("wpctl", "pactl", "amixer"),
            Capability.MEDIA_KEYS: ("playerctl",),
            Capability.LOCK_SCREEN: tuple(c[0] for c in _LOCKERS),
            Capability.POWER: ("systemctl",),
            Capability.OPEN_TARGET: ("xdg-open", "gio"),
            Capability.LOCAL_SPEECH: ("spd-say", "espeak-ng", "espeak"),
        }
        for capability, binaries in checks.items():
            if any(self._have(b) for b in binaries):
                found.add(capability)
        return frozenset(found)

    # -- audio ---------------------------------------------------------------
    def _volume(self, wpctl: list[str], pactl: list[str], amixer: list[str]) -> ActionResult:
        for binary, argv in (("wpctl", wpctl), ("pactl", pactl), ("amixer", amixer)):
            if self._have(binary):
                return self._exec([binary, *argv])
        return ActionResult(False, _NO_AUDIO_TOOL)

    def set_volume(self, percent: int) -> ActionResult:
        level = f"{max(0, min(100, int(percent)))}%"
        return self._volume(
            ["set-volume", "@DEFAULT_AUDIO_SINK@", level],
            ["set-sink-volume", "@DEFAULT_SINK@", level],
            ["-q", "sset", "Master", level],
        )

    def change_volume(self, delta: int) -> ActionResult:
        step = abs(int(delta))
        sign = "+" if delta >= 0 else "-"
        return self._volume(
            ["set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{step}%{sign}"],
            ["set-sink-volume", "@DEFAULT_SINK@", f"{sign}{step}%"],
            ["-q", "sset", "Master", f"{step}%{sign}"],
        )

    def toggle_mute(self) -> ActionResult:
        return self._volume(
            ["set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
            ["set-sink-mute", "@DEFAULT_SINK@", "toggle"],
            ["-q", "sset", "Master", "toggle"],
        )

    def media_key(self, key: MediaKey) -> ActionResult:
        if not self._have("playerctl"):
            return ActionResult(False, "playerctl is required for media keys; install the playerctl package")
        return self._exec(["playerctl", _PLAYERCTL[key]])

    def speak(self, text: str, *, rate_wpm: int | None = None) -> ActionResult:
        spoken = f" {text}" if text.startswith("-") else text  # never parsed as an option
        if self._have("spd-say"):
            argv = ["spd-say", "-w"]
            if rate_wpm:
                argv += ["-r", str(max(-100, min(100, round((rate_wpm - 175) / 175 * 100))))]
            return self._exec([*argv, spoken], timeout=_SPEECH_TIMEOUT)
        for engine in ("espeak-ng", "espeak"):
            if self._have(engine):
                argv = [engine] + (["-s", str(int(rate_wpm))] if rate_wpm else [])
                return self._exec([*argv, spoken], timeout=_SPEECH_TIMEOUT)
        return ActionResult(False, "no speech engine found; install speech-dispatcher or espeak-ng")

    # -- session and power ---------------------------------------------------
    def lock_screen(self) -> ActionResult:
        last = ActionResult(False, "no screen locker found; install systemd (loginctl) or xdg-utils")
        for argv in _LOCKERS:
            if self._have(argv[0]):
                last = self._exec(argv)
                if last.ok:
                    return last
        return last

    def _systemctl(self, verb: str) -> ActionResult:
        if not self._have("systemctl"):
            return ActionResult(False, "systemctl is required for power actions")
        return self._exec(["systemctl", verb])

    def sleep(self) -> ActionResult:
        return self._systemctl("suspend")

    def shutdown(self) -> ActionResult:
        return self._systemctl("poweroff")

    def restart(self) -> ActionResult:
        return self._systemctl("reboot")

    def log_out(self) -> ActionResult:
        if not self._have("loginctl"):
            return ActionResult(False, "loginctl is required to end the session")
        session = os.environ.get("XDG_SESSION_ID")
        if session:
            return self._exec(["loginctl", "terminate-session", session])
        return self._exec(["loginctl", "terminate-user", os.environ.get("USER", "")])

    # -- applications --------------------------------------------------------
    def open_target(self, target: str) -> ActionResult:
        if self._have("xdg-open"):
            return self._exec(["xdg-open", target], detach=True)
        if self._have("gio"):
            return self._exec(["gio", "open", target], detach=True)
        return ActionResult(False, "xdg-open is required to open files and links; install xdg-utils")

    def launch_app(self, target: str) -> ActionResult:
        try:
            argv = shlex.split(target)
        except ValueError as exc:
            return ActionResult(False, f"invalid launch command: {exc}")
        if not argv:
            return ActionResult(False, "empty launch command")
        return self._exec(argv, detach=True)

    def installed_apps(self, progress: ScanProgress | None = None) -> dict[str, str]:
        apps: dict[str, str] = {}
        for directory in self._applications_dirs():
            try:
                entries = sorted(directory.glob("*.desktop"))
            except OSError:
                continue
            for entry in entries:
                parsed = _read_desktop_entry(entry)
                if parsed is None:
                    continue
                name, command = parsed
                apps.setdefault(name.lower(), command)
                apps.setdefault(Path(shlex.split(command)[0]).name.lower(), command)
        return apps

    def _applications_dirs(self) -> list[Path]:
        if self._apps_dirs is not None:
            return list(self._apps_dirs)
        home = Path.home()
        data_home = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
        raw_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
        data_dirs = [Path(p) for p in raw_dirs.split(":") if p]
        roots = [
            data_home,
            *data_dirs,
            data_home / "flatpak" / "exports" / "share",
            Path("/var/lib/flatpak/exports/share"),
            Path("/var/lib/snapd/desktop"),
        ]
        return [root / "applications" for root in roots]


def _read_desktop_entry(path: Path) -> tuple[str, str] | None:
    """Return ``(name, command)`` for a launchable entry, or None to skip it."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    fields: dict[str, str] = {}
    in_entry = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            in_entry = line == "[Desktop Entry]"
        elif in_entry and "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            fields.setdefault(key.strip(), value.strip())
    if fields.get("Type") != "Application" or "true" in (fields.get("NoDisplay", ""), fields.get("Hidden", "")):
        return None
    name, exec_line = fields.get("Name", ""), fields.get("Exec", "")
    if not name or not exec_line:
        return None
    command = _clean_exec(exec_line)
    return (name, command) if command else None


def _clean_exec(exec_line: str) -> str:
    """Drop freedesktop field codes (%u, %F, ...) and keep literal ``%%``."""
    out, i = [], 0
    while i < len(exec_line):
        ch = exec_line[i]
        if ch == "%" and i + 1 < len(exec_line):
            if exec_line[i + 1] == "%":
                out.append("%")
            i += 2
            continue
        out.append(ch)
        i += 1
    try:
        argv = shlex.split("".join(out))
    except ValueError:
        return ""
    return shlex.join(argv)
