"""Volume and media keys on Windows, driven through fake user32 and pycaw.

The virtual-key codes and the 2 % step per key press are the behaviour the old
MediaController had; they are pinned here so moving the code did not change it.
"""

from unittest.mock import MagicMock

import pytest

from src.darius_ai.host.base import Capability, MediaKey
from src.darius_ai.host.runner import CommandResult
from src.darius_ai.host.windows import WindowsBackend
from tests.host_fakes import FakeRunner

KEYUP = 0x0002
VK_MUTE, VK_DOWN, VK_UP = 0xAD, 0xAE, 0xAF


class FakeUser32:
    def __init__(self):
        self.events: list[tuple[int, int]] = []

    def keybd_event(self, vk, scan, flags, extra):
        self.events.append((vk, flags))

    def presses(self) -> list[int]:
        return [vk for vk, flags in self.events if flags == 0]


@pytest.fixture
def user32():
    return FakeUser32()


@pytest.fixture
def backend(user32):
    return WindowsBackend(user32=user32, endpoint_factory=lambda: None, runner=FakeRunner())


def test_declares_volume_and_media_keys(backend):
    assert backend.supports(Capability.VOLUME)
    assert backend.supports(Capability.MEDIA_KEYS)


@pytest.mark.parametrize(
    ("key", "vk"),
    [(MediaKey.PLAY_PAUSE, 0xB3), (MediaKey.NEXT, 0xB0), (MediaKey.PREVIOUS, 0xB1), (MediaKey.STOP, 0xB2)],
)
def test_media_key_sends_key_down_then_key_up(backend, user32, key, vk):
    assert backend.media_key(key).ok
    assert user32.events == [(vk, 0), (vk, KEYUP)]


def test_toggle_mute_uses_the_mute_key(backend, user32):
    assert backend.toggle_mute().ok
    assert user32.presses() == [VK_MUTE]


@pytest.mark.parametrize(("delta", "presses"), [(4, 2), (10, 5), (1, 1), (3, 2)])
def test_volume_up_presses_one_key_per_two_percent(backend, user32, delta, presses):
    assert backend.change_volume(delta).ok
    assert user32.presses() == [VK_UP] * presses


def test_volume_down_uses_the_down_key(backend, user32):
    assert backend.change_volume(-6).ok
    assert user32.presses() == [VK_DOWN] * 3


def test_a_zero_change_presses_nothing(backend, user32):
    assert backend.change_volume(0).ok
    assert user32.events == []


def test_without_user32_media_keys_fail_instead_of_pretending(monkeypatch):
    backend = WindowsBackend(user32=None, endpoint_factory=lambda: None, runner=FakeRunner())
    monkeypatch.setattr(backend, "_user32", lambda: None)
    result = backend.media_key(MediaKey.NEXT)
    assert not result.ok
    assert "user32" in result.message


def test_a_failing_key_event_is_reported(user32):
    user32.keybd_event = MagicMock(side_effect=OSError("blocked"))
    backend = WindowsBackend(user32=user32, endpoint_factory=lambda: None, runner=FakeRunner())
    result = backend.change_volume(2)
    assert not result.ok
    assert "blocked" in result.message


def test_set_volume_prefers_pycaw_and_clamps():
    endpoint = MagicMock()
    runner = FakeRunner()
    backend = WindowsBackend(user32=FakeUser32(), endpoint_factory=lambda: endpoint, runner=runner)
    assert backend.set_volume(40).ok
    endpoint.SetMasterVolumeLevelScalar.assert_called_with(0.4, None)
    backend.set_volume(150)
    endpoint.SetMasterVolumeLevelScalar.assert_called_with(1.0, None)
    backend.set_volume(-5)
    endpoint.SetMasterVolumeLevelScalar.assert_called_with(0.0, None)
    assert runner.calls == []


def test_set_volume_falls_back_to_powershell_when_pycaw_is_missing():
    runner = FakeRunner()
    backend = WindowsBackend(user32=FakeUser32(), endpoint_factory=lambda: None, runner=runner)
    assert backend.set_volume(30).ok
    argv = runner.calls[0]
    assert argv[:3] == ["powershell", "-NoProfile", "-Command"]
    assert "$target = 30" in argv[3]


def test_set_volume_falls_back_when_pycaw_raises():
    endpoint = MagicMock()
    endpoint.SetMasterVolumeLevelScalar.side_effect = RuntimeError("com error")
    runner = FakeRunner()
    backend = WindowsBackend(user32=FakeUser32(), endpoint_factory=lambda: endpoint, runner=runner)
    assert backend.set_volume(20).ok
    assert runner.calls


def test_set_volume_reports_failure_when_every_route_fails():
    runner = FakeRunner({"powershell": CommandResult(1, stderr="denied")})
    backend = WindowsBackend(user32=FakeUser32(), endpoint_factory=lambda: None, runner=runner)
    result = backend.set_volume(55)
    assert not result.ok
    assert "55" in result.message
