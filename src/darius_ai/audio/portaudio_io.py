"""Audio capture and playback through sounddevice (PortAudio).

This replaces PyAudio. PyAudio ships wheels for Windows only; on macOS and
Linux it has to be compiled against the PortAudio headers, which is the single
biggest installation hurdle for end users. sounddevice bundles PortAudio in its
Windows and macOS wheels, and needs only the ``libportaudio2`` system package
on Linux.

``InputStream`` and ``OutputStream`` keep the small slice of the PyAudio stream
API that the application used (``read``, ``write``, ``stop_stream``, ``close``),
so call sites change very little.
"""

from __future__ import annotations

from typing import Any

import speech_recognition as sr

_INSTALL_HINT = (
    "Audio needs the PortAudio library. On Linux install libportaudio2 "
    "(Debian/Ubuntu: sudo apt install libportaudio2); on macOS and Windows "
    "reinstall the sounddevice package."
)


class AudioUnavailableError(RuntimeError):
    """No usable audio backend or device; the message says how to fix it."""


def _sounddevice() -> Any:
    try:
        import sounddevice
    except (ImportError, OSError) as exc:  # OSError: PortAudio shared library missing
        raise AudioUnavailableError(_INSTALL_HINT) from exc
    return sounddevice


def default_input_sample_rate(device_index: int | None = None) -> int:
    sd = _sounddevice()
    try:
        info = sd.query_devices(device_index, "input")
        return int(info["default_samplerate"])
    except Exception as exc:
        raise AudioUnavailableError(f"cannot query the input device: {exc}") from exc


class _Stream:
    _raw: Any

    def stop_stream(self) -> None:
        if self._raw is not None:
            self._raw.stop()

    def close(self) -> None:
        raw, self._raw = self._raw, None
        if raw is not None:
            raw.stop()
            raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


class InputStream(_Stream):
    """Blocking 16-bit microphone stream with a PyAudio-style ``read``."""

    def __init__(
        self,
        *,
        device_index: int | None = None,
        sample_rate: int = 16000,
        channels: int = 1,
        frames_per_buffer: int = 512,
    ) -> None:
        sd = _sounddevice()
        try:
            self._raw = sd.RawInputStream(
                samplerate=sample_rate,
                blocksize=frames_per_buffer,
                device=device_index,
                channels=channels,
                dtype="int16",
            )
            self._raw.start()
        except Exception as exc:
            raise AudioUnavailableError(f"cannot open the input device: {exc}") from exc

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        data, overflowed = self._raw.read(frames)
        if overflowed and exception_on_overflow:
            raise OSError("audio input overflow")
        return bytes(data)


class OutputStream(_Stream):
    """Blocking 16-bit speaker stream with a PyAudio-style ``write``."""

    def __init__(self, *, sample_rate: int = 24000, channels: int = 1, frames_per_buffer: int = 1024) -> None:
        sd = _sounddevice()
        try:
            self._raw = sd.RawOutputStream(
                samplerate=sample_rate,
                blocksize=frames_per_buffer,
                channels=channels,
                dtype="int16",
            )
            self._raw.start()
        except Exception as exc:
            raise AudioUnavailableError(f"cannot open the output device: {exc}") from exc

    def write(self, data: bytes) -> None:
        self._raw.write(data)


class SoundDeviceMicrophone(sr.AudioSource):
    """Drop-in replacement for ``sr.Microphone`` that does not need PyAudio."""

    SAMPLE_WIDTH = 2

    def __init__(
        self,
        device_index: int | None = None,
        sample_rate: int | None = None,
        chunk_size: int = 1024,
    ) -> None:
        self.device_index = device_index
        self.SAMPLE_RATE = int(sample_rate) if sample_rate else default_input_sample_rate(device_index)
        self.CHUNK = chunk_size
        self.stream: InputStream | None = None

    def __enter__(self) -> SoundDeviceMicrophone:
        if self.stream is not None:
            raise RuntimeError("This audio source is already inside a context manager")
        self.stream = InputStream(
            device_index=self.device_index,
            sample_rate=self.SAMPLE_RATE,
            frames_per_buffer=self.CHUNK,
        )
        return self

    def __exit__(self, *exc_info) -> None:
        stream, self.stream = self.stream, None
        if stream is not None:
            stream.close()
