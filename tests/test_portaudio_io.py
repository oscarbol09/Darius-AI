"""Audio streams built on sounddevice, replacing PyAudio.

PyAudio has no wheels for macOS or Linux and needs a C toolchain plus PortAudio
headers to install. sounddevice bundles PortAudio on Windows and macOS.
"""

import builtins
import sys
import types

import pytest
import speech_recognition as sr

from src.darius_ai.audio import portaudio_io as io
from src.darius_ai.audio.portaudio_io import (
    AudioUnavailableError,
    InputStream,
    OutputStream,
    SoundDeviceMicrophone,
)


class FakeRaw:
    """Stands in for sounddevice.RawInputStream / RawOutputStream."""

    instances: list["FakeRaw"] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.started = self.stopped = self.closed = False
        self.written: list[bytes] = []
        self.overflow = False
        FakeRaw.instances.append(self)

    def start(self):
        self.started = True

    def read(self, frames):
        return b"\x00\x00" * frames, self.overflow

    def write(self, data):
        self.written.append(bytes(data))

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


class PortAudioError(Exception):
    pass


@pytest.fixture
def fake_sd(monkeypatch):
    FakeRaw.instances = []
    module = types.ModuleType("sounddevice")
    module.RawInputStream = FakeRaw
    module.RawOutputStream = FakeRaw
    module.PortAudioError = PortAudioError
    module.query_devices = lambda device=None, kind=None: {"name": "Fake mic", "default_samplerate": 44100.0}
    monkeypatch.setitem(sys.modules, "sounddevice", module)
    return module


class TestInputStream:
    def test_opens_a_mono_int16_stream_and_starts_it(self, fake_sd):
        InputStream(device_index=3, sample_rate=16000, frames_per_buffer=512)
        raw = FakeRaw.instances[-1]
        assert raw.started
        assert raw.kwargs == {"samplerate": 16000, "blocksize": 512, "device": 3, "channels": 1, "dtype": "int16"}

    def test_read_returns_bytes_for_the_requested_frames(self, fake_sd):
        data = InputStream().read(256)
        assert isinstance(data, bytes)
        assert len(data) == 512  # 256 frames * 2 bytes

    def test_overflow_is_ignored_unless_requested(self, fake_sd):
        stream = InputStream()
        FakeRaw.instances[-1].overflow = True
        assert stream.read(8, exception_on_overflow=False)
        with pytest.raises(OSError, match="overflow"):
            stream.read(8, exception_on_overflow=True)

    def test_close_stops_then_closes_and_is_idempotent(self, fake_sd):
        stream = InputStream()
        stream.stop_stream()
        stream.close()
        stream.close()
        raw = FakeRaw.instances[-1]
        assert raw.stopped and raw.closed

    def test_works_as_a_context_manager(self, fake_sd):
        with InputStream() as stream:
            assert stream.read(4)
        assert FakeRaw.instances[-1].closed


class TestOutputStream:
    def test_writes_raw_pcm(self, fake_sd):
        with OutputStream(sample_rate=24000, frames_per_buffer=1024) as out:
            out.write(b"\x01\x02\x03\x04")
        raw = FakeRaw.instances[-1]
        assert raw.written == [b"\x01\x02\x03\x04"]
        assert raw.kwargs["samplerate"] == 24000
        assert raw.closed


class TestUnavailable:
    def test_missing_portaudio_library_is_reported_with_install_help(self, monkeypatch):
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "sounddevice":
                raise OSError("PortAudio library not found")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        with pytest.raises(AudioUnavailableError, match="libportaudio2"):
            InputStream()

    def test_device_errors_become_audio_unavailable(self, fake_sd):
        def boom(**kwargs):
            raise PortAudioError("Invalid number of channels")

        fake_sd.RawInputStream = boom
        with pytest.raises(AudioUnavailableError, match="Invalid number of channels"):
            InputStream()


class TestSoundDeviceMicrophone:
    def test_is_a_speech_recognition_audio_source(self, fake_sd):
        mic = SoundDeviceMicrophone()
        assert isinstance(mic, sr.AudioSource)
        assert mic.SAMPLE_WIDTH == 2
        assert mic.CHUNK == 1024

    def test_defaults_to_the_device_sample_rate(self, fake_sd):
        assert SoundDeviceMicrophone().SAMPLE_RATE == 44100
        assert SoundDeviceMicrophone(sample_rate=16000).SAMPLE_RATE == 16000

    def test_stream_is_only_available_inside_the_context(self, fake_sd):
        mic = SoundDeviceMicrophone(device_index=2)
        assert mic.stream is None
        with mic as source:
            assert source is mic
            assert len(source.stream.read(mic.CHUNK)) == mic.CHUNK * 2
            assert FakeRaw.instances[-1].kwargs["device"] == 2
        assert mic.stream is None
        assert FakeRaw.instances[-1].closed

    def test_cannot_be_entered_twice(self, fake_sd):
        mic = SoundDeviceMicrophone()
        with mic, pytest.raises(RuntimeError, match="already inside"), mic:
            pass

    def test_unavailable_audio_is_raised_when_constructed_without_portaudio(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "sounddevice", None)  # import raises ImportError
        with pytest.raises(AudioUnavailableError):
            SoundDeviceMicrophone()

    def test_recognizer_can_calibrate_and_listen_on_it(self, fake_sd):
        recognizer = sr.Recognizer()
        with SoundDeviceMicrophone(sample_rate=16000) as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.2)
            with pytest.raises(sr.WaitTimeoutError):
                recognizer.listen(source, timeout=0.2)


def test_audio_unavailable_is_a_runtime_error():
    assert issubclass(io.AudioUnavailableError, RuntimeError)
