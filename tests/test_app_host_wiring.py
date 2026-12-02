"""The GUI reaches the operating system through the host backend, not Win32."""

import json
from unittest.mock import MagicMock, patch

import pytest

from src.darius_ai.gui import app as app_module
from src.darius_ai.host import registry
from src.darius_ai.host.base import HostBackend


class RecordingHost(HostBackend):
    name = "recording"

    def __init__(self, *, instance_free=True, apps=None, progress_events=()):
        self.instance_free = instance_free
        self.apps = apps or {}
        self.progress_events = progress_events
        self.acquired = []
        self.released = 0

    def acquire_single_instance(self, name):
        self.acquired.append(name)
        return self.instance_free

    def release_single_instance(self):
        self.released += 1

    def installed_apps(self, progress=None):
        for event in self.progress_events:
            if progress:
                progress(*event)
        return dict(self.apps)


@pytest.fixture(autouse=True)
def _restore_host():
    yield
    registry.reset_host()


def make_app():
    app = object.__new__(app_module.DariusFinal)
    app.set_status = MagicMock()
    app.after = MagicMock()
    app.installed_apps = {}
    return app


class TestSingleInstance:
    def test_first_instance_keeps_running(self):
        host = RecordingHost(instance_free=True)
        registry.set_host(host)
        app_module._acquire_single_instance_mutex()
        assert host.acquired == ["DariusAI_SingleInstance"]

    def test_second_instance_shows_an_error_and_exits(self):
        registry.set_host(RecordingHost(instance_free=False))
        with patch("tkinter.messagebox.showerror") as error, pytest.raises(SystemExit) as exit_info:
            app_module._acquire_single_instance_mutex()
        assert exit_info.value.code == 0
        assert error.call_args[0][0] == "DARIUS AI"
        assert "instancia" in error.call_args[0][1]


class TestApplicationScan:
    def test_uses_the_host_scan_and_caches_the_result(self, tmp_path, monkeypatch):
        cache = tmp_path / "apps_cache.json"
        monkeypatch.setattr(app_module, "APP_CACHE", cache)
        registry.set_host(RecordingHost(apps={"calc": "calc", "tool": "/opt/tool"}))
        app = make_app()
        app._scan_applications()
        assert app.installed_apps == {"calc": "calc", "tool": "/opt/tool"}
        assert json.loads(cache.read_text(encoding="utf-8"))["apps"] == app.installed_apps

    def test_keeps_the_existing_status_text_while_scanning(self, tmp_path, monkeypatch):
        monkeypatch.setattr(app_module, "APP_CACHE", tmp_path / "apps_cache.json")
        registry.set_host(RecordingHost(progress_events=[(100, "Program Files")]))
        app = make_app()
        app._scan_applications()
        messages = [call.args[0] for call in app.set_status.call_args_list]
        assert "ESCANEANDO: 100 EXES EN Program Files..." in messages
        assert messages[-1] == "BASE DE DATOS: 0 APPS"


def test_gui_module_no_longer_imports_winreg_at_import_time():
    assert not hasattr(app_module, "winreg")
