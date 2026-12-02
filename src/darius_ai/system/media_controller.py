"""
media_controller.py — Controlador Multimedia para DARIUS AI
============================================================
Traduce órdenes de reproducción y volumen al backend del sistema operativo
(teclas virtuales y pycaw en Windows, osascript en macOS, wpctl/playerctl en
Linux) y limpia las consultas habladas para buscar música en YouTube.
"""

from __future__ import annotations

import logging
import re
import threading
import urllib.parse
import webbrowser

from src.darius_ai.core.security_guard import is_safe_url
from src.darius_ai.host.base import ActionResult, MediaKey
from src.darius_ai.host.registry import get_host

log = logging.getLogger("DARIUS.MediaController")

# Un paso de volumen hablado equivale a una pulsación de tecla de volumen (2 %).
_PERCENT_PER_STEP = 2


def clean_media_query(query: str) -> str:
    """
    Limpia y extrae el título de la canción, álbum o artista de una orden de voz.
    Ejemplos:
      - "reproduce música de Daft Punk" -> "Daft Punk"
      - "pon la canción Bohemian Rhapsody" -> "Bohemian Rhapsody"
      - "escuchar a Queen" -> "Queen"
      - "pon música de Pink Floyd en spotify" -> "Pink Floyd"
    """
    if not query:
        return ""

    cleaned = query.strip()

    # 1. Eliminar sufijos de plataforma (ej: "en spotify", "en youtube")
    suffixes = [
        r"\s+(?:en|por|on|de)\s+(?:spotify|youtube|apple\s+music|deezer|amazon\s+music|tidal|la\s+radio)\b.*$",
    ]
    for suf in suffixes:
        cleaned = re.sub(suf, "", cleaned, flags=re.IGNORECASE).strip()

    # 2. Eliminar prefijos de órdenes verbales comunes
    prefixes = [
        r"^(?:por\s+favor\s+)?(?:reproduce|reproducir|pon|poner|escuchar|escucha|toca|tocar|play)\s+(?:unas\s+|las\s+|los\s+|una\s+|la\s+|el\s+)?(?:canciones|canción|cancion|temas|tema|pistas|pista|música|musica|algo|tracks|track|songs|song|music)?\s*(?:de|del|a|by)?\s*",  # noqa: E501
        r"^(?:por\s+favor\s+)?(?:reproduce|reproducir|pon|poner|escuchar|escucha|toca|tocar|play)\s*",
    ]
    for pref in prefixes:
        cleaned = re.sub(pref, "", cleaned, flags=re.IGNORECASE).strip()

    # 3. Eliminar comillas y signos de puntuación excedentes en los extremos
    cleaned = cleaned.strip("\"'`“”‘’«».,;:!? ")
    return cleaned


def clean_youtube_query(query: str) -> str:
    """
    Sanitiza y extrae el término de búsqueda para YouTube de una orden de voz o texto.
    Elimina expresiones como 'busca en youtube', 'reproduce en youtube', 'pon en youtube', etc.
    """
    if not query:
        return ""

    cleaned = query.strip()

    # 1. Eliminar prefijos específicos de YouTube (ej: "busca en youtube", "reproduce en youtube", etc.)
    yt_prefixes = [
        r"^(?:por\s+favor\s+)?(?:busca|buscar|encuentra|encontrar|search|reproduce|reproducir|pon|poner|escuchar|escucha|ver|mira|mirar|play|toca|tocar)\s+(?:en|por|on|de)\s+youtube\s*(?:un\s+|una\s+|el\s+|la\s+|los\s+|las\s+)?(?:video|vídeo|canción|cancion|tema|clip|música|musica)?\s*(?:de|del|sobre)?\s*",  # noqa: E501
        r"^youtube\s+",
    ]
    for pref in yt_prefixes:
        cleaned = re.sub(pref, "", cleaned, flags=re.IGNORECASE).strip()

    if cleaned.lower() == "youtube":
        return ""

    # 2. Eliminar sufijos al final del comando (ej: "... en youtube", "... por youtube")
    suffixes = [
        r"\s+(?:en|por|on|de)\s+youtube\s*$",
        r"\s+(?:en|por|on|de)\s+(?:spotify|apple\s+music|deezer|amazon\s+music|tidal|la\s+radio)\s*$",
    ]
    for suf in suffixes:
        cleaned = re.sub(suf, "", cleaned, flags=re.IGNORECASE).strip()

    # 3. Eliminar prefijos visuales (ej: "ver video de...", "mira el clip de...")
    visual_prefixes = [
        r"^(?:por\s+favor\s+)?(?:ver|mira|mirar)\s+(?:un\s+|una\s+|el\s+|la\s+|los\s+|las\s+)?(?:video|vídeo|clip)?\s*(?:de|del|sobre)?\s*",  # noqa: E501
        r"^(?:por\s+favor\s+)?(?:reproduce|reproducir|pon|poner|play)\s+(?:un\s+|el\s+)(?:video|vídeo|clip)\s*(?:de|del|sobre)?\s*",  # noqa: E501
    ]
    for pref in visual_prefixes:
        cleaned = re.sub(pref, "", cleaned, flags=re.IGNORECASE).strip()

    # 4. Aplicar clean_media_query para remoción de prefijos genéricos restantes
    cleaned = clean_media_query(cleaned)

    # 5. Caso particular si la query era solo un verbo de búsqueda sin término
    search_only_verbs = r"^(?:busca|buscar|search|ver|mira|mirar|play|reproduce|reproducir|pon|poner)$"
    if re.fullmatch(search_only_verbs, cleaned, re.IGNORECASE):
        return ""

    return cleaned.strip("\"'`“”‘’«».,;:!? ")


class MediaController:
    """Traduce órdenes de voz multimedia al backend del sistema operativo anfitrión."""

    @staticmethod
    def _report(result: ActionResult, done: str) -> tuple[bool, str]:
        return (True, done) if result.ok else (False, result.message or "Acción no soportada en este sistema")

    def _key(self, key: MediaKey, label: str) -> tuple[bool, str]:
        return self._report(get_host().media_key(key), f"Comando {label} emitido con éxito")

    def play_pause(self) -> tuple[bool, str]:
        """Alterna reproducción / pausa."""
        return self._key(MediaKey.PLAY_PAUSE, "Play/Pause")

    def next_track(self) -> tuple[bool, str]:
        """Avanza a la pista siguiente."""
        return self._key(MediaKey.NEXT, "Next Track")

    def prev_track(self) -> tuple[bool, str]:
        """Retrocede a la pista anterior."""
        return self._key(MediaKey.PREVIOUS, "Previous Track")

    def stop(self) -> tuple[bool, str]:
        """Detiene la reproducción multimedia."""
        return self._key(MediaKey.STOP, "Stop")

    def volume_up(self, step: int = 2) -> tuple[bool, str]:
        """Sube el volumen del sistema; cada paso equivale a una pulsación (2 %)."""
        step = max(1, step)
        result = get_host().change_volume(step * _PERCENT_PER_STEP)
        return self._report(result, f"Volumen incrementado (+{step} pasos)")

    def volume_down(self, step: int = 2) -> tuple[bool, str]:
        """Baja el volumen del sistema; cada paso equivale a una pulsación (2 %)."""
        step = max(1, step)
        result = get_host().change_volume(-step * _PERCENT_PER_STEP)
        return self._report(result, f"Volumen decrementado (-{step} pasos)")

    def toggle_mute(self) -> tuple[bool, str]:
        """Alterna el silencio de audio del sistema."""
        return self._report(get_host().toggle_mute(), "Comando Mute emitido con éxito")

    def set_volume_percent(self, percent: int) -> tuple[bool, str]:
        """Ajusta el volumen maestro a un porcentaje de 0 a 100."""
        target = max(0, min(100, int(percent)))
        return self._report(get_host().set_volume(target), f"Volumen maestro ajustado al {target}%")

    def clean_media_query(self, query: str) -> str:
        """Método de instancia delegado a clean_media_query."""
        return clean_media_query(query)

    def clean_youtube_query(self, query: str) -> str:
        """Método de instancia delegado a clean_youtube_query."""
        return clean_youtube_query(query)

    def search_and_play_youtube(self, query: str, auto_play: bool = True) -> tuple[bool, str]:
        """
        Busca y reproduce un video o canción en YouTube.
        Sanitiza la consulta, valida la URL generada contra ataques SSRF,
        abre el navegador predeterminado y, si auto_play=True, despacha comando de reproducción.
        """
        cleaned = clean_youtube_query(query)
        if not cleaned:
            return False, "Consulta de búsqueda en YouTube vacía o inválida"

        encoded = urllib.parse.quote_plus(cleaned)
        youtube_url = f"https://www.youtube.com/results?search_query={encoded}"

        # Validación Anti-SSRF
        is_safe, reason = is_safe_url(youtube_url)
        if not is_safe:
            log.warning(f"[MediaController] URL de YouTube bloqueada por Anti-SSRF: {reason}")
            return False, f"URL bloqueada por política de seguridad Anti-SSRF: {reason}"

        # Abrir navegador predeterminado del sistema
        try:
            opened = webbrowser.open(youtube_url)
            if not opened:
                log.debug(f"[MediaController] webbrowser.open retornó False para {youtube_url}")
        except Exception as e:
            log.error(f"[MediaController] Error al abrir navegador para YouTube: {e}")
            return False, f"Error al abrir YouTube en el navegador: {e}"

        if auto_play:
            self.play_pause()
            msg = f"Buscando y reproduciendo '{cleaned}' en YouTube: {youtube_url}"
        else:
            msg = f"Buscando '{cleaned}' en YouTube: {youtube_url}"

        return True, msg


# Instancia Singleton
_GLOBAL_MEDIA_CONTROLLER: MediaController | None = None
_MEDIA_LOCK = threading.Lock()


def get_media_controller() -> MediaController:
    """Retorna la instancia global del controlador multimedia."""
    global _GLOBAL_MEDIA_CONTROLLER
    if _GLOBAL_MEDIA_CONTROLLER is None:
        with _MEDIA_LOCK:
            if _GLOBAL_MEDIA_CONTROLLER is None:
                _GLOBAL_MEDIA_CONTROLLER = MediaController()
    return _GLOBAL_MEDIA_CONTROLLER


# Instancia singleton accesible globalmente
media_controller = get_media_controller()
