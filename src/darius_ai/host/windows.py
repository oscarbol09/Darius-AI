"""Windows backend.

The instance mutex, the application scan, the lock call, the volume control
and the media keys were moved here from the GUI, the lockdown module and the
media controller without changing their logic. The rest of the Win32
automation still lives in the legacy Windows modules and is not routed
through this backend yet.
"""

from __future__ import annotations

import contextlib
import logging
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from src.darius_ai.host.base import ActionResult, Capability, HostBackend, MediaKey, ScanProgress
from src.darius_ai.host.runner import CommandRunner, run_command

log = logging.getLogger("DARIUS.Host.Windows")

# Virtual-key codes for the multimedia keys; keybd_event needs no focused window.
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF
_MEDIA_VK = {
    MediaKey.NEXT: 0xB0,
    MediaKey.PREVIOUS: 0xB1,
    MediaKey.STOP: 0xB2,
    MediaKey.PLAY_PAUSE: 0xB3,
}
_KEYEVENTF_KEYUP = 0x0002
# One volume key press moves the master volume by 2 %.
_PERCENT_PER_KEY_PRESS = 2

_BUILTIN_APPS = {
    "calculadora": "calc",
    "bloc de notas": "notepad",
    "explorador": "explorer",
    "paint": "mspaint",
    "task manager": "taskmgr",
    "panel de control": "control",
}
_UNINSTALL_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
_UNINSTALL_KEY_WOW64 = r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"
_PROGRESS_EVERY = 100


def _pycaw_endpoint() -> Any:
    """Master-volume endpoint of the default speakers, or None without pycaw."""
    try:
        from pycaw.pycaw import AudioUtilities

        speakers = AudioUtilities.GetSpeakers()
        if speakers is None:
            return None
        if hasattr(speakers, "EndpointVolume"):
            return speakers.EndpointVolume

        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL
        from pycaw.api.endpointvolume import IAudioEndpointVolume

        interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))
    except Exception as exc:
        log.debug(f"pycaw is not available: {exc}")
        return None


class WindowsBackend(HostBackend):
    name = "windows"
    capabilities = frozenset(
        {
            Capability.SINGLE_INSTANCE,
            Capability.VOLUME,
            Capability.MEDIA_KEYS,
            Capability.LOCK_SCREEN,
            Capability.OPEN_TARGET,
            Capability.LAUNCH_APP,
            Capability.INSTALLED_APPS,
        }
    )

    def __init__(
        self,
        *,
        program_dirs: Sequence[Path] | None = None,
        user32: Any = None,
        endpoint_factory: Callable[[], Any] | None = None,
        runner: CommandRunner = run_command,
    ) -> None:
        self._program_dirs = program_dirs
        self._mutex_handle: Any = None
        self._injected_user32 = user32
        self._endpoint_factory = endpoint_factory or _pycaw_endpoint
        self._run = runner

    @staticmethod
    def _real_user32() -> Any:
        import ctypes

        return getattr(getattr(ctypes, "windll", None), "user32", None)

    def _user32(self) -> Any:
        return self._injected_user32 or self._real_user32()

    # -- single instance -----------------------------------------------------
    def acquire_single_instance(self, name: str) -> bool:
        try:
            import win32api
            import win32event
            import winerror
        except ImportError:
            return True
        self._mutex_handle = win32event.CreateMutex(None, False, f"Global\\{name}")
        return bool(win32api.GetLastError() != winerror.ERROR_ALREADY_EXISTS)

    def release_single_instance(self) -> None:
        handle, self._mutex_handle = self._mutex_handle, None
        if handle is None:
            return
        with contextlib.suppress(Exception):
            import win32api

            win32api.CloseHandle(handle)

    # -- audio ---------------------------------------------------------------
    def _press(self, vk: int, times: int = 1) -> ActionResult:
        user32 = self._user32()
        if user32 is None:
            return ActionResult(False, "user32 is not available")
        try:
            for _ in range(times):
                user32.keybd_event(vk, 0, 0, 0)
                user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
        except Exception as exc:
            log.warning(f"Key 0x{vk:02X} could not be sent: {exc}")
            return ActionResult(False, str(exc))
        return ActionResult(True)

    def media_key(self, key: MediaKey) -> ActionResult:
        return self._press(_MEDIA_VK[key])

    def toggle_mute(self) -> ActionResult:
        return self._press(_VK_VOLUME_MUTE)

    def change_volume(self, delta: int) -> ActionResult:
        if delta == 0:
            return ActionResult(True)
        presses = max(1, round(abs(delta) / _PERCENT_PER_KEY_PRESS))
        return self._press(_VK_VOLUME_UP if delta > 0 else _VK_VOLUME_DOWN, presses)

    def set_volume(self, percent: int) -> ActionResult:
        target = max(0, min(100, int(percent)))
        endpoint = self._endpoint_factory()
        if endpoint is not None:
            try:
                endpoint.SetMasterVolumeLevelScalar(target / 100.0, None)
                return ActionResult(True, f"Master volume set to {target}%")
            except Exception as exc:
                log.warning(f"pycaw could not set the volume: {exc}")
        # Without pycaw: drive the volume keys to the floor, then climb to the target.
        script = (
            "$wsh = New-Object -ComObject WScript.Shell; "
            f"$target = {target}; "
            "for ($i=0; $i -lt 50; $i++) { $wsh.SendKeys([char]174) }; "
            "$steps = [math]::Round($target / 2); "
            "for ($i=0; $i -lt $steps; $i++) { $wsh.SendKeys([char]175) }"
        )
        if self._run(["powershell", "-NoProfile", "-Command", script], timeout=5).ok:
            return ActionResult(True, f"Master volume set to {target}% through PowerShell")
        return ActionResult(False, f"Could not set the master volume to {target}%")

    # -- session -------------------------------------------------------------
    def lock_screen(self) -> ActionResult:
        user32 = self._user32()
        if user32 is None or not hasattr(user32, "LockWorkStation"):
            return ActionResult(False, "user32.LockWorkStation is not available")
        return ActionResult(bool(user32.LockWorkStation()))

    # -- applications --------------------------------------------------------
    def open_target(self, target: str) -> ActionResult:
        return self._startfile(target)

    def launch_app(self, target: str) -> ActionResult:
        return self._startfile(target)

    @staticmethod
    def _startfile(target: str) -> ActionResult:
        try:
            os.startfile(target)  # noqa: S606
        except Exception as exc:
            return ActionResult(False, str(exc))
        return ActionResult(True)

    def installed_apps(self, progress: ScanProgress | None = None) -> dict[str, str]:
        apps = dict(_BUILTIN_APPS)
        apps.update(self._registry_apps())
        self._scan_program_dirs(apps, progress)
        return apps

    @staticmethod
    def _registry_apps() -> dict[str, str]:
        import winreg

        found: dict[str, str] = {}
        hives = (
            (winreg.HKEY_LOCAL_MACHINE, _UNINSTALL_KEY),
            (winreg.HKEY_LOCAL_MACHINE, _UNINSTALL_KEY_WOW64),
            (winreg.HKEY_CURRENT_USER, _UNINSTALL_KEY),
        )
        for hive, path in hives:
            try:
                key = winreg.OpenKey(hive, path)
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    try:
                        sub_key = winreg.OpenKey(key, winreg.EnumKey(key, i))
                        try:
                            name, _ = winreg.QueryValueEx(sub_key, "DisplayName")
                            location, _ = winreg.QueryValueEx(sub_key, "InstallLocation")
                            if name and location:
                                found[name.lower().strip()] = location.strip()
                        except FileNotFoundError:
                            pass
                        finally:
                            sub_key.Close()
                    except OSError:
                        continue
                key.Close()
            except OSError:
                continue
        return found

    def _default_program_dirs(self) -> list[Path]:
        return [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
        ]

    def _scan_program_dirs(self, apps: dict[str, str], progress: ScanProgress | None) -> None:
        folders = self._program_dirs if self._program_dirs is not None else self._default_program_dirs()
        for folder in folders:
            if not folder.exists():
                continue
            try:
                for i, exe in enumerate(folder.rglob("*.exe")):
                    if progress and i % _PROGRESS_EVERY == 0 and i > 0:
                        progress(i, folder.name)
                    stem = exe.stem.lower().replace("-", " ").replace("_", " ")
                    if stem not in apps:
                        apps[stem] = str(exe)
            except PermissionError:
                continue
