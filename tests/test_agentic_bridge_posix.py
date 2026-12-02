"""AgenticBridge on macOS and Linux: sh instead of cmd, psutil instead of PowerShell."""

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import psutil
import pytest

from src.darius_ai.core import agentic_bridge
from src.darius_ai.core.agentic_bridge import AgenticBridge
from src.darius_ai.host.runner import CommandResult


@pytest.fixture
def posix(monkeypatch):
    monkeypatch.setattr(agentic_bridge, "_is_windows", lambda: False)


def fake_process(name, rss):
    return SimpleNamespace(info={"name": name, "memory_info": SimpleNamespace(rss=rss)})


MIB = 1024 * 1024


def test_cmd_runs_through_sh_off_windows(posix):
    with patch("subprocess.run") as run:
        run.return_value = MagicMock(returncode=0, stdout="hola\n", stderr="")
        ok, out = AgenticBridge().execute_cmd("echo hola")
    assert ok is True
    assert out == "hola"
    assert run.call_args.args[0] == ["/bin/sh", "-c", "echo hola"]


def test_powershell_needs_pwsh_off_windows(posix):
    with patch("shutil.which", return_value=None):
        ok, out = AgenticBridge().execute_powershell("Get-Process")
    assert ok is False
    assert "pwsh" in out


def test_powershell_uses_pwsh_when_installed(posix):
    with (
        patch("shutil.which", side_effect=lambda n: "/usr/bin/pwsh" if n == "pwsh" else None),
        patch("subprocess.run") as run,
    ):
        run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
        ok, _ = AgenticBridge().execute_powershell("Get-Date")
    assert ok is True
    assert run.call_args.args[0][0] == "/usr/bin/pwsh"


def test_top_processes_lists_the_heaviest_first(posix, monkeypatch):
    procs = [fake_process("small", 10 * MIB), fake_process("big", 900 * MIB), fake_process("mid", 300 * MIB)]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(procs))
    ok, out = AgenticBridge().get_top_processes(2)
    assert ok is True
    lines = out.splitlines()
    assert "big" in lines[1]
    assert "mid" in lines[2]
    assert "small" not in out
    assert "900.0" in lines[1]


def test_top_processes_skips_processes_that_hide_their_memory(posix, monkeypatch):
    procs = [SimpleNamespace(info={"name": "denied", "memory_info": None}), fake_process("seen", 5 * MIB)]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(procs))
    ok, out = AgenticBridge().get_top_processes(5)
    assert ok is True
    assert "seen" in out
    assert "denied" not in out


def test_system_summary_reports_memory_and_the_root_disk(posix, monkeypatch):
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(available=2048 * MIB, total=8192 * MIB))
    monkeypatch.setattr(psutil, "disk_usage", lambda path: SimpleNamespace(free=50 * 1024 * MIB))
    monkeypatch.setattr(agentic_bridge, "system_disk_root", lambda: "/")  # sys.platform is still win32 on Windows CI
    ok, out = AgenticBridge().get_system_summary()
    assert ok is True
    assert "2048.0 MB libres de 8192.0 MB" in out
    assert "50.0 GB libres" in out
    assert "Disco C" not in out


def test_system_summary_reports_a_psutil_failure(posix, monkeypatch):
    def boom():
        raise OSError("no /proc")

    monkeypatch.setattr(psutil, "virtual_memory", boom)
    ok, out = AgenticBridge().get_system_summary()
    assert ok is False
    assert "no /proc" in out


@pytest.mark.parametrize(
    ("platform", "argv"),
    [("linux", ["resolvectl", "flush-caches"]), ("darwin", ["dscacheutil", "-flushcache"])],
)
def test_flush_dns_uses_the_native_tool(posix, monkeypatch, platform, argv):
    monkeypatch.setattr(sys, "platform", platform)
    with patch.object(agentic_bridge, "run_command", return_value=CommandResult(0)) as run:
        ok, _ = AgenticBridge().flush_dns()
    assert ok is True
    assert run.call_args.args[0] == argv


def test_flush_dns_explains_a_missing_tool(posix, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    missing = CommandResult(127, stderr="command not found: resolvectl")
    with patch.object(agentic_bridge, "run_command", return_value=missing):
        ok, out = AgenticBridge().flush_dns()
    assert ok is False
    assert "resolvectl" in out
