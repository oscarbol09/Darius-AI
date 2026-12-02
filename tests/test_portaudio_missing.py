"""A missing PortAudio library must degrade audio features instead of crashing.

On Linux the system package is not installed by default, and sounddevice raises
OSError (not ImportError) at import time when it cannot find the library.
"""

import builtins
import os
import subprocess
import sys
import textwrap

import pytest

from src.darius_ai.audio.acoustic_trigger import (
    AcousticDoubleClapDetector,
    auto_select_best_mic,
    resolve_input_device_index,
)

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def portaudio_missing(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "sounddevice":
            raise OSError("PortAudio library not found")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def test_sound_effects_module_imports_without_portaudio():
    code = textwrap.dedent(
        """
        import builtins
        real = builtins.__import__
        def fake(name, *a, **k):
            if name == "sounddevice":
                raise OSError("PortAudio library not found")
            return real(name, *a, **k)
        builtins.__import__ = fake
        from src.darius_ai.audio import sound_effects
        print(sound_effects._SOUNDDEVICE_AVAILABLE)
        """
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        cwd=_PROJECT_ROOT,
        env={**os.environ, "PYTHONPATH": _PROJECT_ROOT},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr[-400:]
    assert result.stdout.strip().endswith("False")


def test_clap_detector_stops_quietly_without_portaudio(portaudio_missing):
    detector = AcousticDoubleClapDetector()
    detector._running = True
    detector._listen_loop()
    assert detector.is_running() is False


def test_mic_autoselect_returns_none_without_portaudio(portaudio_missing):
    assert auto_select_best_mic() is None


def test_device_index_falls_back_to_default_without_portaudio(portaudio_missing):
    assert resolve_input_device_index("3") == 0
