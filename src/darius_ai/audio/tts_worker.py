"""
tts_worker.py — Motor de Text-to-Speech Multi-Engine con Worker Desacoplado
==========================================================================
Soporta tres motores de síntesis con degradación elegante:
  1. ElevenLabs (alta fidelidad con caché local de audio)
  2. Edge-TTS (voces neurales de Microsoft)
  3. Voz local del sistema, sin red: SAPI5 en Windows; `say` en macOS; speech-dispatcher
     o espeak en Linux (a través del backend del host)
"""

import contextlib
import logging
import os
import queue
import sys
import threading
import time
from typing import Any, Protocol

from src.darius_ai.core.config_loader import cfg
from src.darius_ai.host.base import Capability
from src.darius_ai.host.registry import get_host

log = logging.getLogger("DARIUS.TTS")

# SAPI mide la velocidad de -10 a 10; las voces de macOS y Linux la piden en palabras por minuto.
_BASE_WPM = 175
_WPM_PER_SAPI_STEP = 15


def _is_windows() -> bool:
    # Función y no constante para que los tests puedan ejercitar cada rama desde cualquier sistema.
    return sys.platform == "win32"


class _LocalVoice(Protocol):
    def speak(self, text: str) -> None: ...

    def purge(self) -> None: ...

    def close(self) -> None: ...


class _SapiVoice:
    """Voz nativa de Windows. COM es por hilo, así que se crea y se cierra en el hilo del worker."""

    def __init__(self, voice_token: Any) -> None:
        import pythoncom

        pythoncom.CoInitialize()
        try:
            import win32com.client

            self._sapi = win32com.client.Dispatch("SAPI.SpVoice")
            if voice_token:
                self._sapi.Voice = voice_token
            self._sapi.Rate = cfg.tts_rate
            self._sapi.Volume = cfg.tts_volume
        except Exception:
            pythoncom.CoUninitialize()
            raise

    def speak(self, text: str) -> None:
        self._sapi.Speak(text)

    def purge(self) -> None:
        # En SAPI 5, Speak("", 2) donde 2 = SVSFPurgeBeforeSpeak purga la voz activa.
        self._sapi.Speak("", 2)

    def close(self) -> None:
        import pythoncom

        pythoncom.CoUninitialize()


class _HostVoice:
    """Voz local de macOS o Linux, delegada en el backend del host."""

    def speak(self, text: str) -> None:
        rate = cfg.tts_rate
        wpm = _BASE_WPM + rate * _WPM_PER_SAPI_STEP if rate else None
        result = get_host().speak(text, rate_wpm=wpm)
        if not result.ok:
            raise RuntimeError(result.message or "la voz local del sistema falló")

    def purge(self) -> None:
        # shortcut: say/spd-say bloquean hasta terminar y el host no expone un handle para
        # cortarlos; el barge-in solo detiene el audio reproducido por sounddevice.
        return None

    def close(self) -> None:
        return None


class TTSWorker:
    """
    Worker de TTS que corre en un hilo dedicado con soporte multi-motor
    y degradación automática a SAPI nativo en caso de error.
    """

    def __init__(self, voice_token=None):
        self._queue: queue.Queue = queue.Queue()
        self.is_speaking = threading.Event()
        self._voice_token = voice_token
        self._thread: threading.Thread | None = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="tts-worker")
        self._thread.start()

    def _create_local_voice(self) -> _LocalVoice | None:
        if _is_windows():
            try:
                return _SapiVoice(self._voice_token)
            except Exception as e:
                log.warning(f"SAPI5 no disponible para TTS: {e}")
                return None
        if get_host().supports(Capability.LOCAL_SPEECH):
            return _HostVoice()
        log.warning(
            "Sin voz local: instale speech-dispatcher o espeak-ng (Linux). Solo funcionarán ElevenLabs y Edge-TTS."
        )
        return None

    @staticmethod
    def _speak_local(local_voice: _LocalVoice, text: str) -> None:
        # Un fallo de la voz local se registra aquí y no se reintenta: repetir la misma
        # llamada solo duplicaría el audio cuando la voz sí llegó a sonar.
        try:
            local_voice.speak(text)
        except Exception as e:
            log.error(f"Error en la voz local del sistema: {e}")

    def _run(self):
        local_voice = self._create_local_voice()
        self._local_voice = local_voice

        while True:
            text = self._queue.get()
            if text is None:
                break
            try:
                self.is_speaking.set()
                engine = cfg.tts_engine.lower()

                # 1. ElevenLabs con caché local
                if engine == "elevenlabs":
                    played = self._speak_elevenlabs(text)
                    if not played and local_voice is not None:
                        log.info("[TTS] Fallback a la voz local tras fallo de ElevenLabs.")
                        self._speak_local(local_voice, text)

                # 2. Edge-TTS
                elif engine in ("edge", "edge_tts", "edgetts"):
                    played = self._speak_edge_tts(text)
                    if not played and local_voice is not None:
                        log.info("[TTS] Fallback a la voz local tras fallo de Edge-TTS.")
                        self._speak_local(local_voice, text)

                # 3. Voz local del sistema por defecto
                elif local_voice is not None:
                    self._speak_local(local_voice, text)

            except Exception as e:
                log.error(f"Error en síntesis TTS: {e}")
                if local_voice is not None:
                    self._speak_local(local_voice, text)
            finally:
                self.is_speaking.clear()
                time.sleep(cfg.speaking_tail_secs)
                self._queue.task_done()

        if local_voice is not None:
            with contextlib.suppress(Exception):
                local_voice.close()

    def _speak_elevenlabs(self, text: str) -> bool:
        """Intenta sintetizar con ElevenLabs y caché en disco."""
        try:
            from src.darius_ai.audio.elevenlabs_tts_engine import ElevenLabsTTS

            api_key = cfg.elevenlabs_api_key or os.environ.get("ELEVENLABS_API_KEY", "")
            voice_id = cfg.elevenlabs_voice_id or os.environ.get("ELEVENLABS_VOICE_ID", "")
            tts = ElevenLabsTTS(
                api_key=api_key,
                voice_id=voice_id,
                model_id=cfg.elevenlabs_model_id,
                output_format=cfg.elevenlabs_output_format,
                cache_enabled=cfg.elevenlabs_cache_enabled,
            )
            return tts.speak(text)
        except Exception as exc:
            log.warning(f"Error en motor ElevenLabs: {exc}")
            return False

    def _speak_edge_tts(self, text: str) -> bool:
        """Synthesize speech with Edge-TTS using the active UI language default voice."""
        try:
            from src.darius_ai.audio.edge_tts_engine import EdgeTTS

            tts = EdgeTTS(voice=EdgeTTS.get_default_voice(getattr(cfg, "language", "en")))
            tts.speak(text)
            return True
        except Exception as exc:
            log.warning(f"Error en motor Edge-TTS: {exc}")
            return False

    def speak(self, text: str):
        """Envía texto al worker. No bloquea."""
        self._queue.put(text)

    def clear_queue(self):
        """Vacía la cola de mensajes pendientes de síntesis para cancelación inmediata."""
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except Exception:
                break

    def interrupt(self) -> None:
        """Detiene de inmediato la alocución vocal, vacía la cola y desbloquea el estado (Barge-in)."""
        self.clear_queue()
        with contextlib.suppress(Exception):
            import sounddevice as sd

            sd.stop()
        local_voice = getattr(self, "_local_voice", None)
        if local_voice is not None:
            with contextlib.suppress(Exception):
                local_voice.purge()
        self.is_speaking.clear()
        log.info("[TTS] Alocución interrumpida atómicamente por el usuario (Barge-in).")

    def stop(self):
        """Detiene el worker enviando señal None."""
        self.clear_queue()
        self._queue.put(None)

    def wait_until_done(self, timeout: float = 5.0):
        """Espera hasta que la cola esté vacía o se cumpla el timeout."""
        deadline = time.time() + timeout
        while not self._queue.empty() and time.time() < deadline:
            time.sleep(0.1)
