"""MediaController is a thin translator between spoken intents and the host backend."""

import pytest

from src.darius_ai.host import registry
from src.darius_ai.host.base import ActionResult, HostBackend, MediaKey
from src.darius_ai.system.media_controller import MediaController


class RecordingHost(HostBackend):
    name = "recording"

    def __init__(self, ok: bool = True):
        self.ok = ok
        self.calls: list[tuple] = []

    def _answer(self, *call) -> ActionResult:
        self.calls.append(call)
        return ActionResult(self.ok, "" if self.ok else "host refused")

    def media_key(self, key):
        return self._answer("media_key", key)

    def toggle_mute(self):
        return self._answer("toggle_mute")

    def change_volume(self, delta):
        return self._answer("change_volume", delta)

    def set_volume(self, percent):
        return self._answer("set_volume", percent)


@pytest.fixture
def host():
    backend = RecordingHost()
    registry.set_host(backend)
    yield backend
    registry.reset_host()


@pytest.fixture
def controller():
    return MediaController()


@pytest.mark.parametrize(
    ("method", "key"),
    [
        ("play_pause", MediaKey.PLAY_PAUSE),
        ("next_track", MediaKey.NEXT),
        ("prev_track", MediaKey.PREVIOUS),
        ("stop", MediaKey.STOP),
    ],
)
def test_transport_controls_send_the_matching_media_key(host, controller, method, key):
    ok, message = getattr(controller, method)()
    assert ok is True
    assert message
    assert host.calls == [("media_key", key)]


def test_each_volume_step_is_two_percent(host, controller):
    assert controller.volume_up(step=3)[0] is True
    assert controller.volume_down(step=2)[0] is True
    assert host.calls == [("change_volume", 6), ("change_volume", -4)]


def test_a_volume_step_below_one_is_raised_to_one(host, controller):
    controller.volume_up(step=0)
    assert host.calls == [("change_volume", 2)]


def test_volume_up_reports_the_steps_taken(host, controller):
    assert "+3" in controller.volume_up(step=3)[1]
    assert "-2" in controller.volume_down(step=2)[1]


def test_toggle_mute_and_set_volume_go_to_the_host(host, controller):
    assert controller.toggle_mute()[0] is True
    assert controller.set_volume_percent(35)[0] is True
    assert host.calls == [("toggle_mute",), ("set_volume", 35)]


def test_set_volume_percent_is_clamped_before_it_reaches_the_host(host, controller):
    controller.set_volume_percent(250)
    controller.set_volume_percent(-10)
    assert host.calls == [("set_volume", 100), ("set_volume", 0)]


def test_a_host_failure_is_returned_with_its_reason(controller):
    registry.set_host(RecordingHost(ok=False))
    try:
        ok, message = controller.next_track()
    finally:
        registry.reset_host()
    assert ok is False
    assert "host refused" in message


def test_an_unsupported_platform_says_so_instead_of_pretending():
    registry.set_host(HostBackend())
    try:
        ok, message = MediaController().play_pause()
    finally:
        registry.reset_host()
    assert ok is False
    assert message
