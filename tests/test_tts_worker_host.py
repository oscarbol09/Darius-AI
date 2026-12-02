"""Without SAPI the worker speaks through the host's local voice (say, spd-say, espeak)."""

import threading
from unittest.mock import patch

import pytest

from src.darius_ai.audio import tts_worker
from src.darius_ai.audio.tts_worker import TTSWorker
from src.darius_ai.core.config_loader import cfg
from src.darius_ai.host import registry
from src.darius_ai.host.base import ActionResult, Capability, HostBackend


class VoiceHost(HostBackend):
    name = "voice"

    def __init__(self, ok: bool = True, supported: bool = True):
        self.ok = ok
        self.capabilities = frozenset({Capability.LOCAL_SPEECH}) if supported else frozenset()
        self.spoken: list[tuple[str, int | None]] = []
        self.heard = threading.Event()

    def speak(self, text, *, rate_wpm=None):
        self.spoken.append((text, rate_wpm))
        self.heard.set()
        return ActionResult(self.ok, "" if self.ok else "no voice installed")


@pytest.fixture(autouse=True)
def off_windows(monkeypatch):
    monkeypatch.setattr(tts_worker, "_is_windows", lambda: False)
    monkeypatch.setattr(type(cfg), "speaking_tail_secs", property(lambda self: 0.0))
    monkeypatch.setattr(type(cfg), "tts_rate", property(lambda self: 0))
    yield
    registry.reset_host()


def run_worker(host, engine="sapi"):
    registry.set_host(host)
    worker = TTSWorker()
    with patch.object(type(cfg), "tts_engine", new=property(lambda self: engine)):
        worker.start()
        return worker


def finish(worker):
    worker.wait_until_done(timeout=1.0)
    worker.stop()


def test_the_default_engine_speaks_through_the_host():
    host = VoiceHost()
    worker = run_worker(host)
    worker.speak("Buenos días")
    assert host.heard.wait(timeout=2.0)
    finish(worker)
    assert host.spoken == [("Buenos días", None)]


def test_a_nonzero_speech_rate_is_translated_to_words_per_minute(monkeypatch):
    monkeypatch.setattr(type(cfg), "tts_rate", property(lambda self: 2))
    host = VoiceHost()
    worker = run_worker(host)
    worker.speak("rápido")
    assert host.heard.wait(timeout=2.0)
    finish(worker)
    ((_, wpm),) = host.spoken
    assert wpm is not None
    assert wpm > 175


def test_a_failed_cloud_engine_falls_back_to_the_host_voice():
    host = VoiceHost()
    worker = run_worker(host, engine="elevenlabs")
    with patch.object(worker, "_speak_elevenlabs", return_value=False):
        worker.speak("respaldo")
        assert host.heard.wait(timeout=2.0)
        finish(worker)
    assert host.spoken[0][0] == "respaldo"


def test_a_host_without_a_voice_keeps_the_worker_alive():
    host = VoiceHost(supported=False)
    worker = run_worker(host)
    worker.speak("nadie me oye")
    worker.wait_until_done(timeout=1.0)
    assert host.spoken == []
    assert worker._thread is not None
    assert worker._thread.is_alive()
    worker.stop()


def test_a_host_voice_error_does_not_kill_the_worker():
    host = VoiceHost(ok=False)
    worker = run_worker(host)
    worker.speak("uno")
    assert host.heard.wait(timeout=2.0)
    host.heard.clear()
    worker.speak("dos")
    assert host.heard.wait(timeout=2.0)
    finish(worker)
    assert [text for text, _ in host.spoken] == ["uno", "dos"]


def test_interrupt_without_a_native_voice_only_clears_state():
    host = VoiceHost()
    worker = run_worker(host)
    worker.is_speaking.set()
    worker.interrupt()
    assert not worker.is_speaking.is_set()
    worker.stop()
