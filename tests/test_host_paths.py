"""Per-OS location of the mutable user data directory."""

import os
import sys
from pathlib import Path

import pytest

from src.darius_ai.host import paths


def test_windows_keeps_the_legacy_appdata_location(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", "/fake/Roaming")
    assert paths.user_data_dir() == Path("/fake/Roaming") / "DariusAI"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="XDG applies to Linux")
def test_linux_follows_xdg_data_home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert paths.user_data_dir() == tmp_path / "DariusAI"


@pytest.mark.skipif(sys.platform != "darwin", reason="Application Support is macOS only")
def test_macos_uses_application_support():
    expected = Path.home() / "Library" / "Application Support" / "DariusAI"
    assert paths.user_data_dir() == expected


def test_never_returns_a_relative_path():
    assert paths.user_data_dir().is_absolute()


def test_app_name_is_stable():
    # Changing it would orphan every existing user's config and caches.
    assert paths.APP_NAME == "DariusAI"


def test_system_disk_root_is_the_windows_system_drive(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("SYSTEMDRIVE", "D:")
    assert paths.system_disk_root() == "D:\\"
    monkeypatch.delenv("SYSTEMDRIVE")
    assert paths.system_disk_root() == "C:\\"


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_system_disk_root_is_the_filesystem_root_elsewhere(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    assert paths.system_disk_root() == os.path.abspath(os.sep)
