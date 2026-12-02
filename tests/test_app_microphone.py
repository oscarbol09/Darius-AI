"""Listening must survive a missing microphone without flooding the log."""

import threading
from unittest.mock import MagicMock, patch

import pytest
import speech_recognition as sr

from src.darius_ai.audio.portaudio_io import AudioUnavailableError
from src.darius_ai.gui import app as app_module


@pytest.fixture
def app():
    instance = object.__new__(app_module.DariusFinal)
    instance.running = True
    instance.is_listening = False
    instance._mic_device_index = None
    instance.tts_worker = MagicMock()
    instance.tts_worker.is_speaking = threading.Event()
    instance.set_status = MagicMock()
    instance.after = MagicMock()
    instance.talk = MagicMock()
    instance.listener = MagicMock()
    instance.process_recognized_text = MagicMock()
    return instance


def statuses(app):
    return [call.args[0] for call in app.set_status.call_args_list]


def test_a_missing_microphone_is_reported_once_and_retried_slowly(app):
    with (
        patch.object(app_module, "SoundDeviceMicrophone", side_effect=AudioUnavailableError("no portaudio")),
        patch.object(app_module.time, "sleep") as sleep,
    ):
        app.listen_and_process()
        app.listen_and_process()
        app.listen_and_process()
    assert statuses(app).count("SIN MICRÓFONO") == 1
    assert sleep.call_count == 3
    assert all(call.args[0] >= 1.0 for call in sleep.call_args_list)
    assert "LISTO" not in statuses(app)


def test_the_warning_clears_once_the_microphone_works_again(app):
    with (
        patch.object(app_module, "SoundDeviceMicrophone", side_effect=AudioUnavailableError("gone")),
        patch.object(app_module.time, "sleep"),
    ):
        app.listen_and_process()
    mic = MagicMock()
    app.listener.listen.side_effect = sr.WaitTimeoutError()
    with patch.object(app_module, "SoundDeviceMicrophone", return_value=mic):
        app.listen_and_process()
    assert statuses(app)[-1] == "LISTO"
    assert app._mic_unavailable_reported is False


def test_recognized_speech_is_still_processed(app):
    app.listener.recognize_google.return_value = "Hola Darius"
    with patch.object(app_module, "SoundDeviceMicrophone", return_value=MagicMock()):
        app.listen_and_process()
    app.process_recognized_text.assert_called_once_with("hola darius")
