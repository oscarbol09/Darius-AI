"""Windows backend, exercised on any OS with fake pywin32/winreg modules.

The code under test was moved out of the GUI without changing its logic, so
these tests pin the behaviour that existed before: the global mutex name, the
registry hives that are scanned, and which executables are indexed.
"""

import os
import sys
import types
from pathlib import Path

import pytest

from src.darius_ai.host import registry
from src.darius_ai.host.base import Capability
from src.darius_ai.host.windows import WindowsBackend

ERROR_ALREADY_EXISTS = 183


@pytest.fixture
def fake_pywin32(monkeypatch):
    state = types.SimpleNamespace(last_error=0, created=[], closed=[])
    win32event = types.ModuleType("win32event")
    win32api = types.ModuleType("win32api")
    winerror = types.ModuleType("winerror")
    winerror.ERROR_ALREADY_EXISTS = ERROR_ALREADY_EXISTS

    def create_mutex(attrs, owned, name):
        state.created.append(name)
        return f"handle:{name}"

    win32event.CreateMutex = create_mutex
    win32api.GetLastError = lambda: state.last_error
    win32api.CloseHandle = lambda handle: state.closed.append(handle)
    for module in (win32event, win32api, winerror):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return state


class TestSingleInstance:
    def test_uses_the_historical_global_mutex_name(self, fake_pywin32):
        host = WindowsBackend()
        assert host.acquire_single_instance("DariusAI_SingleInstance") is True
        assert fake_pywin32.created == ["Global\\DariusAI_SingleInstance"]

    def test_refuses_when_the_mutex_already_exists(self, fake_pywin32):
        fake_pywin32.last_error = ERROR_ALREADY_EXISTS
        assert WindowsBackend().acquire_single_instance("DariusAI_SingleInstance") is False

    def test_release_closes_the_handle_once(self, fake_pywin32):
        host = WindowsBackend()
        host.acquire_single_instance("x")
        host.release_single_instance()
        host.release_single_instance()
        assert fake_pywin32.closed == ["handle:Global\\x"]

    def test_without_pywin32_the_instance_is_always_granted(self, monkeypatch):
        for name in ("win32event", "win32api", "winerror"):
            monkeypatch.setitem(sys.modules, name, None)  # makes the import raise ImportError
        assert WindowsBackend().acquire_single_instance("x") is True


class TestLockAndOpen:
    def test_lock_calls_lockworkstation(self, monkeypatch):
        calls = []
        user32 = types.SimpleNamespace(LockWorkStation=lambda: calls.append(1) or 1)
        monkeypatch.setattr("ctypes.windll", types.SimpleNamespace(user32=user32), raising=False)
        assert WindowsBackend().lock_screen().ok
        assert calls == [1]

    def test_lock_reports_failure_when_the_api_returns_zero(self, monkeypatch):
        user32 = types.SimpleNamespace(LockWorkStation=lambda: 0)
        monkeypatch.setattr("ctypes.windll", types.SimpleNamespace(user32=user32), raising=False)
        assert not WindowsBackend().lock_screen().ok

    def test_lock_without_windll_is_a_clean_failure(self, monkeypatch):
        monkeypatch.delattr("ctypes.windll", raising=False)
        assert not WindowsBackend().lock_screen().ok

    def test_launch_and_open_use_startfile(self, monkeypatch):
        opened = []
        monkeypatch.setattr(os, "startfile", opened.append, raising=False)
        host = WindowsBackend()
        assert host.launch_app(r"C:\Tools\app.exe").ok
        assert host.open_target("https://example.com").ok
        assert opened == [r"C:\Tools\app.exe", "https://example.com"]

    def test_startfile_errors_are_returned_not_raised(self, monkeypatch):
        def boom(path):
            raise OSError("no association")

        monkeypatch.setattr(os, "startfile", boom, raising=False)
        result = WindowsBackend().launch_app("broken")
        assert not result.ok
        assert "no association" in result.message


class FakeKey:
    def __init__(self, children=None, values=None):
        self.children = children or {}
        self.values = values or {}

    def Close(self):  # noqa: N802 - mirrors winreg
        pass


def make_winreg(tree):
    module = types.ModuleType("winreg")
    module.HKEY_LOCAL_MACHINE = "HKLM"
    module.HKEY_CURRENT_USER = "HKCU"

    def open_key(parent, sub):
        if isinstance(parent, FakeKey):
            return parent.children[sub]
        try:
            return tree[(parent, sub)]
        except KeyError as exc:
            raise FileNotFoundError(sub) from exc

    def query_value(key, name):
        if name not in key.values:
            raise FileNotFoundError(name)
        return key.values[name], 1

    module.OpenKey = open_key
    module.QueryInfoKey = lambda key: (len(key.children), 0, 0)
    module.EnumKey = lambda key, index: list(key.children)[index]
    module.QueryValueEx = query_value
    return module


UNINSTALL = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"


class TestInstalledApps:
    def test_includes_the_builtin_windows_tools(self, monkeypatch, tmp_path):
        monkeypatch.setitem(sys.modules, "winreg", make_winreg({}))
        apps = WindowsBackend(program_dirs=[tmp_path]).installed_apps()
        assert apps["calculadora"] == "calc"
        assert apps["bloc de notas"] == "notepad"
        assert apps["panel de control"] == "control"

    def test_reads_install_locations_from_the_uninstall_registry(self, monkeypatch, tmp_path):
        tree = {
            ("HKLM", UNINSTALL): FakeKey(
                {
                    "a": FakeKey(values={"DisplayName": "Cool Editor", "InstallLocation": r"C:\Cool"}),
                    "b": FakeKey(values={"DisplayName": "No Location"}),
                    "c": FakeKey(values={"DisplayName": "Empty", "InstallLocation": ""}),
                }
            )
        }
        monkeypatch.setitem(sys.modules, "winreg", make_winreg(tree))
        apps = WindowsBackend(program_dirs=[tmp_path]).installed_apps()
        assert apps["cool editor"] == r"C:\Cool"
        assert "no location" not in apps
        assert "empty" not in apps

    def test_scans_program_folders_for_executables(self, monkeypatch, tmp_path):
        monkeypatch.setitem(sys.modules, "winreg", make_winreg({}))
        (tmp_path / "Tool").mkdir()
        exe = tmp_path / "Tool" / "my-cool_tool.exe"
        exe.write_text("x")
        (tmp_path / "Tool" / "readme.txt").write_text("x")
        apps = WindowsBackend(program_dirs=[tmp_path, tmp_path / "missing"]).installed_apps()
        assert apps["my cool tool"] == str(exe)

    def test_registry_entries_win_over_scanned_executables(self, monkeypatch, tmp_path):
        tree = {("HKCU", UNINSTALL): FakeKey({"a": FakeKey(values={"DisplayName": "Tool", "InstallLocation": "reg"})})}
        monkeypatch.setitem(sys.modules, "winreg", make_winreg(tree))
        (tmp_path / "tool.exe").write_text("x")
        assert WindowsBackend(program_dirs=[tmp_path]).installed_apps()["tool"] == "reg"

    def test_reports_scan_progress_every_hundred_executables(self, monkeypatch, tmp_path):
        monkeypatch.setitem(sys.modules, "winreg", make_winreg({}))
        for i in range(250):
            (tmp_path / f"app{i}.exe").write_text("x")
        seen = []
        host = WindowsBackend(program_dirs=[tmp_path])
        host.installed_apps(progress=lambda count, folder: seen.append((count, folder)))
        assert seen == [(100, tmp_path.name), (200, tmp_path.name)]


def test_declares_the_capabilities_it_implements():
    caps = WindowsBackend().capabilities
    expected = {
        Capability.SINGLE_INSTANCE,
        Capability.LOCK_SCREEN,
        Capability.LAUNCH_APP,
        Capability.INSTALLED_APPS,
        Capability.VOLUME,
        Capability.MEDIA_KEYS,
    }
    assert expected <= caps
    assert Capability.POWER not in caps  # still handled by the legacy Windows modules


def test_registry_maps_win32():
    assert isinstance(registry.create_backend("win32"), WindowsBackend)


def test_default_program_dirs_come_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "pf"))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "pf86"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert WindowsBackend()._default_program_dirs() == [
        Path(tmp_path / "pf"),
        Path(tmp_path / "pf86"),
        Path(tmp_path / "local") / "Programs",
    ]
