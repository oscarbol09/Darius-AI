"""Voice commands on macOS and Linux: same spoken phrases, native tools underneath."""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import platformdirs
import psutil
import pytest

from src.darius_ai.host import registry
from src.darius_ai.host.base import ActionResult, HostBackend
from src.darius_ai.system import portable_commands as pc


@pytest.fixture
def host():
    backend = MagicMock(spec=HostBackend)
    for method in ("launch_app", "open_target", "lock_screen", "sleep", "log_out"):
        getattr(backend, method).return_value = ActionResult(True)
    registry.set_host(backend)
    yield backend
    registry.reset_host()


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")


# -- launching applications --------------------------------------------------


def test_macos_opens_an_app_by_its_bundle_name(host, mac):
    assert pc.resolve_and_launch("calculadora") == "Calculadora"
    host.launch_app.assert_called_once_with("Calculator")


def test_linux_launches_the_first_installed_candidate(host, linux, monkeypatch):
    monkeypatch.setattr(pc, "_which", lambda name: f"/usr/bin/{name}" if name == "kcalc" else None)
    assert pc.resolve_and_launch("calculadora") == "Calculadora"
    host.launch_app.assert_called_once_with("kcalc")


def test_linux_reports_failure_when_no_candidate_is_installed(host, linux, monkeypatch):
    monkeypatch.setattr(pc, "_which", lambda name: None)
    assert pc.resolve_and_launch("calculadora") is None
    host.launch_app.assert_not_called()


def test_a_failed_launch_is_not_announced(host, mac):
    host.launch_app.return_value = ActionResult(False, "app not found")
    assert pc.resolve_and_launch("firefox") is None


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("descargas", platformdirs.user_downloads_dir),
        ("documentos", platformdirs.user_documents_dir),
        ("escritorio", platformdirs.user_desktop_dir),
    ],
)
@pytest.mark.skipif(sys.platform == "win32", reason="platformdirs on Windows fails once sys.platform is faked")
def test_user_folders_open_in_the_localized_folder(host, linux, phrase, expected):
    assert pc.resolve_and_launch(phrase)
    host.open_target.assert_called_once_with(str(expected()))


def test_the_trash_opens_where_each_system_keeps_it(host, linux, mac):
    pc.resolve_and_launch("papelera")
    host.open_target.assert_called_with(str(Path.home() / ".Trash"))


def test_linux_trash_uses_the_trash_uri(host, linux):
    pc.resolve_and_launch("papelera")
    host.open_target.assert_called_with("trash:///")


def test_unknown_or_windows_only_phrases_do_not_launch_anything(host, linux):
    assert pc.resolve_and_launch("editor del registro") is None
    assert pc.resolve_and_launch("frase sin sentido alguno") is None
    host.launch_app.assert_not_called()
    host.open_target.assert_not_called()


# -- actions -----------------------------------------------------------------


def test_lock_screen_goes_to_the_host(host):
    entry = pc.resolve_action("bloquear pantalla")
    assert entry is not None
    assert pc.run_action(entry)[0] is True
    host.lock_screen.assert_called_once_with()


def test_a_host_failure_is_reported_with_its_reason(host):
    host.lock_screen.return_value = ActionResult(False, "no screen locker found")
    ok, message = pc.run_action(pc.resolve_action("bloquear pantalla"))
    assert ok is False
    assert "no screen locker" in message


def test_sleep_and_log_out_keep_their_confirmation_requirement(host):
    assert pc.resolve_action("suspender equipo")["confirm"] is True
    assert pc.resolve_action("cerrar sesion")["confirm"] is True
    pc.run_action(pc.resolve_action("suspender equipo"))
    pc.run_action(pc.resolve_action("cerrar sesion"))
    host.sleep.assert_called_once_with()
    host.log_out.assert_called_once_with()


def test_windows_only_actions_do_not_resolve():
    for phrase in ("activar firewall", "vaciar papelera", "ver servicios activos", "hibernar equipo"):
        assert pc.resolve_action(phrase) is None, phrase


def test_window_management_waits_for_its_own_port():
    for phrase in ("modo trading", "enfocar cursor", "ver monitores"):
        assert pc.resolve_action(phrase) is None, phrase


def test_platform_neutral_python_actions_are_kept_as_they_are():
    entry = pc.resolve_action("pausar musica")
    assert entry is not None
    assert entry["action"]["type"] == "python"


def test_python_actions_are_delegated_to_the_shared_runner(monkeypatch):
    seen = {}
    monkeypatch.setattr(pc._win, "run_action", lambda entry: seen.setdefault("entry", entry) and (True, "ok"))
    entry = pc.resolve_action("pausar musica")
    assert pc.run_action(entry) == (True, "ok")
    assert seen["entry"] is entry


# -- system information through psutil --------------------------------------

GIB = 1024**3


def test_ram_report(monkeypatch):
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(used=4 * GIB, total=16 * GIB, percent=25.0))
    ok, text = pc.run_action(pc.resolve_action("ver uso de ram"))
    assert ok is True
    assert "4.0 GB" in text
    assert "16.0 GB" in text


def test_cpu_report(monkeypatch):
    monkeypatch.setattr(psutil, "cpu_percent", lambda interval=None: 37.0)
    ok, text = pc.run_action(pc.resolve_action("ver uso de cpu"))
    assert ok is True
    assert "37%" in text


def test_disk_report_uses_the_system_volume(monkeypatch):
    asked = []

    def usage(path):
        asked.append(path)
        return SimpleNamespace(free=100 * GIB, total=500 * GIB, percent=80.0)

    monkeypatch.setattr(psutil, "disk_usage", usage)
    ok, text = pc.run_action(pc.resolve_action("ver espacio en disco"))
    assert ok is True
    assert "100.0 GB" in text
    assert asked == [pc.system_disk_root()]


def test_uptime_is_spoken_in_days_hours_and_minutes(monkeypatch):
    monkeypatch.setattr(pc.time, "time", lambda: 1_000_000.0)
    monkeypatch.setattr(psutil, "boot_time", lambda: 1_000_000.0 - (2 * 86400 + 3 * 3600 + 5 * 60))
    ok, text = pc.run_action(pc.resolve_action("tiempo encendido"))
    assert ok is True
    assert "2 días" in text
    assert "3 horas" in text
    assert "5 minutos" in text


def test_ip_lists_non_loopback_ipv4_addresses(monkeypatch):
    import socket

    addrs = {
        "lo": [SimpleNamespace(family=socket.AF_INET, address="127.0.0.1")],
        "eth0": [
            SimpleNamespace(family=socket.AF_INET6, address="fe80::1"),
            SimpleNamespace(family=socket.AF_INET, address="192.168.1.20"),
        ],
    }
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: addrs)
    ok, text = pc.run_action(pc.resolve_action("ver ip"))
    assert ok is True
    assert "192.168.1.20" in text
    assert "127.0.0.1" not in text


def test_ip_without_a_network_says_so(monkeypatch):
    monkeypatch.setattr(psutil, "net_if_addrs", dict)
    ok, text = pc.run_action(pc.resolve_action("ver ip"))
    assert ok is False
    assert "red" in text


def test_os_version_is_not_called_windows():
    entry = pc.resolve_action("ver version de windows")
    assert "Windows" not in entry["desc"]
    ok, text = pc.run_action(entry)
    assert ok is True
    assert text


def test_bridge_backed_actions_call_the_bridge(monkeypatch):
    from src.darius_ai.core import agentic_bridge

    monkeypatch.setattr(agentic_bridge.bridge, "flush_dns", lambda: (True, "DNS OK"))
    monkeypatch.setattr(agentic_bridge.bridge, "get_top_processes", lambda count=5: (True, "top"))
    monkeypatch.setattr(agentic_bridge.bridge, "execute_gh", lambda args, **kw: (True, f"gh {args}"))
    monkeypatch.setattr(agentic_bridge.bridge, "execute_git", lambda cmd, **kw: (True, f"git {cmd}"))
    assert pc.run_action(pc.resolve_action("limpiar cache dns")) == (True, "DNS OK")
    assert pc.run_action(pc.resolve_action("procesos que mas consumen")) == (True, "top")
    assert pc.run_action(pc.resolve_action("ver prs de github")) == (True, "gh pr list")
    assert pc.run_action(pc.resolve_action("ver estado de git")) == (True, "git status --short")
