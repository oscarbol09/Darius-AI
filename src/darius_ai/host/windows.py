"""Windows backend.

The instance mutex, the application scan and the lock call were moved here from
the GUI and the lockdown module without changing their logic. Volume, media
keys and the rest of the Win32 automation still live in the legacy Windows
modules and are not routed through this backend yet.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.darius_ai.host.base import ActionResult, Capability, HostBackend, ScanProgress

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


class WindowsBackend(HostBackend):
    name = "windows"
    capabilities = frozenset(
        {
            Capability.SINGLE_INSTANCE,
            Capability.LOCK_SCREEN,
            Capability.OPEN_TARGET,
            Capability.LAUNCH_APP,
            Capability.INSTALLED_APPS,
        }
    )

    def __init__(self, *, program_dirs: Sequence[Path] | None = None) -> None:
        self._program_dirs = program_dirs
        self._mutex_handle: Any = None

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

    # -- session -------------------------------------------------------------
    def lock_screen(self) -> ActionResult:
        import ctypes

        user32 = getattr(getattr(ctypes, "windll", None), "user32", None)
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
